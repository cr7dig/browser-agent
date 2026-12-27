import shutil
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, urlencode

# Uses the folder where tasks.py lives (portable across laptops)
BASE_DIR = Path(__file__).resolve().parent
UPLOADS_DIR = BASE_DIR / "uploads"

# =========================================================
# 1. REUSABLE SITE PLAYBOOKS (how the site works + safety)
# =========================================================

YOUTUBE_RULES = """
- After goto_url on a YouTube channel or search page, call wait_for_load() and pause briefly (import time; time.sleep(2)) before inspecting videos so the grid finishes loading.
- If asked to sort by Popular, click the Popular tab first and sleep ~1.5s before collecting URLs. (Channel /videos pages are already sorted by Latest—do not click Latest.)
- Unless a specific video length/duration filter is requested, collect deduplicated watch URLs in ONE step using this exact single-line snippet (no triple quotes, no custom selector guessing):
  import json, random
  raw = js("(() => { const s = new Set(), u = []; for (const a of document.querySelectorAll('a')) { const h = a.href || ''; if (!h.includes('/watch?')) continue; const id = new URL(h).searchParams.get('v'); if (!id || s.has(id)) continue; s.add(id); u.push('https://www.youtube.com/watch?v=' + id); if (u.length >= 20) break; } return JSON.stringify(u); })()")
  urls = json.loads(raw) if isinstance(raw, str) and raw.startswith('[') else []
  Then open the chosen URL with goto_url(urls[0]) for first, goto_url(urls[1]) for second, goto_url(urls[3]) for fourth, or goto_url(random.choice(urls)) for random (skipping index 0 if told not to pick the first).
- When a specific video length/duration is requested, check visible durations on the page (or use YouTube's Filters button for Duration) before opening a matching video.
- Extra instructions override earlier default selection wording (e.g., 'Play the 4th video (urls[3])' overrides 'first matching video').
- For YouTube Quality (replace '1080p' with the requested resolution): run all three clicks in ONE step so the menu does not detach between turns:
  import time
  g = js("(() => { const b = document.querySelector('.ytp-settings-button'); if (!b) return 'no-gear'; b.click(); return 'ok'; })()")
  time.sleep(0.4)
  q = js("(() => { const el = Array.from(document.querySelectorAll('.ytp-menuitem')).filter(e => e.offsetParent !== null).find(e => (e.innerText || '').trim().toLowerCase().startsWith('quality')); if (!el) return 'no-quality'; el.click(); return 'ok'; })()")
  time.sleep(0.4)
  p = js("(() => { const target = '1080p'; const items = Array.from(document.querySelectorAll('.ytp-menuitem')).filter(e => e.offsetParent !== null); const hit = items.find(e => { const t = (e.innerText || '').toLowerCase(); return t.includes(target) && !t.includes('premium'); }) || items.find(e => (e.innerText || '').toLowerCase().includes(target)); if (!hit) return 'no-match'; hit.click(); return (hit.innerText || '').trim(); })()")
  Only fall back to bu.state() / bu.click(id) if g, q, or p returns a 'no-...' message.
- Only AFTER setting quality, close any lingering menu with press_key("Escape"), focus the player and ensure playback with js("(() => { const p = document.querySelector('#movie_player'); if (p) p.focus(); const v = document.querySelector('video'); if (v && v.paused) v.play(); return !!p; })()"), then call press_key("f") once.
- Check !!document.fullscreenElement once. If false, retry press_key("f") once more—do NOT call bu.click on the hidden Full screen button or use JS requestFullscreen().
- Whenever you call js(...), keep it as a compact single-line string wrapped in (() => { ... })() with single quotes inside.
- Call the finish tool directly—NEVER write finish(...) inside a Python code cell (that causes NameError).
"""

