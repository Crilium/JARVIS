"""Spoken progress updates for long jobs.

When a request takes a while, JARVIS should not go quiet. This module decides
WHEN to say something and WHAT to say; main.py does the actual speaking, so
nothing here talks over anything else.

  1. A short "heard you" line if nothing has been said a few seconds in
     ("On it, sir.").
  2. Then a short update every so often while the work carries on
     ("Still searching the web, sir.").

Quick requests never trigger either: JARVIS has usually answered by then.
"""

import random

ENABLED = True            # setting progress_updates
FIRST_AFTER = 4.0         # seconds of silence before "heard you"
EVERY = 25.0              # seconds between later updates

ACKNOWLEDGEMENTS = [
    "On it, sir.",
    "Right away, sir.",
    "Understood, sir. Working on it.",
    "Got it, sir. One moment.",
]

# What Claude is doing, in plain words, keyed by part of the tool's name.
# The first match wins, so more specific words come first.
ACTIVITIES = [
    ("websearch", "searching the web"),
    ("webfetch", "reading a web page"),
    ("gmail", "going through your email"),
    ("calendar", "checking your calendar"),
    ("screen", "looking at the screen"),
    ("window", "looking at the window"),
    ("bash", "running a command"),
    ("powershell", "running a command"),
    ("edit", "making the changes"),
    ("write", "writing the file"),
    ("read", "reading the files"),
    ("grep", "searching the files"),
    ("glob", "searching the files"),
    ("solidcraft", "working in SolidCraft"),
    ("remember", "saving that to memory"),
    ("recall", "checking my memory"),
    ("open_app", "opening the app"),
]

UPDATES = [
    "Still {doing}, sir.",
    "Still at it, sir. I'm {doing}.",
    "Bear with me, sir. I'm still {doing}.",
]
UPDATES_PLAIN = [
    "Still working on it, sir.",
    "Bear with me, sir, still on it.",
    "Nearly there, sir, still working.",
]


def describe(step):
    """A plain-words phrase for a tool name ("mcp__jarvis__open_app" -> "opening
    the app"), or "" if there's nothing useful to say."""
    name = (step or "").split("__")[-1].lower()
    for word, phrase in ACTIVITIES:
        if word in name:
            return phrase
    return ""


class Progress:
    """Watches one request and says when a spoken update is due.

    Create it when the request begins, call step(name) as Claude uses tools,
    spoke(now) whenever JARVIS says anything at all (the clock restarts), and
    due(now) on every heartbeat: it returns the line to say, or "".
    """

    def __init__(self, now, enabled=None):
        self.enabled = ENABLED if enabled is None else enabled
        self.last_spoke = now
        self.acknowledged = False
        self.activity = ""

    def step(self, name):
        """Claude started using a tool."""
        self.activity = describe(name) or self.activity

    def spoke(self, now):
        """Something was said aloud (or text is streaming): restart the wait."""
        self.last_spoke = now
        self.acknowledged = True     # no need for "On it" after a real reply

    def due(self, now):
        """The line to say now, or "" if it isn't time yet."""
        if not self.enabled:
            return ""
        quiet = now - self.last_spoke
        if not self.acknowledged:
            if quiet < FIRST_AFTER:
                return ""
            self.acknowledged = True
            self.last_spoke = now
            return random.choice(ACKNOWLEDGEMENTS)
        if quiet < EVERY:
            return ""
        self.last_spoke = now
        if self.activity:
            return random.choice(UPDATES).format(doing=self.activity)
        return random.choice(UPDATES_PLAIN)
