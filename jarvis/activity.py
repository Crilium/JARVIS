"""
What JARVIS is doing right now, in plain English: each step of a request and
whether it worked. The app window shows it live (through face.py), and the
terminal prints it.
"""

import ntpath
import re

from . import face, redact

LONGEST = 100                    # characters of a step shown on screen
HIDDEN = {"approve", "request_approval"}      # asking permission isn't a step

# tool -> (words, the detail to add after them)
LABELS = {
    "Read": ("Reading", "file_path"), "Write": ("Writing", "file_path"),
    "Edit": ("Editing", "file_path"), "Glob": ("Looking for files:", "pattern"),
    "Grep": ("Searching in files:", "pattern"), "WebSearch": ("Searching the web:", "query"),
    "web_search": ("Searching the web:", "query"), "WebFetch": ("Reading a web page:", "url"),
    "PowerShell": ("Running a command:", "description"),
    "Bash": ("Running a command:", "description"),
    "advisor": ("Asking Opus for advice", None),
    "open_app": ("Opening", "name"), "close_app": ("Closing", "name"),
    "open_website": ("Opening", "url"), "open_folder": ("Opening the folder", "name"),
    "spotify_search": ("Searching Spotify:", "query"), "volume": ("Changing the volume", None),
    "media": ("Controlling playback:", "action"), "set_timer": ("Setting a timer", None),
    "take_screenshot": ("Taking a screenshot", None),
    "look_at_screen": ("Looking at the screen", None),
    "look_at_window": ("Looking at a window", None),
    "system_status": ("Checking the PC", None), "get_datetime": ("Checking the time", None),
    "click_control": ("Clicking", "name"), "click_by_sight": ("Clicking", "target"),
    "set_text": ("Typing text", None), "press_keys": ("Pressing", "keys"),
    "operate_app": ("Working in an app:", "task"),
    "ask_claude_solidcraft": ("Designing in SolidCraft", None),
    "solidcraft_make": ("Building in SolidCraft", None),
    "remember": ("Saving a memory", None), "recall": ("Searching my memory", None),
    "forget": ("Forgetting a memory", None), "change_setting": ("Changing setting", "setting"),
    "gmail_search": ("Searching your email:", "query"), "gmail_read": ("Reading an email", None),
    "gmail_send": ("Sending an email to", "to"), "gmail_draft": ("Drafting an email to", "to"),
    "calendar_events": ("Checking your calendar", None),
    "calendar_add": ("Adding to your calendar:", "title"),
}

_SKIPPED = re.compile(r"^(not done|cancelled)|user said no|user interrupted", re.I)
# JARVIS's own tools report many failures as an ordinary sentence
_FAILED = re.compile(r"^(error|i couldn't|couldn't|unknown |not allowed|no control|"
                     r"the phonebox agent isn't|solidcraft (didn't|is open but))|"
                     r"doesn't appear to be running", re.I)


def _short(text):
    text = " ".join(str(redact.strip(str(text))).split())
    return text if len(text) <= LONGEST else text[:LONGEST - 3] + "..."


def label(name, args):
    """'mcp__jarvis__open_app', {'name': 'Spotify'} -> 'Opening Spotify'."""
    name = name.split("__")[-1]
    words, key = LABELS.get(name, (name.replace("_", " ").capitalize(), None))
    args = args or {}
    detail = args.get(key) if key else None
    if not detail and name in ("PowerShell", "Bash"):
        detail = args.get("command")
    if detail and key == "file_path":
        detail = ntpath.basename(str(detail))
    if not detail:
        return words.rstrip(":")
    return _short(f"{words} {detail}")


def outcome(text, is_error=False):
    """'ok', 'failed', or 'skipped' (the user said no, or cut in)."""
    text = str(text).strip()
    if _SKIPPED.search(text[:150]):
        return "skipped"
    return "failed" if is_error or _FAILED.search(text[:150]) else "ok"


class Activity:
    """The steps of one request."""

    def __init__(self):
        self.steps = {}                  # id -> [label, outcome or None while running]
        face.request("start")

    def call(self, step_id, name, args):
        if name.split("__")[-1] in HIDDEN or step_id in self.steps:
            return
        words = label(name, args)
        self.steps[step_id] = [words, None]
        print(f"\n  > {words}")
        face.step(step_id, words)

    def result(self, step_id, is_error, text):
        step = self.steps.get(step_id)
        if not step or step[1]:
            return
        step[1] = outcome(text, is_error)
        detail = "" if step[1] == "ok" else _short(text)
        if detail:
            print(f"\n  x {step[0]} - {step[1]}: {detail}")
        face.step_done(step_id, step[1], detail)

    def end(self, stopped=False, broke=False):
        """The request is over: close unfinished steps and sum up."""
        for step_id, step in list(self.steps.items()):
            if not step[1]:
                self.result(step_id, not stopped,
                            "Not done: the user interrupted." if stopped else "No result.")
        results = [step[1] for step in self.steps.values()]
        total = len(results)
        steps = "step" if total == 1 else "steps"
        if broke:
            summary = "Something went wrong"
        elif stopped:
            summary = "Stopped"
        elif not total:
            summary = ""                 # nothing was done: no box to keep
        elif "failed" in results:
            summary = f"{results.count('failed')} of {total} {steps} failed"
        elif "skipped" in results:
            summary = f"{results.count('skipped')} of {total} {steps} skipped"
        else:
            summary = f"Done - {total} {steps}"
        face.request("end", summary)
