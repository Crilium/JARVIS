"""
Learns lessons from your Claude Code sessions, on this PC, with Gemma.

Claude Code saves every session in ~/.claude/projects/<project>/<session>.jsonl.
This script reads the sessions that have finished, asks the local model (Gemma
in Ollama) what Claude should do differently next time ("keep replies short",
"use the venv python"), and keeps those lessons waiting for you to review.
A lesson you approve is saved as a Claude memory in that project's memory
folder, which Claude reads at the start of every session.

    python extras/session_learner.py            -> look for new lessons now
    python extras/session_learner.py review     -> go through the waiting lessons
    python extras/session_learner.py list       -> show the waiting lessons
    python extras/session_learner.py approve 2  -> save lesson 2 as a memory
    python extras/session_learner.py reject 2   -> drop lesson 2 (never suggested again)
    python extras/session_learner.py install    -> look every 30 minutes (Windows task)
    python extras/session_learner.py uninstall  -> stop looking automatically

Safety:
- Only your own typed words and Claude's written replies are read. Tool output,
  pasted text, web pages and Claude's hidden thinking are left out, so text
  planted in a file or page can't turn into a lesson.
- Secrets are hidden (jarvis/redact.py) before anything is sent to Gemma or saved.
- Nothing reaches Claude until you approve it. Everything stays on this PC.
"""

import glob
import json
import os
import re
import subprocess
import sys
import time
from datetime import date

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from jarvis import redact  # noqa: E402
from jarvis.profile import data_file  # noqa: E402

PROJECTS_DIR = os.path.join(os.path.expanduser("~"), ".claude", "projects")
STATE_FILE = data_file("session_learner.json")
SETTINGS_FILE = data_file("settings.json")
OLLAMA_URL = "http://localhost:11434/api/chat"
TASK_NAME = "JARVIS session learner"

QUIET_MINUTES = 30      # a session counts as finished after this long unchanged
MAX_SESSIONS = 5        # sessions read per run, so a big backlog is worked off slowly
CHUNK_CHARS = 14000     # conversation text per question to Gemma (fits her 12k-token window)
MAX_CHUNKS = 6          # questions per session at most
USER_CHARS = 1500       # how much of each of your messages is kept
CLAUDE_CHARS = 500      # how much of each of Claude's replies is kept (lessons come from you)
SAME = 0.6              # word overlap at which two lessons count as the same one
TIMEOUT = 300           # seconds per Gemma answer (the first one also loads the model)

PROMPT = """You read part of a conversation between a user and Claude, an AI coding
assistant. Find lessons about HOW THE USER WANTS CLAUDE TO WORK in future sessions:
- corrections ("no, don't do X", "stop doing Y", "that's wrong, use Z")
- stated preferences ("keep replies short", "always run the tests first")
- approaches the user clearly confirmed ("yes, exactly like that, keep doing it")

NOT lessons: one-off task requests, facts about the code, things Claude did that
the user didn't react to, guesses. Most conversations contain NO lesson; then
answer {"lessons": []}.

Answer only JSON like:
{"lessons": [{"lesson": "Keep replies short and plain",
  "why": "The user asked twice for shorter answers",
  "how": "Answer in a few lines; skip summaries of what was done"}]}

Each lesson is one short instruction to Claude. At most 3 lessons."""


class GemmaOffline(Exception):
    pass


# ---- Reading sessions -------------------------------------------------------

_HIDDEN_PARTS = re.compile(
    r"<(system-reminder|pasted_content|command-[a-z-]+|local-command-[a-z-]+)\b[^>]*>.*?</\1>",
    re.S)


def _clean(text):
    text = _HIDDEN_PARTS.sub(" ", str(text))
    return redact.strip(" ".join(text.split()))


def read_turns(lines):
    """[("USER" | "CLAUDE", text)] from transcript lines: only your typed words
    and Claude's written replies."""
    turns = []
    for raw in lines:
        try:
            entry = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(entry, dict) or entry.get("isMeta") or entry.get("isSidechain"):
            continue
        kind = entry.get("type")
        if kind not in ("user", "assistant"):
            continue
        content = (entry.get("message") or {}).get("content")
        if isinstance(content, str):
            parts = [content]
        elif isinstance(content, list):     # tool results, thinking, tool calls are skipped
            parts = [b.get("text", "") for b in content
                     if isinstance(b, dict) and b.get("type") == "text"]
        else:
            continue
        text = _clean(" ".join(parts))
        if text:
            turns.append(("USER" if kind == "user" else "CLAUDE", text))
    return turns


