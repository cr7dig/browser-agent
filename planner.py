import json
import os
import re
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv

import tasks

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

PLANNER_MODEL = "gemini-3.5-flash-lite"

# Default preferences used whenever the user doesn't mention a setting
DEFAULT_SETTINGS = {
    "youtube": {
        "sort": "any",
        "duration": "any",
        "pick": "first",
        "quality": "1080p",
        "fullscreen": True,
    },
    "gmail": {
        "action": "send",
        "account_index": 0,
    },
    "amazon": {
        "action": "checkout",
        "domain": "amazon.in",
    },
    # Lowercase nickname -> YouTube handle (without @)
    "favorite_channels": {
        "sidemen": "Sidemen",
    },
    # Lowercase nickname -> email address (add your own later via presets.json)
    "contacts": {},
}

_BLOCKED_RULE_WORDS = re.compile(
    r"\b(email|mail|gmail|amazon|http|https|www|schedule|draft|buy|order|cart|compare)\b"
)
_QUALITY_RE = re.compile(r"\b(144p|240p|360p|480p|720p|1080p|1440p|2160p|4k|auto|default)\b")
_NO_FULLSCREEN_RE = re.compile(r"\b(no|without|not|off|non)\s+full\s*screen\b")
_FULLSCREEN_RE = re.compile(r"\bfull\s*screen\b")
_FILLER_WORDS = {
    "play", "open", "show", "watch", "on", "youtube", "yt",
    "video", "videos", "channel", "from", "the", "in", "with", "of", "me",
}
_TIME_UNIT_RE = re.compile(
    r"\b\d+\s*(?:s|sec|secs|second|seconds|m|min|mins|minute|minutes|h|hr|hrs|hour|hours)\b"
)
_NUM_ORDINAL_RE = re.compile(r"\b(\d+)(?:st|nd|rd|th)\b")
_WORD_ORDINALS = {
    "first": 1,
    "second": 2,
    "third": 3,
    "fourth": 4,
    "fifth": 5,
    "sixth": 6,
    "seventh": 7,
    "eighth": 8,
    "ninth": 9,
    "tenth": 10,
}
_WORD_ORDINAL_RE = re.compile(r"\b(" + "|".join(_WORD_ORDINALS) + r")\b")


def _ordinal(n):
    if 11 <= (n % 100) <= 13:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _merge_site_defaults(site_defaults, overrides):
    """Merge extracted fields onto saved defaults.
    Keeps False (e.g. fullscreen=False), skips only None or blank strings.
    """
    merged = dict(site_defaults)
    for key, value in overrides.items():
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        merged[key] = value
    return merged


def _resolve_defaults(defaults):
    base = {
        "youtube": dict(DEFAULT_SETTINGS["youtube"]),
        "gmail": dict(DEFAULT_SETTINGS["gmail"]),
        "amazon": dict(DEFAULT_SETTINGS["amazon"]),
        "favorite_channels": dict(DEFAULT_SETTINGS["favorite_channels"]),
        "contacts": dict(DEFAULT_SETTINGS["contacts"]),
    }
    if not defaults:
        return base
    for key in base:
        if key in defaults and isinstance(defaults[key], dict):
            base[key].update(defaults[key])
    return base


# =========================================================
# 1. FAST RULE-BASED ROUTER (0 API calls, no false matches)
# =========================================================

def try_rule_based_plan(text, defaults=None):
    """Matches simple saved-channel YouTube commands with 0 LLM calls.
    Returns None if anything extra/ambiguous is present so the LLM handles it.
    """
    cfg = _resolve_defaults(defaults)
    lowered = text.lower().strip()
    if not lowered or _BLOCKED_RULE_WORDS.search(lowered) or _TIME_UNIT_RE.search(lowered):
        return None

    channels = cfg["favorite_channels"]
    for alias, handle in sorted(channels.items(), key=lambda kv: len(kv[0]), reverse=True):
        pattern = re.compile(rf"\b{re.escape(alias.lower())}(?:['’]s)?\b")
        if not pattern.search(lowered):
            continue

        remainder = pattern.sub(" ", lowered)

        fullscreen = None
        if _NO_FULLSCREEN_RE.search(remainder):
            fullscreen = False
            remainder = _NO_FULLSCREEN_RE.sub(" ", remainder)
        elif _FULLSCREEN_RE.search(remainder):
            fullscreen = True
            remainder = _FULLSCREEN_RE.sub(" ", remainder)

        quality = None
        q_match = _QUALITY_RE.search(remainder)
        if q_match:
            quality = q_match.group(1)
            remainder = _QUALITY_RE.sub(" ", remainder, count=1)

        sort = None
        if re.search(r"\b(most\s+viewed|popular|top)\b", remainder):
            sort = "popular"
            remainder = re.sub(r"\b(most\s+viewed|popular|top)\b", " ", remainder)
        elif re.search(r"\b(latest|newest|recent)\b", remainder):
            sort = "latest"
            remainder = re.sub(r"\b(latest|newest|recent)\b", " ", remainder)

        num_matches = _NUM_ORDINAL_RE.findall(remainder)
        word_matches = _WORD_ORDINAL_RE.findall(remainder)
        if len(num_matches) + len(word_matches) > 1:
            return None

        position = None
        if num_matches:
            position = int(num_matches[0])
            remainder = _NUM_ORDINAL_RE.sub(" ", remainder, count=1)
        elif word_matches:
            position = _WORD_ORDINALS[word_matches[0]]
            remainder = _WORD_ORDINAL_RE.sub(" ", remainder, count=1)

        if position is not None and not (1 <= position <= 20):
            return None

        cleaned = re.sub(r"[^\w\s]", " ", remainder)
        leftover_words = [w for w in cleaned.split() if w not in _FILLER_WORDS]
        if leftover_words:
            return None

        pick = None
        extra = ""
        if position == 1:
            pick = "first"
        elif position is not None:
            pick = "first"
            extra = f"Play the {_ordinal(position)} video (urls[{position - 1}])"

        return {
            "site": "youtube",
            "channel": handle,
            "query": "",
            "sort": sort,
            "duration": None,
            "pick": pick,
            "quality": quality,
            "fullscreen": fullscreen,
            "extra": extra,
        }

    return None


