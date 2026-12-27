import asyncio
import os
import threading
import time
from pathlib import Path
from dotenv import load_dotenv
from browser_use import Agent, Browser, ChatGoogle

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

DEFAULT_MODEL = "gemini-3.5-flash-lite"
# Change to BASE_DIR / "chromium-profile" (and pass executable_path) if you switched to Chromium
DEFAULT_PROFILE_DIR = BASE_DIR / "edge-profile"


class BrowserRunner:
    """Executes browser-use task dicts one at a time on a single background event loop."""

    def __init__(
        self,
        profile_dir=DEFAULT_PROFILE_DIR,
        executable_path=None,
        model=DEFAULT_MODEL,
    ):
        self.profile_dir = str(profile_dir)
        self.executable_path = executable_path
        self.model = model

        self._loop = None
        self._thread = None
        self._browser = None
        self._current_domains = None
        self._lock = threading.Lock()
        self._busy = False
        self._last_run_finished = 0.0

    def is_busy(self):
        with self._lock:
            return self._busy

    def seconds_since_last_run(self):
        with self._lock:
            if self._last_run_finished == 0.0:
                return None
            return round(time.monotonic() - self._last_run_finished, 1)

    def _ensure_loop(self):
        """Starts one dedicated asyncio event loop thread lazily on the first task."""
        if self._loop is not None and self._loop.is_running():
            return

        ready = threading.Event()

        def _loop_main():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._loop = loop
            ready.set()
            loop.run_forever()
            loop.close()

        self._thread = threading.Thread(target=_loop_main, daemon=True)
        self._thread.start()
        ready.wait()

    def _normalize_domains(self, allowed_domains):
        if not allowed_domains:
            return None
        return tuple(sorted(d.strip().lower() for d in allowed_domains if d.strip()))

    async def _ensure_browser(self, allowed_domains):
        target_domains = self._normalize_domains(allowed_domains)

        # Reuse the open window when the domain rule matches
        if self._browser is not None and self._current_domains == target_domains:
            return self._browser

        # Otherwise stop the old browser before launching with the new domain rule
        if self._browser is not None:
            try:
                await self._browser.stop()
            except Exception:
                pass
            self._browser = None
            self._current_domains = None
            await asyncio.sleep(0.5)

        browser_kwargs = {
            "user_data_dir": self.profile_dir,
            "keep_alive": True,
        }
        if self.executable_path:
            browser_kwargs["executable_path"] = str(self.executable_path)
        if target_domains:
            browser_kwargs["allowed_domains"] = list(target_domains)

        self._browser = Browser("chromium", **browser_kwargs)
        self._current_domains = target_domains
        return self._browser

    async def _execute_spec(self, spec, timeout=150):
        api_key = os.getenv("GOOGLE_API_KEY")
        if not api_key:
            raise RuntimeError("GOOGLE_API_KEY not found in .env.")

        browser = await self._ensure_browser(spec.get("allowed_domains"))
        llm = ChatGoogle(model=self.model, api_key=api_key)

        agent_kwargs = {
            "task": spec["task"],
            "llm": llm,
            "browser": browser,
            "mode": "ultrafast",
            "judge": False,
            "reasoning": "low",
            "extend_system_message": spec.get("rules") or "",
        }
        if spec.get("workspace"):
            agent_kwargs["workspace"] = str(spec["workspace"])

        agent = Agent(**agent_kwargs)
        start = time.monotonic()
        result = await agent.run(
            max_steps=int(spec.get("max_steps", 12)),
            timeout=timeout,
        )
        duration = round(time.monotonic() - start, 1)

        return {
            "ok": True,
            "result": result.final_result(),
            "steps": result.number_of_steps(),
            "duration": duration,
            "usage": result.usage,
            "error": None,
        }

    def run_blocking(self, spec, timeout=150):
        """Runs a task dict and waits for the outcome dict (handy for terminal tests)."""
        with self._lock:
            if self._busy:
                return {
                    "ok": False,
                    "result": None,
                    "steps": 0,
                    "duration": 0.0,
                    "usage": None,
                    "error": "Another task is already running. Wait for it to finish.",
                }
            self._busy = True

        try:
            self._ensure_loop()
            future = asyncio.run_coroutine_threadsafe(
                self._execute_spec(spec, timeout=timeout),
                self._loop,
            )
            return future.result(timeout=timeout + 30)
        except Exception as exc:
            msg = str(exc).lower()
            # If the user manually closed the browser window between runs, drop the dead reference
            if any(k in msg for k in ("target closed", "browser closed", "disconnected", "session closed")):
                self._browser = None
                self._current_domains = None
            return {
                "ok": False,
                "result": None,
                "steps": 0,
                "duration": 0.0,
                "usage": None,
                "error": f"{type(exc).__name__}: {exc}",
            }
        finally:
            with self._lock:
                self._busy = False
                self._last_run_finished = time.monotonic()

    def run_async(self, spec, on_done=None, timeout=150):
        """Runs a task dict on a worker thread and invokes on_done(outcome) when finished."""
        def _worker():
            outcome = self.run_blocking(spec, timeout=timeout)
            if on_done is not None:
                on_done(outcome)

        worker = threading.Thread(target=_worker, daemon=True)
        worker.start()
        return worker

    def stop_browser(self):
        """Closes the kept-alive browser cleanly."""
        if self._loop is None or not self._loop.is_running():
            return

        async def _close():
            if self._browser is not None:
                try:
                    await self._browser.stop()
                except Exception:
                    pass
                self._browser = None
                self._current_domains = None

        try:
            asyncio.run_coroutine_threadsafe(_close(), self._loop).result(timeout=10)
        except Exception:
            pass

    def shutdown(self):
        """Closes the browser and stops the background event loop (call on app exit)."""
        if self._loop is None or not self._loop.is_running():
            return
        self.stop_browser()
        self._loop.call_soon_threadsafe(self._loop.stop)
        if self._thread is not None:
            self._thread.join(timeout=5)
        self._loop = None
        self._thread = None