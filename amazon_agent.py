import os
from urllib.parse import urlencode,quote
from dotenv import load_dotenv
from browser_use import Browser, Agent, ChatGoogle

load_dotenv()

AMAZON_DOMAIN="amazon.in"
PRODUCT="men cotton tshirt"
SIZE="L"

search_query=urlencode({"k": f"{PRODUCT} {SIZE}".strip()}, quote_via=quote)
search_url=f"https://www.{AMAZON_DOMAIN}/s?{search_query}"

browser = Browser(
    "chromium",
    user_data_dir=r"C:\Users\Digvijay\my-browser-agent\edge-profile",  # keep signed-in path of edge profile
    allowed_domains=[AMAZON_DOMAIN],
    keep_alive=True,
)

llm = ChatGoogle(
    model="gemini-3.5-flash-lite",
    api_key=os.getenv("GOOGLE_API_KEY"),
)

RULES = """
- On the Amazon search results page, do NOT use bu.state() to hunt for sponsored badges, and do NOT look up backendNodeId or call getFullAXTree.
- Immediately after opening the search URL, run ONE js(...) call to grab the first non-sponsored product URL and call goto_url(url) right in the same step:
  url = js('''(() => {
    for (const c of document.querySelectorAll('div[data-component-type="s-search-result"]')) {
      const isAd = c.querySelector('.puis-sponsored-label-text, .s-sponsored-label-info-icon, [aria-label*="Sponsored"]') !== null || /^Sponsored/im.test(c.innerText || "");
      const a = c.querySelector('a[href*="/dp/"]');
      if (!isAd && a && a.href && !a.href.includes('/sspa/')) return a.href.split('#')[0];
    }
    return "";
  })()''')
  if isinstance(url, str) and url.startswith("http"): goto_url(url)
- Only return a plain string, number, or boolean from js(...)—never return a DOM element or NodeList (which becomes {}).
- Once on the product page, use bu.state(), bu.click(id), and bu.type(id, text) (bu.type also picks options in native dropdowns) to select the requested size, verifying it is in stock after the page updates.
- If the requested size is out of stock or missing, go back and pick another non-sponsored listing instead of continuing with the wrong size.
- Click 'Add to Cart', open the Cart, and click 'Proceed to Buy' (or 'Proceed to checkout').
- SAFETY STOP: Never click 'Place Your Order', and never enter or modify card, UPI, bank, OTP, or address details. If you hit a CAPTCHA or Sign-In page, call finish immediately and report it.
- End the task by calling the finish tool directly, NOT inside a Python code cell.
"""

task = (
    f"Open {search_url} and navigate directly with goto_url to the first non-sponsored '{PRODUCT}' result "
    f"(using the JS snippet in your rules, skipping sponsored ads). "
    f"On the product page, select size '{SIZE}' (verify it is in stock), "
    f"click 'Add to Cart', open the Cart, and click 'Proceed to Buy' (or 'Proceed to checkout'). "
    f"STOP on the checkout screen before placing the order. "
    f"Report the product title, selected size, and price shown. Do NOT click 'Place Your Order'."
)

agent = Agent(
    task=task,
    llm=llm,
    browser=browser,
    mode="ultrafast",
    judge=False,
    reasoning="low",
    extend_system_message=RULES,
)

result = agent.run_sync(max_steps=12,timeout=150)

print("\nResult:", result.final_result())
print("Steps:", result.number_of_steps(), "| Time:", round(result.total_duration_seconds(), 1), "s")
print("Usage:", result.usage)