def chunks(turns):
    """The conversation as a few text pieces small enough for Gemma."""
    pieces, current = [], ""
    for who, text in turns:
        limit = USER_CHARS if who == "USER" else CLAUDE_CHARS
        if len(text) > limit:
            text = text[:limit] + "..."
        block = f"{who}: {text}\n\n"
        if current and len(current) + len(block) > CHUNK_CHARS:
            pieces.append(current)
            current = ""
        current += block
    if current:
        pieces.append(current)
    return pieces[-MAX_CHUNKS:]              # the end of a long session matters most


# ---- Asking Gemma -----------------------------------------------------------

def _model():
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            return json.load(f).get("local_model") or "gemma4:12b"
    except (OSError, ValueError):
        return "gemma4:12b"


def ask_gemma(chunk):
    """The lessons Gemma finds in one piece of conversation."""
    try:
        response = requests.post(OLLAMA_URL, timeout=TIMEOUT, json={
            "model": _model(), "stream": False, "think": False, "format": "json",
            "messages": [{"role": "system", "content": PROMPT},
                         {"role": "user", "content": chunk}],
            "options": {"num_ctx": 12288, "temperature": 0},
            "keep_alive": "1m"})             # free the graphics card soon after
        response.raise_for_status()
        return parse(response.json().get("message", {}).get("content", ""))
    except (requests.exceptions.RequestException, ValueError) as error:
        raise GemmaOffline(str(error))


def parse(text):
    """Gemma's JSON answer -> a clean list of lessons (bad items dropped)."""
    try:
        data = json.loads(text)
    except ValueError:
        match = re.search(r"\{.*\}", str(text), re.S)
        try:
            data = json.loads(match.group(0)) if match else {}
        except ValueError:
            return []
    items = data.get("lessons") if isinstance(data, dict) else data
    lessons = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        lesson = redact.strip(" ".join(str(item.get("lesson") or "").split()))
        if not 8 <= len(lesson) <= 300:
            continue
        lessons.append({"lesson": lesson,
                        "why": redact.strip(" ".join(str(item.get("why") or "").split()))[:300],
                        "how": redact.strip(" ".join(str(item.get("how") or "").split()))[:300]})
    return lessons[:3]


# ---- Keeping track ----------------------------------------------------------

def load():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = {}
    state.setdefault("done", {})        # session file -> lines already read
    state.setdefault("pending", [])     # lessons waiting for review
    state.setdefault("rejected", [])    # lessons you turned down
    return state


def save(state):
    temp = STATE_FILE + ".tmp"
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
    os.replace(temp, STATE_FILE)


def _words(text):
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def _same(a, b):
    a, b = _words(a), _words(b)
    return bool(a and b) and len(a & b) / len(a | b) >= SAME


def _memory_dir(project):
    return os.path.join(PROJECTS_DIR, project, "memory")


def _remembered(project):
    """The descriptions of the memories that project already has."""
    found = []
    for path in glob.glob(os.path.join(_memory_dir(project), "*.md")):
        try:
            with open(path, encoding="utf-8") as f:
                for row in f:
                    if row.startswith("description:"):
                        found.append(row.split(":", 1)[1].strip())
                        break
        except OSError:
            pass
    return found


def _add(state, lesson, project, session):
    if any(_same(lesson["lesson"], r) for r in state["rejected"] + _remembered(project)):
        return
    for waiting in state["pending"]:
        if waiting["project"] == project and _same(lesson["lesson"], waiting["lesson"]):
            if session not in waiting["sessions"]:
                waiting["sessions"].append(session)   # seen again: more likely right
            return
    state["pending"].append({**lesson, "project": project, "sessions": [session]})