GMAIL_RULES = """
- After opening the Gmail compose URL, wait about 3 seconds (e.g., time.sleep(3)) before inspecting the page or taking a screenshot so the Compose screen finishes loading.
- Do NOT use raw CDP commands or guess coordinates with click_at_xy.
- To, Subject, and Body are pre-filled from the compose URL. Do not rewrite them unless extra instructions ask for edits.
- If attaching a file, do NOT click the paperclip icon. Use upload_file("input[name='Filedata']", filename) with the file inside the workspace (if that selector isn't found, run one js("(() => Array.from(document.querySelectorAll('input[type=file]')).map(e => ({name: e.name, id: e.id})))()") check). Wait until the attached filename appears with no upload progress bar before finalizing.
- Follow the requested email action strictly:
  - send: click Send.
  - draft: do NOT click Send or Schedule send; wait ~2 seconds so Gmail saves the draft and confirm it is saved.
  - schedule: do NOT click Send directly. Open the dropdown arrow next to Send ('More send options'), choose 'Schedule send', select 'Pick date & time', enter the requested date and time, and click 'Schedule send' to confirm.
- If a required element cannot be found after 2 tries, call finish immediately and report what failed.
- End the task by calling the finish tool directly, NOT inside a Python code cell.
"""

AMAZON_RULES = """
- After goto_url on an Amazon search results page, call wait_for_load() and pause briefly (import time; time.sleep(2)) before running the collector JS so product cards finish rendering.
- At the start of any add_to_cart task, save the baseline cart count ONCE before opening products:
  raw_start = js("(() => { const n = document.querySelector('#nav-cart-count'); return n ? (parseInt(n.innerText, 10) || 0) : 0; })()")
  start_count = int(str(raw_start).strip()) if str(raw_start).strip().isdigit() else 0
  Track target_count (1 by default, or the number requested in Extra instructions, e.g., 2 for 'add 2 different items') and track added_asins = [] against start_count.
- On the Amazon search results page, do NOT use bu.state() to hunt for sponsored badges, and do NOT look up backendNodeId or call getFullAXTree.
- Collect up to 5 non-sponsored results in ONE step using this exact single-line snippet (no triple quotes):
  import json
  raw = js("(() => { const out = [], seen = new Set(); for (const c of document.querySelectorAll('div[data-asin]')) { const asin = (c.getAttribute('data-asin') || '').trim(); if (!asin || seen.has(asin)) continue; const t = (c.querySelector('h2')?.innerText || '').trim(); if (!t) continue; const ls = Array.from(c.querySelectorAll('a')); if (c.querySelector('.puis-sponsored-label-text, .s-sponsored-label-info-icon, [aria-label*=Sponsored]') || ls.some(x => (x.href || '').includes('/sspa/'))) continue; const a = ls.find(x => (x.href || '').includes('/dp/')); if (!a) continue; seen.add(asin); const p = (c.querySelector('.a-price .a-offscreen')?.innerText || '').trim(); const r = (c.querySelector('.a-icon-alt')?.innerText || '').trim(); out.push({ asin, title: t.slice(0, 90), price: p, rating: r, url: a.href.split('#')[0] }); if (out.length >= 5) break; } return JSON.stringify(out); })()")
  items = json.loads(raw) if isinstance(raw, str) and raw.startswith('[') else []
- Only return a plain string, number, boolean, or JSON.stringify(...) from js(...)—never return a DOM element or NodeList (which becomes {}).
- When opening a product page, navigate in the same tab using goto_url(url) with a URL from items (check it starts with "http").
- Do NOT spend extra steps checking prices before selecting a requested size/variant.
- When a color or variant is requested (including alternatives like "blue or black"), check the selected variant on the product page BEFORE clicking Add to Cart:
  selected_variant = js("(() => { const el = document.querySelector('#variation_color_name .selection, #inline-twister-expanded-dimension-text-color_name'); return el ? el.innerText.trim() : ''; })()")
  If it does not match the requested option(s), click a matching swatch via bu.state() / bu.click(id) and re-check. If none of the requested colors exist (e.g. only Burgundy is available), skip that listing and try the next item in items.
- Before calling finish, pass plain text (NOT JSON) using the ₹ symbol and this format:
  Starting cart count: <start_count>
  Products added:
  1. <title> (<selected color/variant>) — ₹<price>
  Final cart count: <final_count>
- Extra instructions override default single-item wording (e.g., if Extra asks for 2 different items, add 2 distinct ASINs and stop once total cart count reaches start_count + 2).
- On the product page, use bu.state(), bu.click(id), and bu.type(id, text) (bu.type also selects native dropdown options) to pick any requested size/variant, verifying it is in stock after the page updates. If missing or out of stock, skip to the next item in items.
- When calling bu.click(id), pass ONLY a plain integer element ID from bu.state()—never pass a dict or object.
- To click Add to Cart ONCE and verify cleanly (do NOT double-click blindly):
  1. import time, json
  2. Read title, price, and current cart count:
     before_raw = js("(() => { const n = document.querySelector('#nav-cart-count'); return JSON.stringify({ title: (document.querySelector('#productTitle')?.innerText || '').trim().slice(0, 100), price: (document.querySelector('.a-price .a-offscreen')?.innerText || '').trim(), count: n ? (parseInt(n.innerText, 10) || 0) : -1 }); })()")
     before = json.loads(before_raw) if isinstance(before_raw, str) and before_raw.startswith('{') else {'count': -1}
  3. Click the visible Add to Cart button ONCE:
     clicked = js("(() => { const b = Array.from(document.querySelectorAll('#add-to-cart-button')).find(e => e.offsetParent !== null) || document.querySelector('#add-to-cart-button'); if (b) b.click(); return !!b; })()")
  4. Poll up to 6 seconds (1s apart) until the cart updates:
     confirmed = False; after = {'count': -1, 'url': '', 'addedText': False, 'sideSheet': False}
     for _ in range(6):
       time.sleep(1)
       after_raw = js("(() => { const t = (document.body.innerText || '').toLowerCase(); const n = document.querySelector('#nav-cart-count'); return JSON.stringify({ url: location.href, count: n ? (parseInt(n.innerText, 10) || 0) : -1, addedText: t.includes('added to cart') || t.includes('added to your cart'), sideSheet: !!document.querySelector('#attach-sidesheet-checkout-button, #sw-gtc, #hlb-ptc-btn') }); })()")
       after = json.loads(after_raw) if isinstance(after_raw, str) and after_raw.startswith('{') else after
       if (before['count'] >= 0 and after['count'] > before['count']) or after.get('sideSheet') or after.get('addedText') or '/cart' in after.get('url', '') or 'smart-wagon' in after.get('url', ''):
         confirmed = True; break
  5. Do NOT click Add to Cart a second time on the same product if confirmed is False—Amazon may still have processed it. Open https://www.amazon.in/gp/cart/view.html (or your storefront's /gp/cart/view.html) to check the real count before retrying or adding another item.
  6. When confirmed, append the product's ASIN to added_asins. Stop immediately once len(added_asins) >= target_count OR (after['count'] >= 0 and after['count'] >= start_count + target_count).
- SAFETY STOP: Never click 'Place Your Order', and never enter or modify card, UPI, bank, OTP, or address details. If you hit a CAPTCHA or Sign-In page, call finish immediately and report it.
- End the task by calling the finish tool directly, NOT inside a Python code cell.
"""