# =========================================================
# 2. 1-SHOT GEMINI TEXT PLANNER (no screenshots, JSON only)
# =========================================================

def _build_planner_system_prompt(cfg):
    now_str = datetime.now().strftime("%A, %B %d, %Y at %I:%M %p")
    aliases = json.dumps(cfg["favorite_channels"])
    contacts = json.dumps(cfg["contacts"])

    return f"""You convert a user's browser request into ONE JSON object for a task builder.
Current local date and time: {now_str}
Known YouTube channel aliases: {aliases}
Known email contact aliases: {contacts}

Return ONLY valid JSON matching ONE of these four shapes:

1. YouTube:
{{
  "site": "youtube",
  "channel": "",
  "query": "",
  "sort": null,
  "duration": null,
  "pick": null,
  "quality": null,
  "fullscreen": null,
  "extra": ""
}}
- sort: "popular", "latest", "any", or null (use null unless user specifies)
- duration: "short", "medium", "long", a phrase like "around 20 minutes", or null
- pick: "random", "first", or null
- quality: e.g. "1080p", "720p", "144p", "auto", or null
- fullscreen: true, false, or null
- If the user requests a specific position (e.g., "2nd", "4th latest", "fourth video", "third result"), put it explicitly in "extra" as "Play the <N>th video (urls[<N-1>])" (for example, "4th latest" -> "sort": "latest", "extra": "Play the 4th video (urls[3])"). Never drop positional words.- If the user requests a specific position (e.g., "2nd", "4th latest", "fourth video", "third result"), put it explicitly in "extra" as "Play the <N>th video (urls[<N-1>])" (for example, "4th latest" -> "sort": "latest", "extra": "Play the 4th video (urls[3])"). Never drop positional words.

2. Gmail:
{{
  "site": "gmail",
  "action": null,
  "recipient": "",
  "subject": "",
  "body": "",
  "schedule_for": "",
  "extra": ""
}}
- action: "send", "draft", "schedule", or null
- Resolve contact aliases into email addresses when known.
- If the user asks you to write/generate the subject or body, write a clean, natural, concise one.
- For "schedule", compute schedule_for in 24-hour "YYYY-MM-DD HH:MM" format using the current local date and time above.

3. Amazon:
{{
  "site": "amazon",
  "action": null,
  "product": "",
  "variant_or_filter": "",
  "domain": null,
  "extra": ""
}}
- action: "compare" (browse/show options), "add_to_cart", "checkout", or null
- variant_or_filter: size, color, storage, price cap like "under 1500", or ""
- domain: e.g. "amazon.in", "amazon.com", or null

4. Anything else:
{{
  "site": "general",
  "prompt": "",
  "extra": ""
}}

Rules:
- Leave any preference as null if the user did not explicitly state it so saved defaults apply.
- Do not invent an email address or product that isn't implied by the request or contacts map.
- Output raw JSON only, with no markdown fences or commentary."""