def run():
    """Read the finished sessions not read yet and collect their lessons."""
    state = load()
    read = 0
    for path in sorted(glob.glob(os.path.join(PROJECTS_DIR, "*", "*.jsonl")),
                       key=os.path.getmtime):
        if read >= MAX_SESSIONS:
            break
        if time.time() - os.path.getmtime(path) < QUIET_MINUTES * 60:
            continue                          # maybe still going
        key = os.path.abspath(path)
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
        start = state["done"].get(key, 0)
        if len(lines) <= start:
            continue
        project = os.path.basename(os.path.dirname(path))
        session = os.path.basename(path)[:-6]
        try:
            for chunk in chunks(read_turns(lines[start:])):
                for lesson in ask_gemma(chunk):
                    _add(state, lesson, project, session)
        except GemmaOffline as error:
            print(f"Gemma isn't available ({error}); trying again next time.")
            break
        state["done"][key] = len(lines)
        read += 1
        save(state)
    save(state)
    waiting = len(state["pending"])
    print(f"Read {read} session(s). {waiting} lesson(s) waiting for review.")


# ---- Reviewing --------------------------------------------------------------

def _show(number, item):
    seen = len(item["sessions"])
    print(f"{number}. {item['lesson']}")
    print(f"   why: {item['why'] or '-'}")
    print(f"   project: {item['project']}   seen in {seen} session{'s' * (seen != 1)}")


def show_list():
    state = load()
    if not state["pending"]:
        print("No lessons waiting.")
    for number, item in enumerate(state["pending"], 1):
        _show(number, item)


def _slug(text):
    return "-".join(re.findall(r"[a-z0-9]+", text.lower())[:8]) or "lesson"


def approve(number):
    state = load()
    item = state["pending"].pop(number - 1)
    folder = _memory_dir(item["project"])
    os.makedirs(folder, exist_ok=True)
    name = "learned-" + _slug(item["lesson"])
    path = os.path.join(folder, name + ".md")
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"---\nname: {name}\ndescription: {item['lesson']}\nmetadata:\n"
                f"  type: feedback\n---\n\n{item['lesson']}\n\n"
                f"**Why:** {item['why'] or 'Learned from past sessions.'}\n"
                f"**How to apply:** {item['how'] or item['lesson']}\n\n"
                f"(Learned from {len(item['sessions'])} session(s), approved {date.today()}.)\n")
    with open(os.path.join(folder, "MEMORY.md"), "a", encoding="utf-8") as f:
        f.write(f"- [{item['lesson'][:60]}]({name}.md) — learned from past sessions\n")
    save(state)
    print(f"Saved as a Claude memory: {path}")


def reject(number):
    state = load()
    item = state["pending"].pop(number - 1)
    state["rejected"].append(item["lesson"])
    save(state)
    print("Rejected; it won't be suggested again.")


def review():
    while load()["pending"]:
        item = load()["pending"][0]
        _show(1, item)
        answer = input("   [a]pprove, [r]eject, [s]kip for now, [q]uit? ").strip().lower()
        if answer.startswith("a"):
            approve(1)
        elif answer.startswith("r"):
            reject(1)
        elif answer.startswith("s"):
            state = load()
            state["pending"].append(state["pending"].pop(0))   # to the back
            save(state)
        else:
            return
        print()
    print("No lessons waiting.")


# ---- Running every 30 minutes -----------------------------------------------

def install():
    """A Windows scheduled task that runs this script every 30 minutes, with no
    window (pythonw)."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    pythonw = os.path.join(here, ".venv", "Scripts", "pythonw.exe")
    command = f'"{pythonw}" "{os.path.abspath(__file__)}" run'
    subprocess.run(["schtasks", "/Create", "/F", "/TN", TASK_NAME, "/SC", "MINUTE",
                    "/MO", "30", "/TR", command], check=True)
    print(f"Installed: '{TASK_NAME}' runs every 30 minutes.")


def uninstall():
    subprocess.run(["schtasks", "/Delete", "/F", "/TN", TASK_NAME], check=True)


if __name__ == "__main__":
    args = sys.argv[1:] or ["run"]
    if args[0] in ("approve", "reject") and len(args) > 1 and args[1].isdigit():
        number = int(args[1])
        if not 1 <= number <= len(load()["pending"]):
            sys.exit(f"There is no lesson {number}; see the list.")
        (approve if args[0] == "approve" else reject)(number)
    elif args[0] in ("run", "review", "list", "install", "uninstall"):
        {"run": run, "review": review, "list": show_list,
         "install": install, "uninstall": uninstall}[args[0]]()
    else:
        sys.exit(__doc__)
