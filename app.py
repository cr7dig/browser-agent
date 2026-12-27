import copy
import ctypes
import json
import sys
import threading
from pathlib import Path

import webview

import planner
import runner
import tasks
import voice

if sys.platform == "win32":
    from ctypes import wintypes

BASE_DIR = Path(__file__).resolve().parent
UI_PATH = BASE_DIR / "ui" / "index.html"
PRESETS_PATH = BASE_DIR / "presets.json"

WIN_WIDTH = 680
COMPACT_HEIGHT = 410

# Windows global hotkey constants
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000
VK_SPACE = 0x20
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
HOTKEY_MODIFIERS = MOD_CONTROL | MOD_ALT | MOD_NOREPEAT
HOTKEY_LABEL = "Ctrl + Alt + Space"

DEFAULT_PRESETS = [
    {
        "name": "Sidemen Popular 1080p",
        "site": "youtube",
        "params": {
            "channel": "Sidemen",
            "query": "",
            "sort": "popular",
            "duration": "any",
            "pick": "first",
            "quality": "1080p",
            "fullscreen": True,
            "extra": "",
        },
    },
    {
        "name": "Compare Laptop Bags <1500",
        "site": "amazon",
        "params": {
            "product": "laptop bag",
            "variant_or_filter": "under 1500",
            "action": "compare",
            "domain": "amazon.in",
            "extra": "best rated",
        },
    },
]


def _default_store():
    return {
        "theme": "light",
        "defaults": copy.deepcopy(planner.DEFAULT_SETTINGS),
        "presets": copy.deepcopy(DEFAULT_PRESETS),
    }