def _post_planner_request(model_name, payload, api_key, timeout):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def call_gemini_planner(text, defaults=None, timeout=25):
    api_key = os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError("GOOGLE_API_KEY not found in .env.")

    cfg = _resolve_defaults(defaults)
    payload = {
        "systemInstruction": {
            "parts": [{"text": _build_planner_system_prompt(cfg)}]
        },
        "contents": [
            {"role": "user", "parts": [{"text": text.strip()}]}
        ],
        "generationConfig": {
            "temperature": 0.0,
            "responseMimeType": "application/json",
        },
    }

    # Retry primary model once on temporary 503 spikes, then try backup free model once
    attempts = [
        (PLANNER_MODEL, 0),
        (PLANNER_MODEL, 1.5),
        ("gemini-3.6-flash", 0),
    ]
    data = None
    last_error = None

    for model_name, wait_seconds in attempts:
        if wait_seconds:
            time.sleep(wait_seconds)
        try:
            data = _post_planner_request(model_name, payload, api_key, timeout)
            break
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="ignore")[:300]
            last_error = RuntimeError(f"Gemini planner HTTP {exc.code} ({model_name}): {body}")
            if exc.code == 503:
                continue
            raise last_error from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Gemini planner network error: {exc.reason}") from exc

    if data is None:
        raise last_error or RuntimeError("Gemini planner failed after retries.")

    candidates = data.get("candidates") or []
    if not candidates:
        raise ValueError("Gemini planner returned no candidates.")

    parts = candidates[0].get("content", {}).get("parts") or []
    text_parts = [p["text"] for p in parts if "text" in p and not p.get("thought")]
    raw_json = "".join(text_parts).strip()
    raw_json = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_json).strip()

    parsed = json.loads(raw_json)
    if not isinstance(parsed, dict) or "site" not in parsed:
        raise ValueError(f"Unexpected planner JSON shape: {raw_json[:200]}")
    return parsed


# =========================================================
# 3. CONVERT ANY PLAN DICT INTO A tasks.py 5-KEY DICT
# =========================================================

def plan_to_task_spec(plan, defaults=None, attachment_path="", raw_text=""):
    cfg = _resolve_defaults(defaults)
    site = str(plan.get("site") or "general").strip().lower()

    if site == "youtube":
        opts = _merge_site_defaults(cfg["youtube"], {
            "sort": plan.get("sort"),
            "duration": plan.get("duration"),
            "pick": plan.get("pick"),
            "quality": plan.get("quality"),
            "fullscreen": plan.get("fullscreen"),
        })
        return tasks.build_youtube_task(
            channel=str(plan.get("channel") or ""),
            query=str(plan.get("query") or ""),
            sort=str(opts["sort"]),
            duration=str(opts["duration"]),
            pick=str(opts["pick"]),
            quality=str(opts["quality"]),
            fullscreen=bool(opts["fullscreen"]),
            extra=str(plan.get("extra") or ""),
        )

    if site == "gmail":
        opts = _merge_site_defaults(cfg["gmail"], {
            "action": plan.get("action"),
            "account_index": plan.get("account_index"),
        })
        return tasks.build_gmail_task(
            recipient=str(plan.get("recipient") or ""),
            subject=str(plan.get("subject") or ""),
            body=str(plan.get("body") or ""),
            attachment_path=attachment_path,  # always comes from caller/UI
            action=str(opts["action"]),
            schedule_for=str(plan.get("schedule_for") or ""),
            account_index=int(opts["account_index"]),
            extra=str(plan.get("extra") or ""),
        )

    if site == "amazon":
        opts = _merge_site_defaults(cfg["amazon"], {
            "action": plan.get("action"),
            "domain": plan.get("domain"),
        })
        return tasks.build_amazon_task(
            product=str(plan.get("product") or ""),
            variant_or_filter=str(plan.get("variant_or_filter") or ""),
            action=str(opts["action"]),
            domain=str(opts["domain"]),
            extra=str(plan.get("extra") or ""),
        )

    prompt = str(plan.get("prompt") or raw_text or "").strip()
    return tasks.build_general_task(prompt=prompt, extra=str(plan.get("extra") or ""))


def plan_from_text(text, defaults=None, attachment_path="", use_llm=True):
    """Main entry point: rules first (0 calls), then 1-shot Gemini text planner."""
    text = text.strip()
    if not text:
        raise ValueError("Please enter a task.")

    rule_plan = try_rule_based_plan(text, defaults=defaults)
    if rule_plan is not None:
        spec = plan_to_task_spec(rule_plan, defaults=defaults, attachment_path=attachment_path, raw_text=text)
        return {"source": "rules", "plan": rule_plan, "spec": spec, "error": None}

    if not use_llm:
        general_plan = {"site": "general", "prompt": text, "extra": ""}
        spec = plan_to_task_spec(general_plan, defaults=defaults, attachment_path=attachment_path, raw_text=text)
        return {"source": "general_no_llm", "plan": general_plan, "spec": spec, "error": None}

    try:
        llm_plan = call_gemini_planner(text, defaults=defaults)
    except (RuntimeError, ValueError, json.JSONDecodeError) as exc:
        fallback_plan = {"site": "general", "prompt": text, "extra": ""}
        spec = plan_to_task_spec(fallback_plan, defaults=defaults, attachment_path=attachment_path, raw_text=text)
        return {"source": "fallback", "plan": fallback_plan, "spec": spec, "error": str(exc)}

    # Validation errors (like missing email recipient) bubble up so the UI can ask the user
    spec = plan_to_task_spec(llm_plan, defaults=defaults, attachment_path=attachment_path, raw_text=text)
    return {"source": "llm", "plan": llm_plan, "spec": spec, "error": None}