GENERAL_RULES = """
- Prefer bu.state(), bu.click(id), and bu.type(id, text) over writing DOM-scraping JS.
- Do NOT use raw CDP commands or return DOM elements from js(...)—return only plain strings, numbers, booleans, or JSON.stringify(...).
- If you run into a login wall, CAPTCHA, payment page, or final order/send confirmation not explicitly requested, stop and call finish to ask the user to take over.
- End the task by calling the finish tool directly, NOT inside a Python code cell.
"""


# =========================================================
# 2. SMALL HELPER (turns "2026-12-25 07:00" into readable text)
# =========================================================

def _format_schedule_time(schedule_for):
    raw = schedule_for.strip()
    try:
        dt = datetime.strptime(raw, "%Y-%m-%d %H:%M")
        return f"{dt.strftime('%B')} {dt.day}, {dt.year} at {dt.strftime('%I:%M %p').lstrip('0')}"
    except ValueError:
        return raw


# =========================================================
# 3. FLEXIBLE TASK BUILDERS (each returns the same 5-key dict)
# =========================================================

def build_youtube_task(
    channel="",
    query="",
    sort="any",
    duration="any",
    pick="first",
    quality="1080p",
    fullscreen=True,
    extra="",
):
    channel = channel.strip().lstrip("@")
    query = query.strip()
    sort = (sort or "any").strip().lower()
    duration = (duration or "any").strip()
    pick = (pick or "first").strip().lower()

    if channel and not query:
        url = f"https://www.youtube.com/@{quote(channel)}/videos"
        if sort == "popular":
            parts = [f"Open {url}, sort by Popular."]
        elif sort == "latest":
            parts = [f"Open {url} (already sorted by Latest)."]
        else:
            parts = [f"Open {url}."]
    else:
        search_text = f"{channel} {query}".strip()
        if not search_text:
            raise ValueError("Provide a YouTube channel handle, a search query, or both.")
        url = f"https://www.youtube.com/results?{urlencode({'search_query': search_text}, quote_via=quote)}"
        parts = [f"Open {url}."]
        if sort == "popular":
            parts.append("Prefer the most viewed matching video.")
        elif sort == "latest":
            parts.append("Prefer the most recently uploaded matching video.")

    duration_map = {
        "short": "under 4 minutes",
        "medium": "between 4 and 20 minutes",
        "long": "over 20 minutes",
    }
    if duration.lower() not in ("", "any"):
        target_length = duration_map.get(duration.lower(), duration)
        parts.append(f"Pick a video with length {target_length}.")

    if pick == "random":
        parts.append("Choose one matching video at random (do not automatically pick the first result) and play it.")
    elif extra.strip():
        parts.append("Play the matching video requested in Extra instructions (otherwise the first matching video).")
    else:
        parts.append("Play the first matching video.")

    if quality and quality.strip().lower() not in ("default", "auto"):
        parts.append(f"Set the video quality to {quality.strip()} if available.")
    if fullscreen:
        parts.append("Make sure it is playing and press 'f' for fullscreen.")
    if extra.strip():
        parts.append(f"Extra instructions: {extra.strip()}")

    needs_filtering = duration.lower() not in ("", "any") or pick == "random"
    return {
        "task": " ".join(parts),
        "rules": YOUTUBE_RULES,
        "workspace": None,
        "allowed_domains": None,
        "max_steps": 14 if needs_filtering else 12,
    }


