"""
Gemma: JARVIS's offline backup brain (Gemma 4 running in Ollama on this PC).

Used when the Claude agent can't be: no internet, your Claude plan's limit is
reached, private mode is on, or you said "switch to Gemma". Gemma can still use
JARVIS's PC tools (tools.py). It only loads when first needed, so your graphics
card stays free while Claude is thinking.
"""

import json

import requests

from . import cloud, tools

MODEL = "gemma4:12b"
API_URL = "http://localhost:11434/api/chat"

# Gemma's memory window in tokens. Ollama's default (262k) halves his speed;
# 12k fits his instructions and tools (~5.5k) plus the conversation.
CONTEXT = 12288
# How long Gemma stays loaded after her last question. She takes ~6.8 GB of the
# graphics card, which leaves no room for the Fish voice or games, so she's
# freed after 5 idle minutes (reloading takes ~15s).
KEEP_ALIVE = "5m"
OPTIONS = {"num_ctx": CONTEXT}
# Gemma "thinks" before answering when True: smarter but much slower.
THINKING = False
# Her 12k-token window holds: instructions + tools (~5.5k tokens), long-term
# memories (up to MEMORY_BUDGET characters, ~1k tokens; the most important ones,
# see memory.py), and the conversation (up to CHAT_LIMIT characters, ~3k tokens).
MEMORY_BUDGET = 4000
CHAT_LIMIT = 12000

# Gemma also does local screen reading; keep that on the same settings, or
# Ollama reloads the model (~15s) every time it switches.
tools.VISION_MODEL = MODEL
tools.OLLAMA_URL = API_URL
tools.OLLAMA_OPTIONS = OPTIONS
tools.OLLAMA_KEEP_ALIVE = KEEP_ALIVE


def set_model(name):
    """Use another Ollama model (setting local_model), e.g. a bigger one for a bigger
    graphics card. It must support tools; one that sees images also reads the screen."""
    global MODEL
    name = str(name).strip()
    if not name or name == MODEL:
        return
    unload()                       # free the card from the old one
    MODEL = tools.VISION_MODEL = name


USED = False      # loaded into the graphics card this session (so unload it at the end)


class GemmaError(Exception):
    """A short, speakable error."""


def tool_list():
    """The tools Gemma is offered. SolidCraft designs go to Claude when it can be
    reached; otherwise (offline, private mode) the simple shape-maker is offered."""
    hide = {"solidcraft_make"} if cloud.available() else {"ask_claude_solidcraft"}
    return [t for t in tools.TOOLS if t["function"]["name"] not in hide]


def preload(system_prompt):
    """Load Gemma and have him read his instructions once, so Ollama caches them
    (~5s) and the first question is quick."""
    global USED
    USED = True
    try:
        requests.post(API_URL, timeout=180, json={
            "model": MODEL, "stream": False, "think": THINKING,
            "messages": [{"role": "system", "content": system_prompt},
                         {"role": "user", "content": "Ready?"}],
            "tools": tool_list(),
            "options": {**OPTIONS, "num_predict": 1}, "keep_alive": KEEP_ALIVE})
    except requests.exceptions.RequestException:
        pass   # Ollama not running: the first question will say so


def stream(messages, tool_calls):
    """Yield Gemma's reply piece by piece. PC actions he asks for are added to
    tool_calls. Raises GemmaError with a speakable message on failure."""
    global USED
    USED = True
    try:
        response = requests.post(API_URL, stream=True, timeout=120, json={
            "model": MODEL, "messages": messages, "stream": True, "think": THINKING,
            "tools": tool_list(), "options": OPTIONS, "keep_alive": KEEP_ALIVE})
        response.raise_for_status()
        for line in response.iter_lines():
            if not line:
                continue
            chunk = json.loads(line)
            if "error" in chunk:
                raise GemmaError(f"My local AI core reported a problem: {chunk['error']}")
            message = chunk.get("message", {})
            tool_calls.extend(message.get("tool_calls") or [])
            yield message.get("content", "")
            if chunk.get("done"):
                return
    except requests.exceptions.ConnectionError:
        raise GemmaError("I'm afraid I cannot reach my local AI core. "
                         "Please ensure Ollama is running.")
    except requests.exceptions.Timeout:
        raise GemmaError("My local AI core is taking too long. Please try again.")
    except requests.exceptions.RequestException as error:
        raise GemmaError(f"My local AI core had a problem: {error}")
    except ValueError:
        raise GemmaError("I received an unexpected response from my local AI core.")


def trim(conversation):
    """Drop the oldest exchanges once the conversation gets too long for Gemma.
    conversation[0] is her instructions (not counted); trimming always restarts
    at a user turn."""
    while sum(len(m["content"]) for m in conversation[1:]) > CHAT_LIMIT \
            and len(conversation) > 3:
        del conversation[1]
        while len(conversation) > 2 and conversation[1]["role"] != "user":
            del conversation[1]


def unload():
    """Free the graphics card at shutdown (Ollama would otherwise keep Gemma
    loaded for KEEP_ALIVE). Only if JARVIS loaded her this session."""
    if not USED:
        return
    try:
        requests.post(API_URL, timeout=5, json={"model": MODEL, "messages": [],
                                                "keep_alive": 0})
    except requests.exceptions.RequestException:
        pass
