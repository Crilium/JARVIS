"""
Model routing: send simple messages to a fast, cheap model (Claude Haiku) and
complex ones to the full model.

The check is a set of quick rules on this PC: instant, free and offline. (Asking
an AI to classify every message would add about a second to each one, which is
the time Haiku saves.) When the rules are unsure, short messages go to the fast
model and everything else to the full one.

  simple  -> greetings, thanks, small talk, quick facts, basic PC commands
             (open/close apps, volume, music, timers, time, screenshots, lock...)
  complex -> coding, research, writing, planning, analysis, email, files, CAD,
             multi-step requests, "explain why/how", anything long

Whichever model answers, it's the same conversation: memory, tools, personality
and history don't change (agent.py switches the model inside the same session).
"""

import re

ROUTING = True             # setting model_routing
FAST_MODEL = "haiku"       # Claude Code model alias for simple messages
FULL_MODEL = "default"     # the user's normal model (whatever their plan/key uses)
LONG_MESSAGE_WORDS = 25    # longer than this = complex

_COMPLEX = [
    # coding and technical work
    r"\b(code|coding|program|programming|script|function|class|bug|debug|error|"
    r"exception|traceback|compile|python|javascript|typescript|html|css|sql|api|"
    r"regex|algorithm|refactor|git|github|repo)\b",
    # research, analysis, reasoning
    r"\b(research|investigate|analy[sz]e|analysis|compare|comparison|evaluate|"
    r"pros and cons|trade-?offs?|recommend|recommendation|strategy|plan|planning|"
    r"design|architecture|prove|proof|derive|calculate|solve|equation|step by step|"
    r"think hard|think carefully|in detail|detailed|thorough)\b",
    r"\b(why|how) (does|do|did|is|are|would|could|should|can)\b",
    r"\bexplain\b",
    # writing
    r"\b(write|draft|compose|rewrite|edit|proofread|summari[sz]e|translate)\b",
    # things that need care: email, files, CAD, operating other apps
    r"\b(email|e-mail|gmail|inbox|reply|forward|calendar|schedule|meeting)\b",
    r"\b(file|files|folder|folders|document|spreadsheet|rename|organi[sz]e|move|"
    r"copy|delete|install|download|uninstall|powershell|command line|terminal)\b",
    r"\b(solidcraft|cad|model|part|bracket|enclosure|3d print)\b",
    # several steps in one request
    r"\b(and then|after that|then also|first .* then|followed by)\b",
]

_SIMPLE = [
    # greetings, thanks, small talk
    r"^(hi|hello|hey|good (morning|afternoon|evening|night)|morning|evening|thanks|"
    r"thank you|cheers|ok|okay|cool|great|nice|perfect|awesome|got it|never mind|"
    r"how are you|how's it going|what's up|sup|yo|bye|goodbye|see you|goodnight)\b",
    # basic PC commands
    r"\b(open|launch|start|close|quit|exit|kill)\b .{0,30}$",
    r"\b(volume|louder|quieter|mute|unmute|turn (it|the volume|the music) (up|down))\b",
    r"\b(play|pause|resume|stop|next|previous|skip|shuffle)\b.{0,25}"
    r"\b(song|track|music|spotify|video|playlist|it)\b",
    r"^(play|pause|resume|skip|next song|previous song)\b",
    r"\b(set|start) a timer\b|\btimer for\b|\bremind me in\b",
    r"\bwhat('s| is) the (time|date|day)\b|\bwhat time is it\b|\bwhat day is it\b",
    r"\b(take a )?screenshot\b|\block (the|my) (pc|computer|screen)\b",
    r"\b(system status|how('s| is) my (pc|computer) doing|battery|cpu|memory usage)\b",
    r"\bweather\b",
    # quick facts
    r"^(who|what|when|where|which) (is|was|are|were) \w+( \w+){0,5}\??$",
    r"\bhow (many|much|old|far|tall|long) is\b.{0,30}$",
    r"\bwhat('s| is) \d+ (times|plus|minus|divided by)\b",
]


def classify(message):
    """('simple' or 'complex', reason)."""
    text = " ".join(str(message).lower().split())
    words = len(text.split())
    if words > LONG_MESSAGE_WORDS:
        return "complex", f"long ({words} words)"
    from .voice import TRAILING_WORDS
    last = text.rstrip(" .,!?").split()[-1:] or [""]
    if last[0] in TRAILING_WORDS:
        # Looks cut off mid-sentence ("remind me to"): the full model is more
        # reliable at noticing and asking for the rest ([go on])
        return "complex", f"looks cut off ('{last[0]}')"
    for pattern in _COMPLEX:
        match = re.search(pattern, text)
        if match:
            return "complex", f"'{match.group(0).strip()}'"
    for pattern in _SIMPLE:
        match = re.search(pattern, text)
        if match:
            return "simple", f"'{match.group(0).strip()[:30]}'"
    if words <= 8:
        return "simple", "short and plain"
    return "complex", "not clearly simple"


def choose(message):
    """(model alias, category, reason). Any problem -> the full model."""
    if not ROUTING:
        return FULL_MODEL, "complex", "routing off"
    try:
        category, reason = classify(message)
    except Exception as error:                    # never let routing break a reply
        return FULL_MODEL, "complex", f"check failed ({error})"
    return (FAST_MODEL if category == "simple" else FULL_MODEL), category, reason