def build_gmail_task(
    recipient,
    subject="",
    body="",
    attachment_path="",
    action="send",
    schedule_for="",
    account_index=0,
    extra="",
):
    recipient = recipient.strip()
    if not recipient:
        raise ValueError("Recipient email is required.")

    action = (action or "send").strip().lower()
    if action not in ("send", "draft", "schedule"):
        raise ValueError(f"Unsupported Gmail action '{action}'. Use 'send', 'draft', or 'schedule'.")

    if action == "schedule" and not schedule_for.strip():
        raise ValueError("schedule_for is required when action='schedule' (e.g., '2026-12-25 07:00').")

    params = urlencode(
        {
            "view": "cm",
            "fs": "1",
            "to": recipient,
            "su": subject.strip(),
            "body": body.strip(),
        },
        quote_via=quote,
    )
    compose_url = f"https://mail.google.com/mail/u/{int(account_index)}/?{params}"

    workspace = None
    parts = [
        f"Open {compose_url}.",
        f"Verify that To ('{recipient}'), Subject, and Body are filled as expected.",
    ]

    if attachment_path.strip():
        UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
        source = Path(attachment_path.strip())
        if not source.exists():
            raise FileNotFoundError(f"Could not find file: {source}")
        dest = UPLOADS_DIR / source.name
        if source.resolve() != dest.resolve():
            shutil.copy2(source, dest)
        workspace = str(UPLOADS_DIR)
        parts.append(f"Attach '{dest.name}' from the workspace and wait until it finishes uploading.")

    if action == "send":
        parts.append("Click Send.")
    elif action == "draft":
        parts.append("Do NOT click Send or Schedule send. Wait ~2 seconds so Gmail saves it as a Draft, then confirm it is saved.")
    else:
        when = _format_schedule_time(schedule_for)
        parts.append(
            f"Do NOT click Send directly. Open 'More send options' next to Send, click 'Schedule send', "
            f"choose 'Pick date & time', set it to {when}, and click 'Schedule send' to confirm."
        )

    if extra.strip():
        parts.append(f"Extra instructions: {extra.strip()}")

    return {
        "task": " ".join(parts),
        "rules": GMAIL_RULES,
        "workspace": workspace,
        "allowed_domains": None,
        "max_steps": 14 if action == "schedule" else 12,
    }