def load_store():
    if not PRESETS_PATH.exists():
        store = _default_store()
        save_store(store)
        return store
    try:
        raw = json.loads(PRESETS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _default_store()

    store = _default_store()
    if raw.get("theme") in ("light", "dark"):
        store["theme"] = raw["theme"]
    raw_defaults = raw.get("defaults") or {}
    for key in store["defaults"]:
        if isinstance(raw_defaults.get(key), dict):
            store["defaults"][key].update(raw_defaults[key])
    if isinstance(raw.get("presets"), list):
        store["presets"] = raw["presets"]
    return store


def save_store(store):
    PRESETS_PATH.write_text(json.dumps(store, indent=2), encoding="utf-8")


class GlobalHotkey:
    HOTKEY_ID = 1

    def __init__(self, on_trigger):
        self.on_trigger = on_trigger
        self._thread = None
        self._tid = None
        self._registered = False
        self._ready = threading.Event()
        self._error = ""

    def start(self):
        if sys.platform != "win32":
            return False, "Global hotkey is Windows-only."
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        self._ready.wait(timeout=2)
        if self._registered:
            return True, f"Hotkey active: {HOTKEY_LABEL}"
        return False, self._error or f"Could not register {HOTKEY_LABEL}."

    def _loop(self):
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        user32.GetMessageW.argtypes = [
            ctypes.POINTER(wintypes.MSG),
            wintypes.HWND,
            wintypes.UINT,
            wintypes.UINT,
        ]
        user32.GetMessageW.restype = ctypes.c_int

        self._tid = kernel32.GetCurrentThreadId()
        ok = user32.RegisterHotKey(None, self.HOTKEY_ID, HOTKEY_MODIFIERS, VK_SPACE)
        if not ok:
            self._error = f"{HOTKEY_LABEL} is already in use by another app."
            self._ready.set()
            return

        self._registered = True
        self._ready.set()
        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY and msg.wParam == self.HOTKEY_ID:
                    self.on_trigger()
        finally:
            user32.UnregisterHotKey(None, self.HOTKEY_ID)
            self._registered = False

    def stop(self):
        if sys.platform == "win32" and self._registered and self._tid:
            ctypes.windll.user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
        if self._thread is not None:
            self._thread.join(timeout=2)

def _format_result_text(raw):
    text = str(raw or "").strip()
    if text.startswith("{") and text.endswith("}"):
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return text
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            lines = []
            if "starting_cart_count" in data:
                lines.append(f"Starting cart count: {data['starting_cart_count']}")
            lines.append("Products added:")
            for i, item in enumerate(data["items"], 1):
                title = str(item.get("title", "Unknown item")).strip()
                variant = str(item.get("variant") or item.get("color") or "").strip()
                price = str(item.get("price", "")).strip()
                entry = f"{i}. {title}"
                if variant:
                    entry += f" ({variant})"
                if price:
                    entry += f" — {price}"
                lines.append(entry)
            if "final_cart_count" in data:
                lines.append(f"Final cart count: {data['final_cart_count']}")
            return "\n".join(lines)
    return text

class AgentBridge:
    def __init__(self, store):
        self._store = store
        self._runner = runner.BrowserRunner()
        self._window = None
        self._visible = True
        self._topmost = True
        self._running = False
        self._closing = False
        self._freeform_att = ""
        self._gmail_att = ""
        self._att_slot_in_flight = None
        self._hotkey_ok = False
        self._hotkey_msg = ""
        self._voice = voice.VoiceRecorder()

    def _emit(self, payload):
        if not self._window or self._closing:
            return
        try:
            self._window.evaluate_js(f"window.appEvent && window.appEvent({json.dumps(payload)})")
        except Exception:
            pass

    def _screen_max_height(self):
        if sys.platform == "win32":
            return max(480, int(ctypes.windll.user32.GetSystemMetrics(1)) - 90)
        return 760

    def _toggle_visibility(self):
        if not self._window or self._closing:
            return
        if self._visible:
            self.hide_window()
        else:
            try:
                self._window.show()
                self._window.on_top = self._topmost
                self._visible = True
                self._emit({"type": "focus_prompt"})
            except Exception:
                pass

    # -------- Methods exposed to ui/index.html --------

    def get_init_state(self):
        return {
            "store": copy.deepcopy(self._store),
            "topmost": self._topmost,
            "hotkey_label": HOTKEY_LABEL,
            "hotkey_ok": self._hotkey_ok,
            "hotkey_msg": self._hotkey_msg,
        }

    def set_theme(self, theme):
        if theme in ("light", "dark"):
            self._store["theme"] = theme
            save_store(self._store)
        return {"ok": True, "theme": self._store["theme"]}

    def set_topmost(self, enabled):
        self._topmost = bool(enabled)
        try:
            self._window.on_top = self._topmost
        except Exception:
            pass
        return {"ok": True, "topmost": self._topmost}

    def set_window_height(self, height):
        try:
            target = min(max(360, int(height)), self._screen_max_height())
            self._window.resize(WIN_WIDTH, target)
        except Exception:
            pass
        return {"ok": True}

    def hide_window(self):
        try:
            self._window.hide()
            self._visible = False
        except Exception:
            pass
        return {"ok": True}

    def _finish_recording_and_transcribe(self):
        audio = self._voice.stop_and_collect()
        if audio is None:
            return

        self._emit({
            "type": "mic_state",
            "state": "transcribing",
            "title": "Transcribing...",
            "message": "",
        })

        def _status(state, title, message):
            self._emit({"type": "mic_state", "state": state, "title": title, "message": message})

        def _worker():
            text, err = self._voice.transcribe(audio, on_status=_status)
            self._emit({"type": "mic_state", "state": "idle"})
            if text:
                self._emit({"type": "mic_text", "text": text})
            elif err:
                self._emit({"type": "error", "title": "Voice input", "message": err})

        threading.Thread(target=_worker, daemon=True).start()

    def toggle_mic(self):
        if self._voice.is_transcribing:
            return {"ok": False}

        if self._voice.is_recording:
            self._finish_recording_and_transcribe()
            return {"ok": True}

        ok, msg = self._voice.start(on_auto_stop=self._finish_recording_and_transcribe)
        if ok:
            self._emit({
                "type": "mic_state",
                "state": "listening",
                "title": "Listening...",
                "message": msg,
            })
            return {"ok": True}

        self._emit({"type": "error", "title": "Microphone error", "message": msg})
        return {"ok": False}

    def pick_attachment(self, slot):
        dialog_type = getattr(getattr(webview, "FileDialog", None), "OPEN", None)
        if dialog_type is None:
            dialog_type = webview.OPEN_DIALOG
        try:
            selected = self._window.create_file_dialog(dialog_type)
        except Exception:
            selected = None

        if not selected:
            return {"ok": False, "name": ""}

        path = selected[0] if isinstance(selected, (list, tuple)) else str(selected)
        if slot == "freeform":
            self._freeform_att = path
        else:
            self._gmail_att = path
        return {"ok": True, "name": Path(path).name}

    def clear_attachment(self, slot):
        if slot == "freeform":
            self._freeform_att = ""
        else:
            self._gmail_att = ""
        return {"ok": True}

    def _resolve_gmail_recipient(self, raw):
        val = (raw or "").strip()
        return self._store["defaults"]["contacts"].get(val.lower(), val)

    def _build_spec(self, site, params):
        p = dict(params or {})
        if site == "youtube":
            return tasks.build_youtube_task(**p)
        if site == "gmail":
            p["recipient"] = self._resolve_gmail_recipient(p.get("recipient", ""))
            p["account_index"] = int(
                p.get("account_index", self._store["defaults"]["gmail"].get("account_index", 0))
            )
            p["attachment_path"] = p.get("attachment_path") or self._gmail_att
            return tasks.build_gmail_task(**p)
        if site == "amazon":
            return tasks.build_amazon_task(**p)
        return tasks.build_general_task(**p)

    def _launch_spec(self, spec, label, att_slot=None):
        if self._running or self._runner.is_busy():
            self._emit({"type": "error", "title": "Already running", "message": "Wait for the current task to finish."})
            return

        secs = self._runner.seconds_since_last_run()
        cooldown = secs if (secs is not None and secs < 45) else None
        self._running = True
        self._att_slot_in_flight = att_slot
        self._emit({"type": "running", "label": label, "cooldown": cooldown})

        def _on_done(outcome):
            self._running = False
            cleared = None
            if outcome["ok"]:
                if self._att_slot_in_flight == "freeform":
                    self._freeform_att = ""
                    cleared = "freeform"
                elif self._att_slot_in_flight == "gmail":
                    self._gmail_att = ""
                    cleared = "gmail"
                u = outcome.get("usage") or {}
                stats = (
                    f"{outcome['steps']} steps · {outcome['duration']}s · "
                    f"{u.get('input', 0):,} in ({u.get('cache_read', 0):,} cached), "
                    f"{u.get('output', 0):,} out"
                )
                self._emit({
                    "type": "done",
                    "result": _format_result_text(outcome.get("result")),
                    "stats": stats,
                    "cleared_slot": cleared,
                })
            else:
                self._emit({
                    "type": "error",
                    "title": "Task failed",
                    "message": outcome.get("error") or "Unknown error.",
                })
            self._att_slot_in_flight = None

        self._runner.run_async(spec, on_done=_on_done)

    def start_freeform(self, text, mode="run"):
        text = (text or "").strip()
        if not text:
            self._emit({"type": "error", "title": "Empty prompt", "message": "Type a task first."})
            return {"ok": False}
        if self._running:
            self._emit({"type": "error", "title": "Already running", "message": "Wait for the current task to finish."})
            return {"ok": False}

        defaults_snap = copy.deepcopy(self._store["defaults"])
        att = self._freeform_att
        self._emit({"type": "planning"})

        def _worker():
            try:
                planned = planner.plan_from_text(text, defaults=defaults_snap, attachment_path=att)
            except Exception as exc:
                self._emit({"type": "error", "title": "Input error", "message": str(exc)})
                return

            if mode == "fill":
                gmail_att_name = ""
                if str(planned["plan"].get("site", "")).lower() == "gmail" and att:
                    self._gmail_att = att
                    gmail_att_name = Path(att).name
                self._emit({
                    "type": "filled",
                    "plan": planned["plan"],
                    "source": planned["source"],
                    "error": planned.get("error"),
                    "gmail_att": gmail_att_name,
                })
                return

            slot = "freeform" if (att and planned["spec"].get("workspace")) else None
            self._launch_spec(planned["spec"], f"prompt ({planned['source']})", att_slot=slot)

        threading.Thread(target=_worker, daemon=True).start()
        return {"ok": True}

    def run_card(self, site, params):
        try:
            spec = self._build_spec(site, params)
            slot = "gmail" if (site == "gmail" and spec.get("workspace")) else None
            self._launch_spec(spec, f"{site} card", att_slot=slot)
            return {"ok": True}
        except Exception as exc:
            self._emit({"type": "error", "title": f"{site.title()} input error", "message": str(exc)})
            return {"ok": False, "error": str(exc)}

    def run_preset(self, index):
        try:
            preset = self._store["presets"][int(index)]
            site = preset.get("site", "general")
            params = dict(preset.get("params") or {})
            spec = self._build_spec(site, params)
            self._launch_spec(spec, preset.get("name", "preset"))
            return {"ok": True}
        except Exception as exc:
            self._emit({"type": "error", "title": "Preset error", "message": str(exc)})
            return {"ok": False, "error": str(exc)}

    def save_preset(self, name, site, params):
        name = (name or "").strip()
        if not name:
            return {"ok": False, "error": "Enter a preset name."}
        saved_params = dict(params or {})
        if site == "gmail":
            saved_params["recipient"] = self._resolve_gmail_recipient(saved_params.get("recipient", ""))
            saved_params["attachment_path"] = self._gmail_att
            saved_params["account_index"] = int(self._store["defaults"]["gmail"].get("account_index", 0))
        self._store["presets"].append({"name": name, "site": site, "params": saved_params})
        save_store(self._store)
        return {"ok": True, "store": copy.deepcopy(self._store)}

    def delete_preset(self, index):
        idx = int(index)
        if 0 <= idx < len(self._store["presets"]):
            removed = self._store["presets"].pop(idx)
            save_store(self._store)
            return {"ok": True, "removed": removed.get("name", ""), "store": copy.deepcopy(self._store)}
        return {"ok": False, "error": "Preset not found."}

    def save_defaults(self, patch):
        try:
            d = self._store["defaults"]
            if "youtube" in patch:
                d["youtube"].update(patch["youtube"])
            if "gmail" in patch:
                patch["gmail"]["account_index"] = int(patch["gmail"].get("account_index", 0))
                d["gmail"].update(patch["gmail"])
            if "amazon" in patch:
                d["amazon"].update(patch["amazon"])
            save_store(self._store)
            return {"ok": True, "store": copy.deepcopy(self._store)}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def add_channel_alias(self, alias, handle):
        a = (alias or "").strip().lower()
        h = (handle or "").strip().lstrip("@")
        if not a or not h:
            return {"ok": False, "error": "Enter both a nickname and a channel handle."}
        self._store["defaults"]["favorite_channels"][a] = h
        save_store(self._store)
        return {"ok": True, "store": copy.deepcopy(self._store)}

    def remove_channel_alias(self, alias):
        self._store["defaults"]["favorite_channels"].pop((alias or "").lower(), None)
        save_store(self._store)
        return {"ok": True, "store": copy.deepcopy(self._store)}

    def add_contact_alias(self, alias, email):
        a = (alias or "").strip().lower()
        m = (email or "").strip()
        if not a or "@" not in m:
            return {"ok": False, "error": "Enter a nickname and a valid email address."}
        self._store["defaults"]["contacts"][a] = m
        save_store(self._store)
        return {"ok": True, "store": copy.deepcopy(self._store)}

    def remove_contact_alias(self, alias):
        self._store["defaults"]["contacts"].pop((alias or "").lower(), None)
        save_store(self._store)
        return {"ok": True, "store": copy.deepcopy(self._store)}

    def stop_browser(self):
        if self._running:
            self._emit({"type": "error", "title": "Task active", "message": "Cannot close browser while a task is running."})
            return {"ok": False}

        def _close():
            self._runner.stop_browser()
            self._emit({"type": "browser_closed"})

        threading.Thread(target=_close, daemon=True).start()
        return {"ok": True}

    def shutdown(self):
        self._closing = True
        self._voice.cancel()
        self._runner.shutdown()


if __name__ == "__main__":
    store = load_store()
    bridge = AgentBridge(store)
    hotkey = GlobalHotkey(bridge._toggle_visibility)
    hk_ok, hk_msg = hotkey.start()
    bridge._hotkey_ok = hk_ok
    bridge._hotkey_msg = hk_msg

    start_bg = "#121211" if store.get("theme") == "dark" else "#f6f6f4"
    window = webview.create_window(
        "Browser Agent Hub",
        url=UI_PATH.as_uri(),
        js_api=bridge,
        width=WIN_WIDTH,
        height=COMPACT_HEIGHT,
        min_size=(580, 360),
        on_top=True,
        background_color=start_bg,
    )
    bridge._window = window

    def _on_closing():
        hotkey.stop()
        bridge.shutdown()

    window.events.closing += _on_closing
    webview.start(debug=False)