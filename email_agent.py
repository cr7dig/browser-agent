import os
import shutil
from pathlib import Path
from urllib.parse import quote, urlencode
from dotenv import load_dotenv
from browser_use import Agent, Browser, ChatGoogle

load_dotenv()

RECIPIENT="djrajput2004+byhw07dm4z@gmail.com"
SUBJECT="Agent attachment test 1"
BODY="Checking agent performance"
FILE_TO_ATTACH=r"C:\Users\Digvijay\my-browser-agent\test_note.txt"

# keeping the file's copy in different directory (and creating the directory if it doesnt exist)
WORKSPACE_DIR = Path(r"C:\Users\Digvijay\my-browser-agent\uploads")
WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)

source = Path(FILE_TO_ATTACH)
if not source.exists():
    raise FileNotFoundError(f"Could not find file: {source}")

dest = WORKSPACE_DIR / source.name
if source.resolve() != dest.resolve():
    shutil.copy2(source, dest)

# a pre-filled params' full screen gmail compose url
params = urlencode(
    {
        "view": "cm",
        "fs": "1",
        "to": RECIPIENT,
        "su": SUBJECT,
        "body": BODY,
    },
    quote_via=quote,
)
compose_url = f"https://mail.google.com/mail/u/0/?{params}" #change u/0 to u/1 if signed in email is not the browsers default acc

browser = Browser(
    "chromium",
    user_data_dir=r"C:\Users\Digvijay\my-browser-agent\edge-profile",  # signed-in path of edge profile
    keep_alive=True,
)

llm = ChatGoogle(
    model="gemini-3.5-flash-lite",
    api_key=os.getenv("GOOGLE_API_KEY"),
)

RULES = """
- Do NOT use raw CDP commands, take unnecessary screenshots, or guess coordinates with click_at_xy.
- Open the provided Gmail compose URL directly and wait about 3 seconds (e.g., time.sleep(3)) before inspecting the page or taking a screenshot so the Compose screen finishes loading; To, Subject, and Body should already be pre-filled.
- For the attachment, do NOT click the paperclip icon. Use upload_file("input[name='Filedata']", filename) with the file inside the workspace (if that selector isn't found, run one js("(() => Array.from(document.querySelectorAll('input[type=\"file\"]')).map(e => ({name: e.name, id: e.id})))()") check).
- Use bu.state() and bu.click(id) to verify the attachment filename is shown with no upload progress bar and click Send.
- If a required element cannot be found after 2 tries, call finish immediately and explain what failed instead of looping.
- End the task by calling the finish tool directly, NOT inside a Python code cell.
"""

task = (
    f"Open {compose_url}. "
    f"Verify that To ('{RECIPIENT}'), Subject ('{SUBJECT}'), and Body ('{BODY}') are filled in. "
    f"Attach '{dest.name}' from the workspace, wait until it finishes uploading, "
    f"and then click Send."
)

agent = Agent(
    task=task,
    llm=llm,
    browser=browser,
    mode="ultrafast",
    judge=False,
    reasoning="low",
    workspace=str(WORKSPACE_DIR),
    extend_system_message=RULES,
)

result = agent.run_sync(max_steps=12, timeout=120)

print("\nResult:", result.final_result())
print("Steps:", result.number_of_steps(), "| Time:", round(result.total_duration_seconds(), 1), "s")
print("Usage:", result.usage)