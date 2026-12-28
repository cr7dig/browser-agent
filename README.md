# Browser Agent Hub

A lightweight, local-first Windows desktop launcher for running everyday browser automation tasks from one prompt bar, voice command, or expandable site card — powered by `browser-use`, the Google Gemini API (free tier), and local `faster-whisper`.

<!-- Gonna add main hero screenshot here once uploaded:
![Browser Agent Hub — compact light mode](screenshots/hub-compact-light.png)
--><img width="833" height="503" alt="Screenshot 2026-12-28 144012" src="https://github.com/user-attachments/assets/ba57c9d0-4c33-49b4-9dd7-46e680736e1f" />


## Features

- **Minimal floating command bar:** Always-on-top `pywebview` window (local HTML/CSS/JS) with light and dark modes, subtle expandable site cards, saved preset chips, window pinning, and a Windows global hotkey (`Ctrl + Alt + Space` to toggle, `Esc` to close an open panel or hide).
- **Hybrid prompt router (`planner.py`):** Matches frequent saved-channel YouTube commands (including sort, quality, fullscreen, and positional picks like `"4th latest"`) with deterministic Python rules using **0 LLM calls**. Falls back to a single text-only Gemini JSON planner (`gemini-3.5-flash-lite`, with a `503` retry and `gemini-3.6-flash` backup) for messy natural language, relative date calculation (e.g., `"7am tmrw"`), and email drafting.
- **Offline voice-to-prompt (`voice.py`):** Click-to-record, click-to-transcribe microphone input using `sounddevice` and local `faster-whisper` (`base.en`, CPU `int8`). Loads lazily on first click and filters silence, adding no extra Gemini API requests.
- **Reusable site playbooks (`tasks.py`):**
  - **YouTube:** Channel or topic search, Popular/Latest sorting, duration filters, positional or random video selection, single-step JS quality selection, and playback/fullscreen handling.
  - **Gmail:** Pre-filled compose URLs (`view=cm&fs=1`), local attachment staging via `uploads/`, and `send`, `draft`, or `schedule` modes.
  - **Amazon:** Non-sponsored JS result extraction, variant/color/size checks, `compare`, `add_to_cart` (with `#nav-cart-count` baseline polling to avoid duplicate clicks), and `checkout` modes with `allowed_domains` enforcement and a pre-payment stop before *"Place Your Order"*.
  - **General web tasks:** Fallback playbook for anything outside the three core cards.
- **Persistent background runner (`runner.py`):** Runs `browser-use` on a dedicated background `asyncio` event loop thread so the UI stays responsive, keeps the browser window open (`keep_alive=True`) across consecutive tasks sharing the same domain policy, and automatically restarts the browser when switching `allowed_domains`.
- **Local presets & defaults (`presets.json`):** Stores theme preference, default YouTube quality/fullscreen settings, default Gmail/Amazon actions, favorite channel aliases, contact nicknames, and 1-click preset chips.

<!-- Gonna add expanded card / dark mode screenshots yaha pe once uploaded:
| Dark mode (expanded card) | Completed run status |
| :---: | :---: |
| ![Dark mode card](screenshots/hub-dark-expanded.png) | ![Completed run](screenshots/hub-run-done.png) |
--><img width="997" height="876" alt="Screenshot 2026-12-28 144226" src="https://github.com/user-attachments/assets/25e93baf-51c3-42b4-86cf-1a5a68a2fcb7" />

<img width="833" height="803" alt="Screenshot 2026-12-28 144620" src="https://github.com/user-attachments/assets/2e8717d0-fb86-41c9-83b8-4b55e88ea82f" />

<img width="833" height="503" alt="Screenshot 2026-12-28 145302" src="https://github.com/user-attachments/assets/45fbeda4-2973-498a-841f-19719801ae41" />



## Project Structure

