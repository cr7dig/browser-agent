import os
from dotenv import load_dotenv
from browser_use import Agent, Browser, ChatGoogle

load_dotenv()

browser = Browser(
    "chromium",
    user_data_dir=r"C:\Users\Digvijay\my-browser-agent\edge-profile",
    keep_alive=True
)

llm = ChatGoogle(
    model = "gemini-3.5-flash-lite",
    api_key=os.getenv("GOOGLE_API_KEY")
)

RULES = """
- Prefer bu.state(), bu.click(id), and bu.type(id, text) over writing DOM-scraping JS.
- For YouTube: press_key("k") to pause first so the Settings bar stays visible (re-check bu.state() if Settings is hidden), change quality, press_key("k") to resume, then press_key("f") for fullscreen.
- If a single click fails (e.g., "Target hidden"), call bu.state() or try an alternate step before giving up, and still complete any independent parts of the task.
- If you do use js(...), wrap it in (() => { ... })() so variable names never collide.
- End the task by calling the finish tool directly, NOT inside a Python code cell.
"""

task = (
    "Open https://www.youtube.com/@Sidemen/videos, sort by Popular, play the first video,"
    "set quality to 144p if available, and press 'f' for fullscreen."
)

agent = Agent(task=task, llm=llm, browser=browser, judge=False, reasoning="low", extend_system_message=RULES, mode="ultrafast")
result = agent.run_sync(max_steps=20, timeout=120)

print("\nResult:", result.final_result())
print("Steps:", result.number_of_steps(), "| Time:", round(result.total_duration_seconds(), 1), "s")
print("Usage:", result.usage)

input("\nPress Enter to close the script once you're done with this.")