def build_amazon_task(
    product,
    variant_or_filter="",
    action="checkout",
    domain="amazon.in",
    extra="",
):
    product = product.strip()
    if not product:
        raise ValueError("Product name is required.")

    action = (action or "checkout").strip().lower()
    if action not in ("compare", "add_to_cart", "checkout"):
        raise ValueError(f"Unsupported Amazon action '{action}'. Use 'compare', 'add_to_cart', or 'checkout'.")

    variant = variant_or_filter.strip()
    search_text = f"{product} {variant}".strip()
    search_url = f"https://www.{domain}/s?{urlencode({'k': search_text}, quote_via=quote)}"

    variant_note = f"matching '{variant}' " if variant else ""

    if action == "compare":
        task_text = (
            f"Open {search_url}. Collect up to 5 non-sponsored '{product}' results {variant_note}"
            f"using the JS snippet in your rules (skipping ads). "
            f"Finish with a concise comparison of the top 3 matching options (title, price, rating, and URL). "
            f"Do NOT add anything to cart or go to checkout."
        )
        max_steps = 10
    elif action == "add_to_cart":
        count_note = (
            " Follow the item count requested in Extra instructions (otherwise add 1 matching item)."
            if extra.strip()
            else " Open the best matching item and add 1 item to cart."
        )
        task_text = (
            f"Open {search_url}. Note the starting cart count (#nav-cart-count) once first. "
            f"Collect non-sponsored '{product}' results using the JS snippet in your rules.{count_note} "
            f"Match '{variant or 'no extra filter'}' and verify any requested variant/size/color is in stock. "
            f"Verify each add once without double-clicking, STOP as soon as the target count is reached, "
            f"and report the product title(s), selected variant/size (if any), price(s), and final cart count. "
            f"Do NOT proceed to checkout."
        )
        max_steps = 14 if extra.strip() else 12
    else:
        task_text = (
            f"Open {search_url}. Collect non-sponsored '{product}' results using the JS snippet in your rules "
            f"and open the best {variant_note}match with goto_url. "
            f"Verify any requested variant/size/filter ({variant or 'none'}) is in stock, click 'Add to Cart', "
            f"open the Cart, and click 'Proceed to Buy' (or 'Proceed to checkout'). "
            f"STOP on the checkout screen before placing the order. "
            f"Report the product title, selected variant/size (if any), and price shown. Do NOT click 'Place Your Order'."
        )
        max_steps = 12

    if extra.strip():
        task_text += f" Extra instructions: {extra.strip()}"

    return {
        "task": task_text,
        "rules": AMAZON_RULES,
        "workspace": None,
        "allowed_domains": [domain],
        "max_steps": max_steps,
    }


def build_general_task(prompt, extra=""):
    prompt = prompt.strip()
    if not prompt:
        raise ValueError("Please enter a task.")
    task_text = prompt if not extra.strip() else f"{prompt} Extra instructions: {extra.strip()}"
    return {
        "task": task_text,
        "rules": GENERAL_RULES,
        "workspace": None,
        "allowed_domains": None,
        "max_steps": 14,
    }