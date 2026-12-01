"""
Learning in the background: after a conversation, the local model (Gemma, in
Ollama on this PC) reads the exchange and picks out anything lasting worth
remembering about the user ("the user's sister is called Emma", "the user is
building a robot arm"), which is then saved to long-term memory (memory.py).

The main brain still saves memories itself when it notices something; this
catches what it misses. It runs on a separate thread after JARVIS has finished
answering, so it never slows a reply, and any problem simply means nothing is
learned that time.

Off by default (setting auto_remember), because it loads the local model into
the graphics card for a few minutes after each conversation. Everything stays
on this PC.

Safety:
- Only the user's own words and JARVIS's answer are read, and only when the
  request didn't read outside content (web pages, emails, files...), so planted
  text can never turn into a "memory".
- Exchanges where the brain already saved a memory itself are skipped.
- At most MAX_FACTS facts per exchange, never at the top importance (5), and
  secrets are hidden (memory.remember does that).
"""

import json
import re
import threading

import requests

from . import gemma, memory
from .log import log

ENABLED = False          # setting auto_remember
MAX_FACTS = 3
MIN_WORDS = 4            # shorter messages ("thanks", "open Spotify") are skipped
TIMEOUT = 120            # seconds (the first use loads the model, ~15s)

PROMPT = """You pick out durable, long-term facts about the user from ONE exchange
between the user and their assistant, JARVIS.

A good fact is stable and useful in future conversations: who they are, people in
their life, their work, projects, plans with dates, likes and dislikes, and how
they want JARVIS to behave. NOT: one-off requests ("open Spotify", "what's the
time"), small talk, general knowledge, things JARVIS did, or guesses.

Most exchanges contain NO such fact. Then answer {"facts": []}.

Answer only JSON like:
{"facts": [{"fact": "The user's sister is called Emma", "category": "people",
  "importance": 3, "tags": ["sister", "emma", "family", "sibling"]}]}

category is one of: about_user, preference, people, projects, other.
importance: 4 important/ongoing, 3 useful, 2 minor.
Each fact is one standalone sentence starting "The user..." where it fits.
At most 3 facts."""

_lock = threading.Lock()           # one extraction at a time


def worth_reading(user_text):
    return ENABLED and len(re.findall(r"\w+", str(user_text))) >= MIN_WORDS


def learn_from(user_text, reply_text):
    """Start learning from one finished exchange, in the background."""
    if not worth_reading(user_text):
        return
    threading.Thread(target=_learn, args=(user_text, reply_text),
                     name="auto-remember", daemon=True).start()


def _learn(user_text, reply_text):
    if not _lock.acquire(blocking=False):
        return                       # still busy with the last one: skip this one
    try:
        for item in extract(user_text, reply_text):
            if memory.known(item["fact"]):
                continue             # something close is already remembered
            result = memory.remember(item["fact"], item["category"], item["importance"],
                                     item["tags"])
            log.info("Auto-remember: %s", result.split(":")[0])
    except Exception:
        log.exception("Auto-remember failed")
    finally:
        _lock.release()


def extract(user_text, reply_text):
    """The facts worth keeping from one exchange (asks the local model), as
    [{"fact", "category", "importance", "tags"}]. [] on any problem."""
    exchange = (f"USER: {str(user_text)[:2000]}\n\n"
                f"JARVIS: {str(reply_text)[:1500]}")
    try:
        response = requests.post(gemma.API_URL, timeout=TIMEOUT, json={
            "model": gemma.MODEL, "stream": False, "think": False, "format": "json",
            "messages": [{"role": "system", "content": PROMPT},
                         {"role": "user", "content": exchange}],
            "options": {**gemma.OPTIONS, "temperature": 0},
            "keep_alive": gemma.KEEP_ALIVE})
        response.raise_for_status()
        gemma.USED = True            # so it's unloaded at shutdown
        text = response.json().get("message", {}).get("content", "")
    except (requests.exceptions.RequestException, ValueError) as error:
        log.info("Auto-remember skipped: local model unavailable (%s)", error)
        return []
    return parse(text)


def parse(text):
    """The model's JSON answer -> a clean list of facts (bad items dropped)."""
    try:
        data = json.loads(text)
    except ValueError:
        match = re.search(r"\{.*\}", str(text), re.S)
        try:
            data = json.loads(match.group(0)) if match else {}
        except ValueError:
            return []
    items = data.get("facts") if isinstance(data, dict) else data
    facts = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        fact = " ".join(str(item.get("fact") or "").split())
        if len(fact) < 8 or len(fact) > 300:
            continue
        category = item.get("category")
        if category not in memory.CATEGORIES or category == "conversation":
            category = "other"
        try:
            importance = max(1, min(4, int(item.get("importance", 3))))
        except (TypeError, ValueError):
            importance = 3
        tags = item.get("tags") if isinstance(item.get("tags"), list) else []
        facts.append({"fact": fact, "category": category, "importance": importance,
                      "tags": [str(t) for t in tags][:15]})
        if len(facts) >= MAX_FACTS:
            break
    return facts