```text
my-browser-agent/
├── app.py           # pywebview window, JS-Python bridge, presets store & Windows hotkey
├── ui/
│   └── index.html   # Self-contained HTML/CSS/JS UI (light/dark tokens, accordions, SVGs)
├── planner.py       # Rule-based shortcut router + 1-call Gemini JSON fallback planner
├── tasks.py         # Site playbooks and task-spec builders (YouTube, Gmail, Amazon, general)
├── runner.py        # Thread-safe persistent BrowserRunner wrapping browser-use
├── voice.py         # Local sounddevice + faster-whisper voice transcription
├── .env.example     # Sample environment file for your Gemini API key
└── presets.json     # Auto-generated local config & saved presets (gitignored)
```

## Tech Stack

- **OS & Runtime:** Windows, Python 3.13+
- **Browser Automation:** `browser-use==1.0.12` with Chromium / Microsoft Edge persistent profile
- **LLM API:** Google Gemini API via Google AI Studio (`gemini-3.5-flash-lite` primary; `gemini-3.6-flash` fallback on HTTP `503`)
- **Voice Input:** `sounddevice`, `numpy`, `faster-whisper` (`base.en` local CPU model)
- **Desktop UI:** `pywebview` (Edge WebView2), vanilla HTML/CSS/JS, inline SVGs

## Setup

1. **Clone the repository**
   ```powershell
   git clone [https://github.com/cr7dig/my-browser-agent.git](https://github.com/cr7dig/my-browser-agent.git)
   cd my-browser-agent
   ```

2. **Install dependencies**
   ```powershell
   pip install browser-use==1.0.12 pywebview python-dotenv sounddevice numpy faster-whisper
   ```

3. **Configure your API key**
   Create a `.env` file in the project root (or copy `.env.example`):
   ```env
   GOOGLE_API_KEY=your_google_ai_studio_api_key
   ```
   Each user should generate their own free key in Google AI Studio so free-tier rate limits (`15 RPM` on Flash-Lite) aren't shared.

4. **Run the hub**
   ```powershell
   python app.py
   ```
   On first launch, `presets.json` is generated automatically. The first time you click the mic button, `faster-whisper` downloads the `base.en` model (~145 MB) once and caches it locally (no Hugging Face token required for public model downloads).

## Usage & Shortcuts

- **Hero prompt bar:** Type (or speak) any task and press `Enter` or **Run**. Click **Review in card →** to inspect or tweak parsed fields before launching.
- **Profile tiles:** Click **YouTube**, **Gmail**, or **Amazon** to expand essential fields; secondary options sit under **More options**.
- **Saved presets:** Pin recurring card configurations as 1-click chips using **Save preset**.
- **Keyboard shortcuts:**
  - `Ctrl + Alt + Space` — show or hide the window globally on Windows
  - `Esc` — close the open card first, or hide the hub from compact view
- **Browser profile:** By default, `runner.py` stores the persistent Chromium/Edge profile in `edge-profile/` (update `DEFAULT_PROFILE_DIR` inside `runner.py` if using a different browser/profile folder).

## Safety, Privacy & Notes

- **Never commit secrets or local profiles:** Keep `.env`, `edge-profile/`, `chromium-profile/`, `uploads/`, and `presets.json` in `.gitignore`.
- **Checkout & login guardrails:** Amazon tasks restrict navigation via `allowed_domains` and are instructed to stop before *"Place Your Order"*, card/UPI entry, or address changes. CAPTCHAs and login walls stop for manual takeover.
- **Platform notes:** Global hotkey registration uses Windows `ctypes` (`user32.RegisterHotKey`). Because this runs on small free-tier models with `max_steps` caps, dynamic sites like YouTube and Amazon may occasionally take extra steps or require minor selector updates over time.

## Planned Improvements

- More specific use cases to be defined and set rules for the same to cater to more tasks
- Optional `sender_name` sign-off setting for AI-drafted Gmail messages
- Configurable global hotkey and custom browser executable selector inside Defaults
