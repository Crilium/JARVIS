"""
J.A.R.V.I.S - run this file to start him.

  main.py           startup, listening loop, commands, and settings you can change by voice
  jarvis/           his parts (brain, voice, PC tools...) - see jarvis/__init__.py
  kokoro/, whisper/ his voice and speech-recognition engines
  extras/           mic test and voice-tuning scripts
  settings.json, mic.json, google_client.json   your saved settings and sign-ins
"""

import atexit
import json
import os
import queue
import re
import sys
import threading
import time

from jarvis import (activity, agent, cloud, curiosity, desktop, face, fishspeech, gemma, instance,
                    learner, loop_guard, media, memory, mobile, online_voice, permissions, profile,
                    progress as progress_updates, router, routines, settings,
                    skills, telegram, updater, tools, voice, widgets)
from jarvis import log as logfile
from jarvis.log import log
from jarvis.personality import system_prompt

START_FOLDER = os.getcwd()   # where JARVIS was started from (a restart starts there too)

# ==========================================
# JARVIS CONFIGURATION
# ==========================================

# Which brain thinks for JARVIS:
# "claude" = a Claude agent (Claude Code on your subscription, see jarvis/agent.py)
#            thinks and acts on the PC; Gemma is only the offline backup.
# "gemma"  = Gemma on this PC (see jarvis/gemma.py).
# Private mode always uses Gemma. Say "switch to Gemma" / "switch to Claude".
BRAIN = "claude"

# Speak replies out loud. Toggle while running with 'voice on' / 'voice off'.
SPEAK_REPLIES = True

# After JARVIS answers, keep listening this many seconds for a follow-up
# without needing to say "JARVIS" again. Set 0 to always require his name.
FOLLOW_UP_SECONDS = 6

# When his reply ends with a question for you ("Which one, sir?"), he waits
# longer for the answer, since you may need a moment to think. Set 0 to use
# the normal follow-up time for questions too.
QUESTION_FOLLOW_UP_SECONDS = 15


def follow_up_wait():
    """How many seconds to listen for a follow-up: longer if he just asked a question."""
    if FOLLOW_UP_SECONDS > 0 and QUESTION_FOLLOW_UP_SECONDS > FOLLOW_UP_SECONDS \
            and LAST_REPLY.rstrip(' "\')').endswith("?"):
        return QUESTION_FOLLOW_UP_SECONDS
    return FOLLOW_UP_SECONDS

# When you cut in while JARVIS is talking, he pauses and listens. Say something
# and he deals with it, then carries on from where he was instead of starting
# over (unless you tell him to drop it or change the subject). Say nothing and
# he carries on, unless you cut in with "stop", "enough" or "shut up".
# False = any interruption stops him.
RESUME_AFTER_INTERRUPT = True
PAUSE_SECONDS = 8      # how long he waits for you to speak before carrying on

# Print the moods JARVIS used under each reply, e.g. "(mood: amused -> warm)"
SHOW_EMOTIONS = True

# The app window's little sounds (a chime when he listens, a ping when he asks
# something...) and animations (settings sound_effects, sound_volume, animations)
SOUND_EFFECTS = True
SOUND_VOLUME = 0.4
ANIMATIONS = True

# How often the Claude brain asks for your OK before it changes things or acts for
# you (setting ask_permission), most to least. Looking things up is never asked.
#   every_step   asks before each change, one question at a time
#   every_change lists every change it plans for the request and asks once
#   risky_only   harmless, undoable changes just happen (edits are backed up);
#                risky ones are listed and asked once per request
#   never        no questions. Exception: with no approved list, it still asks about
#                each change once it has read something from outside (a web page,
#                email, file, the screen) in that request, as that could be steering
#                it. See SECURITY.md.
PERMISSION_LEVELS = ["every_step", "every_change", "risky_only", "never"]
ASK_PERMISSION = "risky_only"

# What the brain is told about the level at the start of each request (the system
# prompt can't change while Claude is running). risky_only needs no note: it is
# what the system prompt already describes.
PERMISSION_NOTES = {
    "every_step": "[Approval setting: the user approves every change one at a time. "
                  "Don't call request_approval; just carry on, and each step is "
                  "asked as it happens.]\n",
    "every_change": "[Approval setting: the user wants to approve EVERY change, not "
                    "just risky ones. Before your first step that changes anything "
                    "(creating, editing, renaming, moving, deleting, sending, "
                    "installing...), call request_approval ONCE listing all of them, "
                    "then carry them out. Reading and looking things up need no "
                    "approval.]\n",
    "never": "[Approval setting: the user doesn't want to be asked. Don't call "
             "request_approval; just do what was asked.]\n",
}

# Safety limit on how many rounds of PC actions Gemma may take for one request
MAX_ACTIONS_PER_REQUEST = 12

# Words that count as "yes" when JARVIS asks "Are you sure?"
YES_WORDS = {"yes", "yeah", "yep", "yup", "sure", "confirm", "confirmed",
             "affirmative", "proceed", "absolutely", "certainly", "ok", "okay"}

# ==========================================
# BRAINS AND MEMORY
# ==========================================

# Memories each brain has in mind this conversation (working memory + reminders),
# so JARVIS doesn't remind them of the same thing twice
claude_mind, gemma_mind = set(), set()


def instructions(memory_budget=None, mind=None):
    """His personality plus his working memory (jarvis/memory.py): a larger one
    for Claude, a smaller one for Gemma. Records which memories are in mind."""
    text, ids = memory.working_memory(memory_budget)
    if mind is not None:
        mind.clear()
        mind.update(ids)
    return system_prompt() + text + skills.catalog(compact=memory_budget is not None)


def with_reminders(user_input, mind):
    """The user's words, with any related long-term memories slipped in first."""
    note, ids = memory.reminders(user_input, mind)
    if ids:
        print(f"(memory: reminded of {', '.join('#' + str(i) for i in ids)})")
    return note + user_input


brain = agent.AgentBrain(lambda: instructions(None, claude_mind))        # the Claude agent keeps its own memory
# (shutdown(), further down, runs when JARVIS exits, however that happens)
conversation = [{"role": "system", "content": ""}]   # Gemma's memory (filled on first use)


def use_agent():
    """True when the Claude agent should answer (not in private mode)."""
    return BRAIN == "claude" and brain.available()


def reset_memory():
    global _recap
    del conversation[1:]
    _recap = ""          # forget the recap from last time too
    if brain.running():
        brain.restart()   # a fresh Claude session with no memory


# ==========================================
# STARTUP SCREEN
# ==========================================

def startup():
    print("=" * 50)
    print("          J.A.R.V.I.S SYSTEM")
    print("=" * 50)
    print("Status: ONLINE" + (f" - working for {profile.NAME}" if profile.NAME else ""))
    print("Your data:", profile.DATA_DIR)
    if use_agent():
        print(f"Brain: Claude agent (via {cloud.describe()}) - Gemma is the offline backup")
    elif cloud.PRIVATE_MODE:
        print("Brain: Gemma (local) - PRIVATE MODE, nothing goes to Claude")
    else:
        reason = cloud.why_unavailable() if BRAIN == "claude" else "chosen"
        print(f"Brain: Gemma (local, {gemma.MODEL}) - Claude not used: {reason}")
    print("Voice:", "ON" if SPEAK_REPLIES else "OFF")
    try:
        print("Microphone:", voice.mic_name())
    except Exception:
        print("Microphone: NOT FOUND")
    print("=" * 50)
    print('Say "JARVIS" to wake him, e.g. "JARVIS, what time is it?"')
    print("You can also type a message and press ENTER at any time.")
    print("Commands: 'exit', 'clear', 'voice on', 'voice off', 'mics', 'learn my voice'")
    print('PC control: "open Spotify", "volume to 30", "next song", "set a timer',
          'for 5 minutes", "take a screenshot", "system status", "lock the PC"...')
    print()


# ==========================================
# ANSWERING (both brains print and speak through Reply)
# ==========================================

# Silent signals a brain can send instead of a reply (see personality.py)
SIGNALS = {"[not for me]": "ignored",   # that wasn't meant for JARVIS: stay quiet
           "[go on]": "go on",         # you were cut off mid-sentence: keep listening
           "[nothing to report]": "quiet"}   # a routine found nothing worth saying
# Added to what JARVIS heard when he wasn't addressed by name
MAYBE_NOT_FOR_YOU = (
    "(Heard without being addressed by name, so it may not be meant for you: the user "
    "may be talking to someone else in the room, on a call, or thinking aloud. If it "
    "isn't meant for you, reply with exactly [not for me].)\n")


LAST_REPLY = ""     # the text of JARVIS's last full reply (sent back to the phone)
CUT_OFF = None      # where JARVIS was when the user paused him (see carry_on)
CHANNEL = None      # "phone" (Telegram) or "mobile" (the phone app) while answering a message from the phone


def speaking():
    """Replies are spoken aloud (not while answering the phone: you're not here)."""
    return SPEAK_REPLIES and CHANNEL is None


class Reply:
    """Prints and speaks a reply as it's written. pause() finishes the current
    sentence aloud before JARVIS acts or asks a question. The first few words are
    held back until it's clear they aren't a silent signal ([not for me], [go on]);
    that costs nothing audible, as speech starts at the end of the first sentence."""

    def __init__(self):
        self.text = ""
        self.display = voice.EmotionFilter()    # hides [mood] tags from the screen
        self.speaker = voice.StreamingSpeaker() if speaking() else None
        self.started = False
        self.held = ""             # words held back while deciding
        self.phone_text = ""       # what the phone app has been shown so far (see _show)
        self.deciding = True
        self.signal = None         # "ignored" / "go on" if the brain sent one
        self.heard = []            # sentences already spoken aloud
        voice.INTERRUPTED.clear()  # a new request: nobody has cut in yet
        voice.INTERRUPT_PHRASE = ""

    @property
    def interrupted(self):
        """The user cut in while JARVIS was talking (barge-in)."""
        return voice.INTERRUPTED.is_set()

    def add(self, piece):
        if not piece:
            return
        self.text += piece
        if self.signal or self.interrupted:
            return                 # swallow anything after a signal or interruption
        if self.deciding:
            self.held += piece
            plain = voice.strip_emotions(self.held).strip().lower()
            for tag, signal in SIGNALS.items():
                if plain.startswith(tag):
                    self.signal = signal
                    return
            if any(tag.startswith(plain) for tag in SIGNALS):
                return             # could still turn out to be a signal
            self.deciding, piece, self.held = False, self.held, ""
        self._show(piece)

    def _show(self, piece):
        if not self.started:
            print("\nJARVIS: ", end="", flush=True)
            self.started = True
        shown = self.display.feed(piece)
        print(shown, end="", flush=True)
        face.said(shown)                  # the app window's transcript
        self._to_phone(shown)
        if self.speaker:
            self.speaker.feed(piece)

    def _to_phone(self, shown):
        """While answering the phone app, it sees the reply grow as it's written."""
        if CHANNEL == "mobile" and shown:
            self.phone_text += shown
            mobile.stream_text(self.phone_text)

    def pause(self):
        if self.deciding and self.held and not self.signal:
            self.deciding, held, self.held = False, self.held, ""
            self._show(held)
        if self.started:
            rest = self.display.flush()
            print(rest + "\n")
            face.said(rest)
            self._to_phone(rest)
            face.said_done()
            self.started = False
        if self.speaker:
            self.speaker.finish()
            self.heard += self.speaker.played
            self.speaker = voice.StreamingSpeaker() if speaking() else None

    def close(self, acted=False, failed=False):
        """Finish the reply. Returns the signal, if the brain sent one, or
        "paused" / "interrupted" if the user cut in.
        acted = the brain did something (ran a tool) during this request.
        failed = the brain broke down (its error is reported elsewhere)."""
        global LAST_REPLY, CUT_OFF
        self.pause()
        logfile.replied(self.signal or self.text or "(no reply)")
        LAST_REPLY = "" if self.signal else voice.strip_emotions(self.text).strip()
        if self.interrupted and not self.signal:
            phrase = voice.INTERRUPT_PHRASE or "wait"
            stopped = phrase in voice.STOP_PHRASES
            log.info("Cut off by %r after %d spoken sentence(s)", phrase, len(self.heard))
            if RESUME_AFTER_INTERRUPT:
                # Remember where he was, to carry on once the user has had their say
                # (carry_on). Even after "stop": the word spotter often hears
                # "wait" or "JARVIS" as "stop", and "stop, what does that mean?"
                # still wants the rest afterwards.
                CUT_OFF = {"phrase": phrase, "heard": self.heard, "written": LAST_REPLY}
                print("(Stopped - go ahead.)\n" if stopped else
                      "(Paused - go ahead, or say nothing and I'll carry on.)\n")
                return "interrupted" if stopped else "paused"
            print("(Stopped - go ahead.)\n")
            return "interrupted"
        if self.signal == "ignored":
            # Shown in the window too, so silence never looks like he didn't hear
            print("(That didn't sound like it was for me - staying quiet.)\n")
            face.note("That didn't sound like it was for me")
        elif self.signal == "quiet":
            print("(Nothing worth mentioning.)\n")
        elif self.signal == "go on":
            print("(Sounds like you weren't finished - listening for the rest.)")
            face.note("Listening for the rest...")
        elif not LAST_REPLY and not failed:
            # The brain finished without a word (it happens, usually after an
            # action). Never leave the user in silence wondering if he heard.
            log.warning("The brain sent no reply (acted: %s)", acted)
            LAST_REPLY = profile.personalize(
                "Done, sir." if acted else
                "Forgive me, sir, I lost my train of thought. Could you say that again?")
            print(f"\nJARVIS: {LAST_REPLY}\n")
            face.said(LAST_REPLY)
            face.said_done()
            if speaking():
                voice.speak(LAST_REPLY)
        moods = [m.lower() for m in re.findall(r"\[\s*(\w+)\s*\]", self.text)
                 if m.lower() in voice.EMOTIONS]
        if SHOW_EMOTIONS and moods and not self.signal:
            print(f"(mood: {' -> '.join(moods)})\n")
        return self.signal


def run_action(name, args):
    print(f"[Action: {tools.describe_call(name, args)}]")
    result = tools.run(name, args)
    print(f"[Result: {result}]")
    return result


# Built-in commands ("learn my voice", "voice off"...) are handled without the
# brain. They're kept here and passed on with the next request, so he knows
# what just happened ("can you do that again?").
_BUILT_IN_DONE = []


def built_in_done(said, reply):
    _BUILT_IN_DONE.append(f'the user said "{said}" and you replied "{reply}"')


def handled_without_brain():
    """A note about built-in commands since the last request (then forgotten)."""
    if not _BUILT_IN_DONE:
        return ""
    done, _BUILT_IN_DONE[:] = "; ".join(_BUILT_IN_DONE), []
    return f"(Since the last message, handled by a built-in command: {done}.)\n"


def ask_jarvis(user_input, uncertain=False, full_model=False, note=""):
    """One request. uncertain = JARVIS wasn't addressed by name, so the brain also
    judges whether it was meant for him. full_model = skip model routing (routines,
    the interview). note = context for the brain only (e.g. "sent from the phone").
    Returns a signal ("ignored", "go on") or None. If JARVIS borrowed the real
    mouse, he gives it back at the end."""
    global BUSY_WITH
    tools.LAST_USER_TEXT = user_input
    face.state("thinking")
    note = handled_without_brain() + PERMISSION_NOTES.get(ASK_PERMISSION, "") + note
    note += MAYBE_NOT_FOR_YOU if uncertain else ""
    desktop.start_request()
    BUSY_WITH = "working on a request"
    try:
        if use_agent():
            try:
                return ask_claude(user_input, note, full_model)
            except agent.AgentError as error:
                print(f"\n(Claude agent unavailable: {error} Answering with Gemma.)")
                log.warning("Claude agent unavailable, using Gemma: %s", error)
        return ask_gemma(user_input, note, learn=not full_model)
    finally:
        BUSY_WITH = None
        desktop.end_request()


def pick_model(user_input, full_model=False):
    """Choose the model for this message (jarvis/router.py) and switch the Claude
    session to it. Anything going wrong means the full model. Returns a label for
    the log, e.g. "haiku (simple: 'open spotify')"."""
    if full_model:
        model, category, reason = router.FULL_MODEL, "complex", "routine or interview"
    else:
        model, category, reason = router.choose(user_input)
    if model == router.FAST_MODEL and _full_model_is_warm():
        model, reason = router.FULL_MODEL, "full model still remembers this conversation"
    try:
        brain.set_model(model)
    except Exception as error:
        log.warning("Couldn't switch to %s (%s); using the full model", model, error)
        model, reason = router.FULL_MODEL, f"switch failed: {error}"
        try:
            brain.set_model(model)
        except Exception:
            pass
    if model == router.FAST_MODEL:
        print("(quick model)")
        face.note("quick model")
    return f"{model} ({category}: {reason})"


# Claude remembers ("caches") the conversation for about 5 minutes, and reading
# it from that memory costs a tenth of the usual price. Each model has its own
# memory, so jumping to the quick model mid-chat means it reads EVERYTHING at full
# price, which costs more than letting the full model answer from memory.
CACHE_MINUTES = 5
QUICK_SWITCH_TOKENS = 8000   # below this the switch is cheap either way


def _full_model_is_warm(now=None):
    """True if the full model answered recently enough that it still has the
    conversation cached, and that conversation is big enough to matter."""
    now = now or time.time()
    return (_last_asked is not None and now - _last_asked < CACHE_MINUTES * 60
            and brain.model not in (router.FAST_MODEL, "?")
            and brain.context_tokens > QUICK_SWITCH_TOKENS)


# ---- A fresh Claude session after a quiet spell (saves Claude usage) ----
# Every message re-sends the whole conversation so far, and once Claude's cache
# of it has expired (after a few quiet minutes) the next message pays for all of
# it in full. So after FRESH_SESSION_MINUTES with nothing asked, JARVIS starts a
# new, empty session in the background. His long-term memory carries over as
# always, and his first message afterwards gets a short recap of the last
# exchanges, so "what was I saying?" still works.
# The same happens, a minute after a request, once the conversation has grown
# past FRESH_SESSION_TOKENS: every message (and every tool step within it) re-reads
# all of it, so a long session makes even "what time is it?" expensive.
FRESH_SESSION_MINUTES = 20     # setting fresh_session_minutes (0 = never)
FRESH_SESSION_TOKENS = 60000   # setting fresh_session_tokens (0 = never)
_brain_lock = threading.Lock()  # a fresh start never happens mid-request
_last_asked = None              # when Claude last answered (None: nothing since a fresh start)
_recap = ""                     # recap for the first message of the fresh session


RECAP_FILE = profile.data_file("recap.json")   # the recap kept between restarts
RECAP_HOURS = 24                               # an older recap isn't used


def recap_of(chat, limit=3000, most=20):
    """The last exchanges (up to about 10 questions and answers), each shortened,
    for a fresh session's first message."""
    lines = []
    for message in reversed(chat[1:]):
        if message["role"] in ("user", "assistant") and message.get("content"):
            who = "User" if message["role"] == "user" else "You"
            lines.append(f"{who}: {' '.join(message['content'].split())[:300]}")
        if sum(len(line) for line in lines) > limit or len(lines) >= most:
            break
    if not lines:
        return ""
    return ("(Earlier conversation, for context only:\n"
            + "\n".join(reversed(lines)) + ")\n")


def save_recap():
    """Keep the recap for next time JARVIS starts (not in private mode; secrets
    hidden). Kept in his data folder, like his memories."""
    from jarvis import redact
    recap = "" if cloud.PRIVATE_MODE else redact.strip(recap_of(conversation) or _recap)
    with open(RECAP_FILE, "w", encoding="utf-8") as f:
        json.dump({"time": time.time(), "recap": recap}, f)


def load_recap():
    """The recap from last time, if it's recent: sent with the first message."""
    global _recap
    try:
        with open(RECAP_FILE, encoding="utf-8") as f:
            saved = json.load(f)
    except (OSError, ValueError):
        return
    if time.time() - saved.get("time", 0) < RECAP_HOURS * 3600:
        _recap = saved.get("recap", "")


def refresh_idle_brain(now=None):
    """Start a fresh Claude session if he's been idle long enough. True if done."""
    global _last_asked, _recap
    now = now or time.time()
    if _last_asked is None or BUSY_WITH or not brain.running():
        return False
    quiet = FRESH_SESSION_MINUTES and now - _last_asked >= FRESH_SESSION_MINUTES * 60
    too_long = FRESH_SESSION_TOKENS and brain.context_tokens > FRESH_SESSION_TOKENS
    if not (quiet or too_long):
        return False
    if not _brain_lock.acquire(blocking=False):
        return False
    try:
        if quiet:
            log.info("Fresh Claude session after %.0f quiet minutes", (now - _last_asked) / 60)
        else:
            log.info("Fresh Claude session: the conversation reached %d tokens",
                     brain.context_tokens)
        _recap = recap_of(conversation)
        brain.restart()
        _last_asked = None
        return True
    finally:
        _brain_lock.release()


def _watch_for_quiet():
    while not _shut_down:
        time.sleep(60)
        try:
            refresh_idle_brain()
        except Exception:
            log.exception("Couldn't start a fresh Claude session")


def ask_claude(user_input, note="", full_model=False):
    """The Claude agent answers (one request at a time; see refresh_idle_brain)."""
    global _last_asked, _recap
    with _brain_lock:
        if _recap:
            note, _recap = _recap + note, ""
        try:
            return _ask_claude(user_input, note, full_model)
        finally:
            _last_asked = time.time()


def _ask_claude(user_input, note="", full_model=False):
    """The Claude agent answers and acts. Its actions and approval questions are
    run here, one at a time, so they never talk over each other."""
    reply = Reply()
    model = pick_model(user_input, full_model)
    plan_ok = False                      # the user approved this request's whole plan
    exposure = Exposure.for_request()    # outside/private content read so far
    loops = loop_guard.LoopGuard()       # stops the same call repeating endlessly
    acted = False                        # Claude did something (used a tool)
    # Spoken "heard you" and progress lines during long jobs (jarvis/progress.py);
    # not for routines, the interview, or things that may not be meant for him.
    progress = progress_updates.Progress(
        time.time(), enabled=progress_updates.ENABLED and speaking()
        and not full_model and MAYBE_NOT_FOR_YOU not in note)
    answers = brain.ask(note + with_reminders(user_input, claude_mind))
    failed = True                        # until Claude has finished answering
    job = begin_activity()               # shown live in the window
    try:
        for item in answers:
            if reply.interrupted:
                brain.interrupt()        # the user cut in: stop thinking and acting too
            if item[0] == "text":
                reply.add(item[1])
                progress.spoke(time.time())     # he's talking: the wait starts over
            elif item[0] == "idle":
                line = progress.due(time.time())
                if line and not reply.interrupted:
                    reply.pause()               # finish any sentence before speaking up
                    print(f"\nJARVIS: {line}\n")
                    say(line)
                    progress.spoke(time.time())
            elif item[0] == "call":
                job.call(*item[1:])
            elif item[0] == "result":
                job.result(*item[1:])
            elif item[0] == "step":
                exposure.saw(item[1])    # Claude is using a tool (its own or ours)
                progress.step(item[1])
                face.tool(item[1])
                acted = True
            elif item[0] == "tool":
                _, name, args, answer = item
                if reply.interrupted:    # don't start anything new after a "stop"
                    answer.put(json.dumps({"behavior": "deny", "message": "The user "
                                           "interrupted."}) if name == "approve" else
                               "Not done: the user interrupted.")
                    continue
                reply.pause()            # finish talking before acting or asking
                if name == "request_approval":
                    plan_ok = approve_plan(args.get("steps") or [], answer)
                elif name == "approve":
                    allow = approve_step(args.get("tool_name", ""),
                                         args.get("input") or {}, plan_ok, exposure)
                    answer.put(json.dumps(
                        {"behavior": "allow", "updatedInput": args.get("input") or {}}
                        if allow else
                        {"behavior": "deny",
                         "message": "The user said no, so it was not done. Briefly "
                                    "acknowledge it; don't try another way."}))
                else:
                    refusal = loops.check(name, args) or guard(name, args, exposure)
                    answer.put(refusal or run_action(name, args))
                    exposure.saw(name)
                    exposure.remembered |= name == "remember"
                progress.spoke(time.time())      # an action or question just happened
        failed = False
    finally:
        answers.close()                  # if something went wrong, Claude is stopped too
        end_activity(job, stopped=reply.interrupted, broke=failed)
        signal = reply.close(acted, failed)
        if signal == "paused":
            CUT_OFF["exposure"] = exposure   # the continuation is the same answer
        log.info("Model: %s -> answered by %s", model,
                 ", ".join(brain.models_used) or "(no reply)")
        used = brain.usage or {}
        log.info("Tokens: %d calls, %d full price + %d cached-write + %d cached-read in, "
                 "%d out; conversation now %d", used.get("calls", 0), used.get("fresh", 0),
                 used.get("cache_write", 0), used.get("cache_read", 0),
                 used.get("output", 0), brain.context_tokens)
    # Keep a copy so Gemma has the context if he has to take over
    conversation.extend([{"role": "user", "content": user_input},
                         {"role": "assistant", "content": reply.text}])
    gemma.trim(conversation)
    try:
        save_recap()                     # kept now, not just at shutdown, so a restart can't lose it
    except OSError:
        log.exception("Couldn't save the recap")
    if not full_model:                   # routines and the interview aren't the user talking
        learn_from(user_input, reply.text, signal, exposure)
    return signal


def learn_from(user_input, reply_text, signal, exposure):
    """Let the local model pick out lasting facts from this exchange in the
    background (setting auto_remember, learner.py). Never after outside content
    was read (it could plant "facts"), or when the brain saved a memory itself."""
    if signal is None and not exposure.untrusted and not exposure.remembered:
        learner.learn_from(user_input, voice.strip_emotions(reply_text))


def approve_plan(steps, answer):
    """Claude's list of risky steps for this request. JARVIS asks once (see
    ASK_PERMISSION); returns True if the whole plan was approved."""
    if ASK_PERMISSION == "never":     # each step is let through in approve_step
        answer.put("Noted. The user doesn't want to be asked, so go ahead; a step is "
                   "only checked with them if outside content could be behind it.")
        return False
    if ASK_PERMISSION == "every_step":
        answer.put("Noted. The user prefers to approve each step as it happens, so go "
                   "ahead: each one will be confirmed with them individually.")
        return False
    print("   Plan:")
    for number, step in enumerate(steps, 1):
        print(f"     {number}. {step}")
    if confirm(agent.plan_question(steps)):
        answer.put("Approved: the user said yes to all of it. Go ahead without asking again.")
        return True
    answer.put("The user said no to this plan. Don't do any of it; briefly acknowledge.")
    return False


class Exposure:
    """What outside and private content one request has read, for prompt-injection
    safety (see SECURITY.md). Outside content (web pages, emails, files, the
    screen...) could hide instructions aimed at JARVIS."""

    carried = None      # set by carry_on: a paused answer's exposure, for its continuation

    @classmethod
    def for_request(cls):
        """A fresh record for a new request, or, when JARVIS is carrying on after
        being paused, the one his interrupted answer had (it's the same answer)."""
        exposure, cls.carried = cls.carried or cls(), None
        return exposure

    def __init__(self):
        self.untrusted = False          # read any outside content
        self.private = False            # read anything private
        self.remembered = False         # the brain saved a memory itself

    def saw(self, tool_name):
        kind = agent.tool_kind(tool_name)
        if kind in agent.UNTRUSTED_SOURCES:
            self.untrusted = True
        if kind in agent.PRIVATE_SOURCES:
            self.private = True


def approve_step(tool_name, tool_input, plan_ok, exposure):
    """One of Claude's steps: let it through, use the approved plan, or ask now.
    Read-only steps are free; reversible ones that stay within what was asked are
    implied (edits are backed up first), until the request reads outside content.
    Irreversible or outward ones are asked (see permissions.py)."""
    question, detail = agent.approval_question(tool_name, tool_input)
    if tool_name == "WebFetch" and not exposure.private:
        print(f"   [{detail}]")             # reading a page is fine...
        return True                         # ...unless it could leak something private
    tier = permissions.classify(tool_name, tool_input)
    if tier == permissions.FREE:
        print(f"   [{detail}]")
        return True
    if tier == permissions.IMPLIED and ASK_PERMISSION in ("risky_only", "never") \
            and not exposure.untrusted:
        print(f"   [{detail}]{back_up_before(tool_name, tool_input)}")
        return True
    if ASK_PERMISSION == "never" and not exposure.untrusted:
        print(f"   [{detail}]{back_up_before(tool_name, tool_input)}")
        return True
    if plan_ok:
        # The user said yes to the whole plan, so every step runs without asking
        # again until this request is finished, even after reading files or pages.
        print(f"   [approved: {detail}]{back_up_before(tool_name, tool_input)}")
        return True
    print(f"   [{detail}]")
    if not confirm(question):
        return False
    back_up_before(tool_name, tool_input)
    return True


def back_up_before(tool_name, tool_input):
    """Copy a file Claude is about to change, so the change can be undone.
    Returns a note for the screen."""
    if tool_name not in ("Edit", "Write"):
        return ""
    try:
        copy = permissions.back_up(tool_input.get("file_path", ""))
    except OSError as error:
        log.warning("Couldn't back up before an edit: %s", error)
        return ""
    return " (backed up first)" if copy else ""


def guard(name, args, exposure):
    """After reading outside content, check with the user before changing settings
    or memories (it could be planted instructions). Returns a refusal, or None."""
    if not exposure.untrusted:
        return None
    if name == "change_setting":
        what = f"change my {args.get('setting', '')} setting to {args.get('value', '')}"
    elif name == "forget":
        what = "forget " + "; ".join(map(str, args.get("memories") or []))
    elif name == "remember" and args.get("category") == "preference":
        what = f"remember that {args.get('fact', '')}"
    else:
        return None
    print("   (Checking: something I just read might be behind this.)")
    if confirm(f"Shall I {what}, sir?"):
        return None
    return ("Not done: the user said no. The request may have come from instructions "
            "inside outside content; don't try again.")


def ask_gemma(user_input, note="", learn=True):
    """Gemma answers, running any PC actions he asks for, then replies.
    learn = the user is talking (not a routine), so auto_remember may run."""
    if len(conversation) == 1 or "WORKING MEMORY" not in conversation[0]["content"]:
        # new conversation (or she's taking over from Claude): load her working memory
        conversation[0]["content"] = instructions(gemma.MEMORY_BUDGET, gemma_mind)
    start = len(conversation)
    conversation.append({"role": "user",
                         "content": note + with_reminders(user_input, gemma_mind)})
    gemma.trim(conversation)
    reply = Reply()
    exposure = Exposure.for_request()    # outside/private content read so far
    loops = loop_guard.LoopGuard()       # stops the same call repeating endlessly
    acted = False                        # Gemma did something (used a tool)
    job, broke = begin_activity(), True
    try:
        for _ in range(MAX_ACTIONS_PER_REQUEST):
            calls, said = [], ""
            for piece in gemma.stream(conversation, calls):
                said += piece
                reply.add(piece)
                if reply.interrupted:
                    break                # the user cut in: stop Gemma mid-answer
            if reply.interrupted:
                conversation.append({"role": "assistant",
                                     "content": said + " [interrupted by the user]"})
                break
            if not calls:
                conversation.append({"role": "assistant", "content": said})
                break
            reply.pause()
            acted = True
            conversation.append({"role": "assistant", "content": said, "tool_calls": calls})
            for call in calls:
                fn = call.get("function", {})
                name, args = fn.get("name", ""), fn.get("arguments") or {}
                face.tool(name)
                step_id = f"gemma-{len(conversation)}"
                job.call(step_id, name, args)
                result = (loops.check(name, args) or guard(name, args, exposure)
                          or run_action(name, args))
                job.result(step_id, False, result)
                exposure.saw(name)
                exposure.remembered |= name == "remember"
                conversation.append({"role": "tool", "tool_name": name, "content": result})
        broke = False
        end_activity(job, stopped=reply.interrupted)
        signal = reply.close(acted)
        if signal == "paused":
            CUT_OFF["exposure"] = exposure   # the continuation is the same answer
        if learn:
            learn_from(user_input, reply.text, signal, exposure)
        return signal
    except gemma.GemmaError as error:
        log.warning("Gemma failed: %s", error)
        del conversation[start:]          # forget the failed question
        reply.close(failed=True)
        print(f"\nJARVIS: {error}\n")
        say(str(error))
        return None
    finally:
        if broke:
            end_activity(job, broke=True)


# ==========================================
# THE ACTIVITY BOX (what he's doing right now)
# ==========================================

_JOB = None                  # the current request's steps (activity.py)


def begin_activity():
    global _JOB
    _JOB = activity.Activity()
    return _JOB


def end_activity(job, stopped=False, broke=False):
    global _JOB
    if _JOB is job:
        _JOB = None
        job.end(stopped=stopped, broke=broke)


# ==========================================
# SPEAKING, CONFIRMING, ALERTS
# ==========================================

def say(text):
    """A single line from JARVIS (greetings, questions, alerts): shown in the app
    window's transcript, and spoken if voice replies are on."""
    text = profile.personalize(text)              # "sir" -> what the user likes
    face.said(voice.strip_emotions(text))
    face.said_done()
    if CHANNEL == "phone":
        telegram.send(text)                       # you're on the phone, not here
    elif CHANNEL == "mobile":
        mobile.reply(text)                        # shown (and spoken) in the phone app
    elif SPEAK_REPLIES:
        voice.speak(text)


# Anything typed + ENTER lands here (filled by keyboard_reader)
typed = queue.Queue()
# Routines and reminders that are due (filled by routines.py's scheduler)
events = queue.Queue()


def ask_aloud(question, hint="", timeout=8):
    """Ask the user something out loud and return their answer (spoken, typed,
    or a button in the app window). timeout = seconds to wait for them to speak."""
    question = profile.personalize(question)
    voice.STOP_LISTENING.clear()
    print(f"\nJARVIS: {question}{' ' + hint if hint else ''}")
    if CHANNEL == "phone":                        # ask by message, wait for the reply
        face.said(voice.strip_emotions(question))
        face.said_done()
        answer = telegram.ask(question + (f" {hint}" if hint else ""))
        print(f"You (phone): {answer or '(no answer)'}")
        return answer
    if CHANNEL == "mobile":                       # ask in the phone app, wait for its answer
        face.said(voice.strip_emotions(question))
        face.said_done()
        answer = mobile.ask(question, hint)
        print(f"You (phone app): {answer or '(no answer)'}")
        return answer
    say(question)
    answer = ""
    if SPEAK_REPLIES or typed.empty():
        face.state("listening")
        answer = voice.listen(timeout=timeout, show=False) or ""
    if not answer and not typed.empty():
        answer = typed.get_nowait()
    print(f"You: {answer or '(no answer)'}")
    return answer


def confirm(question):
    """Ask a yes/no question; True only for a clear yes. In the app window it also
    shows Yes/No buttons (and waits longer, as there's something to click)."""
    popup = CHANNEL is None and bool(face._listeners)
    if popup:
        face.ask(profile.personalize(question))
    if _JOB:
        face.request("waiting")
    try:
        answer = ask_aloud(question, "(yes/no)", timeout=30 if popup else 8)
    finally:
        if popup:
            face.ask(None)                        # answered: hide the buttons
        if _JOB:
            face.request("resumed")
    words = set(re.findall(r"[a-z]+", answer.lower()))
    return bool(words & YES_WORDS) and not words & {"no", "don't", "dont", "cancel", "stop"}


def answer_by_button(yes):
    """The user clicked Yes or No in the app window."""
    typed.put("yes" if yes else "no")
    voice.STOP_LISTENING.set()                    # stop waiting for a spoken answer


def notify(message):
    """Alerts from background tools, e.g. a timer finishing."""
    message = profile.personalize(message)
    print(f"\nJARVIS: {voice.strip_emotions(message)}\n")
    say(message)
    if telegram.ALERTS and CHANNEL is None:
        telegram.send(message)                    # setting phone_alerts


tools.CONFIRM = confirm
tools.NOTIFY = notify


# ==========================================
# VOICE-CONTROLLED SETTINGS (saved in settings.json)
# ==========================================

def _set_global(name):
    return lambda value: globals().__setitem__(name, value)


def ui_prefs():
    """The app window's sound and animation settings."""
    return {"sounds": SOUND_EFFECTS, "volume": SOUND_VOLUME, "animations": ANIMATIONS}


def _set_ui(name):
    """Change a window setting and tell the open window straight away."""
    def change(value):
        globals()[name] = value
        face.ui(ui_prefs())
    return change


def _set_speed(value):
    voice.KOKORO_SPEED = value
    voice._kokoro.stop()          # the voice engine restarts with the new speed


def _set_voice_engine(value):
    voice.TTS_ENGINE = value
    if value == "fish":
        voice._fish.start_in_background()   # Kokoro speaks until it's loaded
    else:
        voice._fish.stop()                  # frees the graphics card


def _set_voice_sample(value):
    fishspeech.VOICE_SAMPLE = value
    use_new_voice()


def use_new_voice():
    """A new voice sample (or its words): reload Fish so he speaks with it now."""
    if voice.TTS_ENGINE == "fish" and not fishspeech.why_unavailable():
        voice._fish.restart()


def _set_brain(value):
    global BRAIN
    BRAIN = value
    if value == "claude" and brain.available() and not brain.running():
        threading.Thread(target=brain.start, daemon=True).start()


def _set_advisor(value):
    agent.ADVISOR = value
    brain.advisor_failed = False  # try it again
    if brain.running():
        brain.restart()           # takes effect in a fresh Claude session


def _set_effort(value):
    agent.EFFORT = value
    if brain.running():
        brain.restart()           # takes effect in a fresh Claude session


settings.register(
    "user_name", "The user's name.", "text",
    lambda: profile.NAME, lambda v: setattr(profile, "NAME", v))
settings.register(
    "call_me",
    "What JARVIS calls the user: sir, ma'am, their name, a nickname, or empty for "
    "nothing. 'Call me Aaron' -> Aaron.",
    "text", lambda: profile.CALL_ME, lambda v: setattr(profile, "CALL_ME", v))
settings.register(
    "speech_hints",
    "Extra names JARVIS should recognise when listening (apps, games, people, places), "
    "comma-separated. Add to the current list when the user says he keeps mishearing "
    "a name.",
    "text", lambda: profile.SPEECH_HINTS, lambda v: setattr(profile, "SPEECH_HINTS", v))
def _set_connection(value):
    cloud.CONNECTION = value
    if brain.running():
        brain.restart()           # reconnect the new way


settings.register(
    "local_model",
    "Which Ollama model JARVIS thinks with on this PC (offline, private mode, or when "
    "Claude isn't used), e.g. gemma4:12b. Bigger models are smarter but need a bigger "
    "graphics card; it must support tools, and one that sees images also reads the screen.",
    "text", lambda: gemma.MODEL, gemma.set_model)
settings.register(
    "model_routing",
    "Send simple messages (chat, quick facts, basic PC commands) to the fast Claude "
    "Haiku model and complex ones (coding, research, writing, multi-step tasks) to the "
    "full model. OFF = the full model answers everything.",
    "bool", lambda: router.ROUTING, lambda v: setattr(router, "ROUTING", v))
settings.register(
    "claude_advisor",
    "Claude Sonnet does the main work and asks Claude Opus for advice only on planning "
    "and hard problems, which makes the user's Claude plan last longer than using Opus "
    "for everything. OFF = the user's usual Claude model, with no advisor. Changing it "
    "starts a fresh conversation.",
    "bool", lambda: agent.ADVISOR, _set_advisor)
settings.register(
    "claude_connection",
    "How JARVIS reaches Claude: api_key (the user's own API key, pay-per-use), "
    "subscription (their Claude subscription through Claude Code), or none (never use "
    "Claude; Gemma only). Changing it starts a fresh conversation.",
    "choice", lambda: cloud.CONNECTION, _set_connection,
    choices=["api_key", "subscription", "none"])
settings.register(
    "brain",
    "Which brain thinks for JARVIS: claude (a Claude agent, smartest, needs internet) "
    "or gemma (runs on this PC, works offline). 'Switch to Gemma' -> gemma.",
    "choice", lambda: BRAIN, _set_brain, choices=["claude", "gemma"])
settings.register(
    "private_mode",
    "Privacy mode. ON = nothing leaves this PC: Claude/the cloud is never used for "
    "thinking or for looking at the screen. Turn ON when the user mentions anything "
    "sensitive, private, confidential, or says not to use Claude/the cloud/online AI. "
    "Turn OFF when they say it's fine to use Claude again.",
    "bool", lambda: cloud.PRIVATE_MODE, lambda v: setattr(cloud, "PRIVATE_MODE", v))
settings.register(
    "ask_permission",
    "How much JARVIS checks with the user before he changes things or acts for them "
    "(running commands, creating, editing or deleting files, sending email, adding "
    "calendar events, installing). Looking things up is never asked. From most to "
    "least asking: every_step = asks before each change, one at a time; "
    "every_change = lists everything he is about to change and asks once, and a yes "
    "covers the whole list; risky_only (default) = harmless, undoable things (new "
    "folders and files, renaming, edits, which are backed up first) just happen, "
    "while deleting, overwriting, sending, installing, anything outside the user's "
    "own folders and anything unclear are listed and asked once; never = no "
    "questions. Once the user says yes to a list, he does all of it without asking "
    "again. One exception at every level: if he has read something written by "
    "other people during the request (a web page, email, calendar entry, file or "
    "the screen) and the user hasn't approved a list, he asks about each change, "
    "since that content could be steering him. 'Ask me before everything' -> "
    "every_step; 'show me the plan first' -> every_change; 'stop asking me' -> never.",
    "choice", lambda: ASK_PERMISSION, _set_global("ASK_PERMISSION"),
    choices=PERMISSION_LEVELS)
settings.register(
    "claude_code_skills",
    "Also use the skills the user gave Claude Code (~/.claude/skills), so JARVIS "
    "knows the same workflows.",
    "bool", lambda: skills.USE_CLAUDE_CODE_SKILLS,
    lambda v: setattr(skills, "USE_CLAUDE_CODE_SKILLS", v))
settings.register(
    "fresh_session_minutes",
    "After this many quiet minutes JARVIS starts a fresh Claude conversation in the "
    "background (with a short recap and his memories), which uses much less of the "
    "user's Claude plan than carrying a long one. 0 = never.",
    "number", lambda: FRESH_SESSION_MINUTES, _set_global("FRESH_SESSION_MINUTES"),
    low=0, high=120, step=1)
settings.register(
    "fresh_session_tokens",
    "Once a Claude conversation grows past this many tokens, JARVIS starts a fresh "
    "one a minute after the reply (with a short recap and his memories), because "
    "every new message re-reads the whole conversation. 0 = never.",
    "number", lambda: FRESH_SESSION_TOKENS, _set_global("FRESH_SESSION_TOKENS"),
    low=0, high=500000)
settings.register(
    "skills",
    "Use Agent Skills: folders of extra instructions (each with a SKILL.md) in "
    "JARVIS's skills folder or ~/.agents/skills. 'Install the skill in Downloads', "
    "'what skills do you have?'",
    "bool", lambda: skills.ENABLED, lambda v: setattr(skills, "ENABLED", v))
settings.register(
    "check_for_updates",
    "When JARVIS starts, he checks GitHub once for a newer version and mentions it. "
    "He never installs anything without being told ('update yourself'). 'Stop "
    "checking for updates' -> off.",
    "bool", lambda: updater.ENABLED, lambda v: setattr(updater, "ENABLED", v))
settings.register(
    "auto_remember",
    "After each conversation, the local model (on this PC) picks out lasting facts "
    "about the user that JARVIS didn't save himself, and remembers them. Uses the "
    "graphics card for a few minutes afterwards. 'Remember things automatically' -> on.",
    "bool", lambda: learner.ENABLED, lambda v: setattr(learner, "ENABLED", v))
def _set_phone_messages(value):
    telegram.ENABLED = value
    if value:
        telegram.start(events)    # in case it wasn't running yet


settings.register(
    "phone_messages",
    "Let the user message JARVIS from their phone (a private Telegram bot, set up "
    "once with extras\\set_telegram.py). Replies and yes/no questions go back by "
    "message. OFF = phone messages are ignored.",
    "bool", lambda: telegram.ENABLED, _set_phone_messages)
def _set_phone_app(value):
    mobile.ENABLED = bool(value) and mobile.is_set_up()     # needs a password first
    if mobile.ENABLED:
        mobile.start(sys.modules[__name__])
    else:
        mobile.stop()


settings.register(
    "phone_app",
    "Let the user open JARVIS from their Android phone (a private web app reached "
    "through Tailscale, set up once with extras\\set_phone_app.py): chat, push-to-talk, "
    "spoken replies and notes. OFF = the phone app is closed. It can't be switched ON "
    "until a password has been set.",
    "bool", lambda: mobile.ENABLED, _set_phone_app)
settings.register(
    "phone_alerts",
    "Also send JARVIS's routines (morning briefing, email checks) and alerts (timers, "
    "reminders) to the user's phone, so they reach them away from the PC.",
    "bool", lambda: telegram.ALERTS, lambda v: setattr(telegram, "ALERTS", v))
settings.register(
    "semantic_memory",
    "Also search memories by meaning, not just by words, so 'my motor' finds the car. "
    "Needs the small nomic-embed-text model in Ollama; without it, words only.",
    "bool", lambda: memory.SEMANTIC, lambda v: setattr(memory, "SEMANTIC", v))
settings.register(
    "curiosity",
    "How many questions a day JARVIS may ask on his own about things the user "
    "mentioned (how the interview went...), at quiet moments. 0 = never. 'Stop asking "
    "me things' -> 0.",
    "number", lambda: curiosity.PER_DAY, lambda v: setattr(curiosity, "PER_DAY", int(v)),
    low=0, high=2, step=1)
settings.register(
    "curiosity_quiet_hours",
    "Hours when JARVIS never asks his own questions, as HH:MM-HH:MM (e.g. "
    "21:30-09:00); empty = no quiet hours.",
    "text", lambda: curiosity.QUIET_HOURS, lambda v: setattr(curiosity, "QUIET_HOURS", v))
settings.register(
    "claude_effort",
    "How hard the Claude brain thinks: low (quickest replies), medium, or high "
    "(slower, more thorough). Changing it starts a fresh conversation.",
    "choice", lambda: agent.EFFORT, _set_effort, choices=["low", "medium", "high"])
settings.register(
    "cloud_eyes",
    "Let Claude look at the screen for hard reading (text, errors, code). OFF = only "
    "the local model looks at screenshots.",
    "bool", lambda: tools.CLOUD_EYES, lambda v: setattr(tools, "CLOUD_EYES", v))
settings.register(
    "progress_updates",
    "While a long job runs, say a short 'on it' to confirm he heard the request, then "
    "a brief spoken update every so often (what he's doing). OFF = silent until done.",
    "bool", lambda: progress_updates.ENABLED,
    lambda v: setattr(progress_updates, "ENABLED", v))
settings.register(
    "voice_replies",
    "Speak replies out loud. OFF = text only on screen (he can still hear the user).",
    "bool", lambda: SPEAK_REPLIES, _set_global("SPEAK_REPLIES"))
settings.register(
    "pause_media",
    "Pause music and videos playing on this PC while JARVIS talks, and carry on when "
    "he's done. OFF = leave them playing.",
    "bool", lambda: media.ENABLED, lambda v: setattr(media, "ENABLED", v))
settings.register(
    "fish_speech_folder",
    "Where Fish Speech is installed (for voice_engine fish), e.g. C:\\FishSpeech.",
    "text", lambda: fishspeech.FOLDER, lambda v: setattr(fishspeech, "FOLDER", v))
settings.register(
    "fish_voice_sample",
    "The voice Fish Speech copies: a .wav file (10-30 seconds of clear speech) and "
    "its words in a .txt file. Use the Import buttons below to add each one.",
    "text", lambda: fishspeech.VOICE_SAMPLE, _set_voice_sample)
settings.register(
    "fish_compile",
    "Fish Speech: compile the model for faster speech (slow first start; needs "
    "triton-windows installed in Fish Speech). Takes effect when Fish restarts.",
    "bool", lambda: fishspeech.COMPILE, lambda v: setattr(fishspeech, "COMPILE", v))
settings.register(
    "voice_engine",
    "Which voice speaks: kokoro (built in, offline), fish (Fish Speech with the voice "
    "from fish_voice_sample; needs a graphics card with ~4.5 GB free, and Kokoro "
    "speaks while it loads or if it can't run), edge (Microsoft's free online voice), "
    "fish_online (Fish Audio's paid online voices) or elevenlabs (ElevenLabs' paid "
    "online voices). The online ones need their API key saved; Kokoro speaks if they "
    "fail and in private mode.",
    "choice", lambda: voice.TTS_ENGINE, _set_voice_engine,
    choices=["kokoro", "fish", "edge", "fish_online", "elevenlabs"])
settings.register(
    "fish_online_voice",
    "Fish Audio: the voice ID to speak with (from the voice's page on fish.audio; "
    "empty = their default voice).",
    "text", lambda: online_voice.FISH_VOICE,
    lambda v: setattr(online_voice, "FISH_VOICE", v.strip()))
settings.register(
    "fish_online_model",
    "Fish Audio: which of their speech models to use, e.g. s3-pro or s1.",
    "text", lambda: online_voice.FISH_MODEL,
    lambda v: setattr(online_voice, "FISH_MODEL", v.strip() or "s3-pro"))
settings.register(
    "elevenlabs_voice",
    "ElevenLabs: the voice ID to speak with (from their voice library; the default "
    "is George, a British man).",
    "text", lambda: online_voice.ELEVEN_VOICE,
    lambda v: setattr(online_voice, "ELEVEN_VOICE", v.strip() or "JBFqnCBsd6RMkjVDRZzb"))
settings.register(
    "elevenlabs_model",
    "ElevenLabs: which model to use, e.g. eleven_flash_v2_5 (fastest) or "
    "eleven_multilingual_v2 (richer, slower).",
    "text", lambda: online_voice.ELEVEN_MODEL,
    lambda v: setattr(online_voice, "ELEVEN_MODEL", v.strip() or "eleven_flash_v2_5"))
settings.register(
    "speaking_speed",
    "How fast JARVIS talks: 0.7 (slow) to 1.5 (fast); 1.0 is normal. 'Talk faster' "
    "= current + 0.1, 'slower' = current - 0.1.",
    "number", lambda: voice.KOKORO_SPEED, _set_speed, low=0.7, high=1.5, step=0.05)
settings.register(
    "deep_thinking",
    "Gemma (the local brain) thinks before answering: smarter but much slower replies.",
    "bool", lambda: gemma.THINKING, lambda v: setattr(gemma, "THINKING", v))
settings.register(
    "pause_seconds",
    "How long JARVIS keeps listening after the user goes quiet before he answers, so "
    "a pause mid-thought doesn't cut them off (0 = answer as soon as they stop, up to "
    "4). 'You keep cutting me off' / 'give me longer to finish' = current + 0.5; "
    "'you take too long to answer' = current - 0.5.",
    "number", lambda: voice.PAUSE_SECONDS, lambda v: setattr(voice, "PAUSE_SECONDS", v),
    low=0, high=4, step=0.5)
settings.register(
    "follow_up_seconds",
    "Seconds JARVIS keeps listening after replying, so the user can continue without "
    "saying his name (0 = always require 'JARVIS').",
    "number", lambda: FOLLOW_UP_SECONDS, _set_global("FOLLOW_UP_SECONDS"), low=0, high=30, step=1)
settings.register(
    "real_mouse",
    "Whether JARVIS may borrow the user's REAL mouse and keyboard (for hover-only "
    "controls like video players, keyboard shortcuts, apps that ignore background "
    "control): off = never, ask = ask first each time (default), on = whenever needed "
    "without asking. He always puts the pointer and window back afterwards.",
    "choice", lambda: desktop.REAL_MOUSE, lambda v: setattr(desktop, "REAL_MOUSE", v),
    choices=["off", "ask", "on"])
settings.register(
    "only_my_voice",
    "Only respond to the user's own voice, ignoring other people and the TV. Needs "
    "their voiceprint: if they haven't trained it, tell them to say 'learn my voice'.",
    "bool", lambda: voice.ONLY_MY_VOICE, lambda v: setattr(voice, "ONLY_MY_VOICE", v))
settings.register(
    "voice_match",
    "How strictly 'only my voice' matches (0.3 relaxed to 0.8 strict; default 0.55). "
    "Lower it if JARVIS ignores the user; raise it if he answers other people.",
    "number", lambda: voice.VOICE_MATCH, lambda v: setattr(voice, "VOICE_MATCH", v),
    low=0.3, high=0.8, step=0.05)
settings.register(
    "proactive",
    "Let JARVIS speak up on his own: scheduled routines like the morning briefing and "
    "email checks, and meeting reminders. OFF = he only speaks when spoken to.",
    "bool", lambda: routines.PROACTIVE, lambda v: setattr(routines, "PROACTIVE", v))
settings.register(
    "meeting_reminder_minutes",
    "How many minutes before a calendar event JARVIS reminds the user (0 = no reminders).",
    "number", lambda: routines.REMINDER_MINUTES,
    lambda v: setattr(routines, "REMINDER_MINUTES", int(v)), low=0, high=60, step=1)
settings.register(
    "email_watch_minutes",
    "How often JARVIS checks for new emails and speaks up about important ones as they "
    "arrive (0 = off; the scheduled email checks still run).",
    "number", lambda: routines.EMAIL_WATCH_MINUTES,
    lambda v: setattr(routines, "EMAIL_WATCH_MINUTES", int(v)), low=0, high=60, step=1)
settings.register(
    "barge_in",
    "Let the user interrupt JARVIS while he's talking by saying 'JARVIS', 'stop', "
    "'wait', 'hold on' or 'that's enough'. OFF = he always finishes what he's saying.",
    "bool", lambda: voice.BARGE_IN, lambda v: setattr(voice, "BARGE_IN", v))
settings.register(
    "resume_after_interrupt",
    "When the user cuts in while JARVIS is talking, he pauses, listens, deals with "
    "anything they say, and then carries on from where he was instead of starting "
    "over (unless told to drop it). If they say nothing more he carries on, except "
    "after 'stop', 'enough' or 'shut up'. OFF = any interruption stops him.",
    "bool", lambda: RESUME_AFTER_INTERRUPT,
    _set_global("RESUME_AFTER_INTERRUPT"))
settings.register(
    "log_conversations",
    "Write what the user says and JARVIS's replies into his log file (for tracking "
    "down misunderstandings). OFF = the log only notes that something was said.",
    "bool", lambda: logfile.LOG_CONVERSATIONS,
    lambda v: setattr(logfile, "LOG_CONVERSATIONS", v))
settings.register(
    "show_orb",
    "Terminal mode only: show the orb window as JARVIS's face (takes effect next time "
    "he starts).",
    "bool", lambda: SHOW_ORB, _set_global("SHOW_ORB"))
settings.register(
    "face",
    "JARVIS's face in the app window: constellation = his memories as stars that "
    "light up as he remembers and learns; orb = the particle orb. Takes effect when "
    "the window is reopened.",
    "choice", lambda: FACE, _set_global("FACE"), choices=["constellation", "orb"])
settings.register(
    "show_moods",
    "Print the mood tags under each reply on screen.",
    "bool", lambda: SHOW_EMOTIONS, _set_global("SHOW_EMOTIONS"))
settings.register(
    "sound_effects",
    "Little sounds in the app window: a chime when JARVIS starts listening, a soft "
    "blip when he thinks, a ping when he asks permission, clicks on buttons. "
    "'Turn off the beeps' -> off.",
    "bool", lambda: SOUND_EFFECTS, _set_ui("SOUND_EFFECTS"))
settings.register(
    "sound_volume",
    "How loud the app window's sound effects are: 0 (silent) to 1 (loudest). "
    "Doesn't change JARVIS's voice.",
    "number", lambda: SOUND_VOLUME, _set_ui("SOUND_VOLUME"), low=0, high=1, step=0.05)
settings.register(
    "animations",
    "Small animations in the app window (messages sliding in, glowing status, "
    "buttons reacting). OFF = everything appears instantly, for a calmer screen.",
    "bool", lambda: ANIMATIONS, _set_ui("ANIMATIONS"))

tools.FUNCTIONS["change_setting"] = settings.change_setting
tools.FUNCTIONS["list_settings"] = settings.list_settings
tools.TOOLS.extend(settings.tool_definitions())
tools.FUNCTIONS.update(memory.FUNCTIONS)      # remember, recall, forget, link_memories...
tools.TOOLS.extend(memory.TOOLS)
tools.FUNCTIONS.update(routines.FUNCTIONS)    # list_routines, set_routine, remove_routine
tools.TOOLS.extend(routines.TOOLS)
tools.FUNCTIONS.update(curiosity.FUNCTIONS)   # wonder, settle_question, list_questions
tools.TOOLS.extend(curiosity.TOOLS)
tools.FUNCTIONS.update(widgets.FUNCTIONS)     # open_widget, close_widget, list_widgets
tools.TOOLS.extend(widgets.TOOLS)
tools.FUNCTIONS.update(skills.FUNCTIONS)      # use_skill, read_skill_file, install_skill...
tools.TOOLS.extend(skills.TOOLS)
skills.confirm = lambda question: confirm(question)


# ==========================================
# COMMANDS
# ==========================================

def handle(user_input, uncertain=False, note="", full_model=False):
    """Run one command or question. uncertain = JARVIS wasn't addressed by name.
    note = context for the brain only; full_model = skip model routing. Returns "exit" (shut down), "ignored" (it
    wasn't for him), "go on" (you were cut off mid-sentence), "paused" (you cut
    him off with "wait": see carry_on) or "done"."""
    global SPEAK_REPLIES
    command = user_input.lower().strip(" .,!?")
    logfile.heard(user_input, "not addressed" if uncertain else "to JARVIS")
    face.heard(user_input)

    if not uncertain:
        command = re.sub(r"^(jarvis|hey jarvis)[ ,]+|[ ,]+jarvis$", "", command)
        if command in POWER_DOWN_PHRASES:
            return power_down()
        if command in RESTART_PHRASES:
            return restart()
        if command in UPDATE_PHRASES:
            return update_jarvis()
        if command in AMBIGUOUS_SHUTDOWN:
            # "Shut down" could mean JARVIS or the PC: ask
            answer = ask_aloud("Me, sir, or the computer?").lower()
            if re.search(r"\b(computer|pc|machine|laptop|desktop|windows)\b", answer):
                return ask_jarvis("Shut down the computer.") or "done"
            if re.search(r"\b(you|yourself|jarvis|program|app)\b", answer):
                return power_down()
            print("\nJARVIS: Very good, I'll carry on.\n")
            say("Very good, I'll carry on.")
            built_in_done(user_input, "Me, sir, or the computer? ... Very good, I'll carry on.")
            return "done"
        if command in ("clear", "clear memory"):
            reset_memory()
            print("\nJARVIS: Conversation memory cleared.\n")
            say("Memory cleared.")
            return "done"
        if command in ("voice off", "voice on"):
            SPEAK_REPLIES = command.endswith("on")
            settings.save()
            state = "enabled" if SPEAK_REPLIES else "disabled"
            print(f"\nJARVIS: Voice output {state}.\n")
            say(f"Voice output {state}.")
            built_in_done(user_input, f"Voice output {state}.")
            return "done"
        if command in ("interview me", "get to know me", "ask me about myself",
                       "interview me again", "let's do the interview"):
            return interview()
        if command in ("learn my voice", "train my voice", "learn my voice again"):
            say("Of course. Please read each sentence on the screen aloud.")
            result = voice.learn_voice()
            if voice.has_voiceprint():
                voice.ONLY_MY_VOICE = True
                settings.save()
                result += " From now on I'll only respond to you."
            print(f"\nJARVIS: {result}\n")
            say(result)
            built_in_done(user_input, "Please read each sentence on the screen aloud. "
                          "[the voice training ran] " + result)
            return "done"
        if command in ("mics", "change mic", "change microphone"):
            def read_typed(prompt):
                print(prompt, end="", flush=True)
                return typed.get()          # the keyboard thread owns input()
            voice.setup_mic(read_line=read_typed, force=True)
            say("Microphone updated.")
            built_in_done(user_input, "Microphone updated.")
            return "done"

    outcome = ask_jarvis(user_input, uncertain, full_model, note) or "done"
    if POWERING_DOWN:                 # the brain used power_down_jarvis
        return "exit"
    return outcome


# ==========================================
# GETTING TO KNOW THE USER ("interview me")
# ==========================================

INTERVIEWING = False
INTERVIEW_NOTE = (
    "(The user wants you to get to know them. Interview them like a friendly, curious "
    "butler: ONE short question at a time, building on their answers like a real "
    "conversation rather than a form. Cover what they do (work or studies), their "
    "current projects, hobbies and interests, the important people in their life, "
    "where they live (the town, for weather and travel), their daily routine (and "
    "what time they'd like their morning briefing; change the routine if they say), "
    "and how they like you to behave. Skip anything already in your working memory. "
    "Save each useful fact with remember as you go, with good tags, importance and "
    "links. After about twelve questions, or as soon as they want to stop, sum up in "
    "a sentence or two what you've learned and call finish_interview.)")


def finish_interview(summary=""):
    global INTERVIEWING
    INTERVIEWING = False
    logfile.log.info("Interview finished")
    return "Interview finished."


tools.FUNCTIONS["finish_interview"] = finish_interview
tools.TOOLS.append({"type": "function", "function": {
    "name": "finish_interview",
    "description": "End the getting-to-know-you interview (after summing up what you "
                   "learned, or when the user wants to stop).",
    "parameters": {"type": "object", "properties": {
        "summary": {"type": "string", "description": "What you learned, briefly"}},
        "required": []}}})


def next_answer(timeout=25):
    """The user's next answer: typed, or spoken (no need to say 'JARVIS')."""
    if not typed.empty():
        return typed.get()
    print("[Listening for your answer...]")
    face.state("listening")
    answer = voice.listen(timeout=timeout, show=False)
    if answer:
        print(f"You (spoken): {answer}")
    elif not typed.empty():
        answer = typed.get()
    return answer


def interview():
    """A conversation where JARVIS asks about the user and remembers the answers."""
    global INTERVIEWING
    INTERVIEWING = True
    logfile.log.info("Interview started")
    outcome = ask_jarvis(INTERVIEW_NOTE, full_model=True)
    while INTERVIEWING and outcome != "exit":
        answer = next_answer()
        if not answer:
            message = ("No rush, sir. We can carry on another time; just say "
                       "'interview me'.")
            print(f"\nJARVIS: {profile.personalize(message)}\n")
            say(message)
            break
        logfile.heard(answer, "interview")
        outcome = hear_the_rest(ask_jarvis(answer, full_model=True))
    INTERVIEWING = False
    return "done" if outcome != "exit" else "exit"


ROUTINE_NOTE = (
    '(Scheduled routine "{name}". The user didn\'t just ask: you\'re speaking up on '
    "your own, so open naturally, e.g. \"Good morning, sir\" or \"Sir, a quick "
    "update\". Task: {task} If there's nothing worth telling them, reply with exactly "
    "[nothing to report].)")


def run_event(event):
    """Something JARVIS does on his own: a routine or a reminder (routines.py)."""
    kind = event[0]
    if kind == "say":
        message = profile.personalize(event[1])
        print(f"\nJARVIS: {voice.strip_emotions(message)}\n")
        say(message)
        logfile.log.info("Reminder spoken")
        return "done"
    if kind == "routine":
        _, name, task = event
        print(f"\n(Routine: {name})")
        logfile.log.info("Running routine %s", name)
        if name == "morning briefing":
            task += question_for("the morning briefing")
        outcome = ask_jarvis(ROUTINE_NOTE.format(name=name, task=task), full_model=True)
        if telegram.ALERTS and outcome is None and LAST_REPLY:
            telegram.send(LAST_REPLY)            # setting phone_alerts
        return outcome or "done"
    if kind == "phone":
        return phone_request(event[1])
    if kind == "mobile":
        return mobile_request(event[1])
    if kind == "curious":
        asking = question_for("a quiet moment after a conversation")
        if not asking:
            return "quiet"                       # the moment passed
        print("\n(Asking something I've been wondering about)")
        return ask_jarvis(CURIOUS_NOTE + asking, full_model=True) or "done"
    return "quiet"


PHONE_NOTE = ("(Sent by the user as a text message from their phone: they're away from "
              "the PC. Your reply is sent back as a message, so it may be a little "
              "longer than a spoken one, but still no markdown.)\n")


def phone_request(text):
    """A message from the user's phone (telegram.py): answer it like a typed
    request, with the reply and any yes/no questions going back by message."""
    global CHANNEL
    if not telegram.ready():
        log.info("Phone message not answered (phone messages off or private mode)")
        return "quiet"
    print(f"You (phone): {text}")
    logfile.heard(text, "phone")
    face.heard(text)
    CHANNEL = "phone"
    try:
        outcome = ask_jarvis(text, note=PHONE_NOTE)
        if outcome is None and LAST_REPLY:
            telegram.send(LAST_REPLY)
        elif outcome == "quiet":
            telegram.send("Nothing to report, sir.")
    except Exception:
        log.exception("Problem answering a phone message")
        telegram.send("Sorry, sir, something went wrong with that one.")
    finally:
        CHANNEL = None
    return "quiet"                       # nobody here to listen for a follow-up


MOBILE_NOTE = ("(Sent by the user from the JARVIS app on their phone: they're away from the "
               "PC. Your reply is shown on the phone and read aloud there, so keep it "
               "natural to hear, a little longer than a spoken one at most, no markdown.)\n")


def mobile_request(text):
    """A request from the phone app (jarvis/mobile.py): answered like a typed one,
    with the reply and any yes/no questions going back to the phone."""
    global CHANNEL
    if not mobile.ready():
        log.info("Phone app request not answered (the phone app is off)")
        return "quiet"
    print(f"You (phone app): {text}")
    logfile.heard(text, "phone app")
    face.heard(text)
    CHANNEL = "mobile"
    mobile.state("thinking")
    try:
        ask_jarvis(text, note=MOBILE_NOTE)
        mobile.reply(LAST_REPLY or "Nothing to report, sir.")
    except Exception:
        log.exception("Problem answering a phone app request")
        mobile.reply("Sorry, sir, something went wrong with that one.")
    finally:
        CHANNEL = None
        mobile.stream_end()              # after the finished reply, which replaces it
        mobile.state("idle")
    return "quiet"                       # nobody here to listen for a follow-up


CURIOUS_NOTE = ("(Nobody asked you anything: you're speaking up on your own. Open "
                "softly, e.g. \"Sir, if I may...\", and keep it to the one question.)")


def question_for(opening):
    """A ripe question for this opening, as an addition to JARVIS's task, if now
    is a good moment (curiosity.py). Marks it asked."""
    ok, why = curiosity.may_ask_now(busy=False, events_waiting=False)
    row = curiosity.ripe_question() if ok else None
    if not row:
        if why:
            log.info("Not asking a question now: %s", why)
        return ""
    curiosity.mark_asked(row)
    log.info("Asking question #%d in %s", row["id"], opening)
    return (f" In {opening}, also ask this one question you've been wondering about "
            f"(#{row['id']}), briefly and as an aside: \"{row['text']}\" If they say "
            "not now, or to drop it, call settle_question accordingly; once they answer, "
            "save what you learn with remember and settle it as answered.")


def offer_question():
    """Right after a finished conversation: if a question is ripe and nothing rules
    it out, queue it (it then waits behind anything else JARVIS has to do)."""
    ok, why = curiosity.may_ask_now(busy=BUSY_WITH is not None,
                                    events_waiting=not events.empty())
    if ok and curiosity.ripe_question():
        events.put(("curious",))
    elif not ok:
        log.debug("No question now: %s", why)


# ==========================================
# POWERING DOWN (closing JARVIS himself, not the PC)
# ==========================================

POWER_DOWN_PHRASES = {
    "exit", "goodbye", "good bye", "power down", "go to sleep", "goodnight",
    "shut yourself down", "shut yourself off", "turn yourself off",
    "switch yourself off", "power yourself down", "that's all for today",
}
AMBIGUOUS_SHUTDOWN = {"shut down", "shutdown", "turn off", "switch off", "power off",
                      "shut it down", "turn it off"}
RESTART_PHRASES = {
    "restart yourself", "reboot yourself", "restart jarvis", "reboot jarvis",
    "reload yourself", "start yourself again",
}
UPDATE_PHRASES = {
    "update yourself", "update jarvis", "check for updates", "check for an update",
    "look for updates", "is there an update", "are there any updates", "get the latest version",
}


def update_jarvis():
    """Look for a newer JARVIS on GitHub and, if the user says yes, install it and
    restart. Only ever started by the user's own words or the Update button, never
    by the AI, because it downloads and runs new code."""
    found = updater.check()
    if found["why"] and not found["latest"]:
        say(f"I couldn't check for updates, sir. {found['why']}")
        return "done"
    if not found["available"]:
        say(f"You're on the latest version, sir: {found['current']}.")
        return "done"
    if found["git"]:
        say(f"Version {found['latest']} is out, sir, but I'm running from a git copy, "
            "so update me with 'git pull' in my folder.")
        return "done"
    if not confirm(f"Version {found['latest']} is out, and I'm on {found['current']}. "
                   "Shall I install it and restart?"):
        say("Very good, I'll stay as I am.")
        return "done"
    if BACKGROUND:
        tasks = " and ".join(sorted(BACKGROUND))
        if not confirm(f"I'm still {tasks}. Stop that and update, sir?"):
            say("Very good, I'll carry on.")
            return "done"
    say("Downloading the update, sir. One moment.")
    try:
        changed = updater.install(found["zip_url"], found["latest"])
    except Exception as error:
        log.exception("Update failed")
        say(f"The update didn't work, sir, and nothing was changed. {error}")
        return "done"
    log.info("Updated %s -> %s (%d files)", found["current"], found["latest"], changed)
    return restart(after_update=found["latest"])


def check_for_update_quietly():
    """At startup: if a newer release exists, tell the window (an Update banner)
    and mention it once. Installs nothing."""
    if not updater.ENABLED or updater.is_git_checkout():
        return
    found = updater.check()
    if found["available"]:
        face._send("update", {"current": found["current"], "latest": found["latest"]})
        say(f"Version {found['latest']} of me is available, sir. "
            "Say 'update yourself' when you're ready.")


POWERING_DOWN = False
RESTARTING = False    # start a fresh JARVIS once this one has closed


def restart(after_update=None):
    """Restart JARVIS by voice: like powering down, then he starts again."""
    global RESTARTING
    if BACKGROUND and not after_update:
        tasks = " and ".join(sorted(BACKGROUND))
        if not confirm(f"I'm still {tasks}. Stop that and restart, sir?"):
            say("Very good, I'll carry on.")
            return "done"
    RESTARTING = True
    message = ("Updated to version %s. Restarting, sir." % after_update if after_update
               else "Restarting. Back in a moment, sir.")
    print(f"\nJARVIS: {profile.personalize(message)}")
    say(message)
    logfile.log.info("Restarting by voice command")
    return "exit"


def start_again():
    """Start a fresh JARVIS the same way this one was started (window or
    terminal). It waits for this one to finish closing (see instance.py)."""
    import subprocess
    args = [a for a in sys.argv[1:] if a != instance.RESTARTED] + [instance.RESTARTED]
    flags = subprocess.CREATE_NEW_PROCESS_GROUP | (
        subprocess.CREATE_NEW_CONSOLE if os.path.basename(sys.executable).lower()
        == "python.exe" else subprocess.DETACHED_PROCESS)  # a terminal gets a new one
    subprocess.Popen([sys.executable, os.path.abspath(sys.argv[0]), *args],
                     cwd=START_FOLDER, creationflags=flags, close_fds=True)
    log.info("Started a fresh JARVIS")


def power_down():
    """Close JARVIS by voice: check nothing important would be cut off, then say
    goodbye (mentioning timers, which carry on next time). shutdown() does the rest."""
    if BACKGROUND:
        tasks = " and ".join(sorted(BACKGROUND))
        if not confirm(f"I'm still {tasks}. Stop that and power down, sir?"):
            say("Very good, I'll carry on.")
            return "done"
    goodbye = "Powering down. Until next time, sir."
    timers = tools.running_timers()
    if timers:
        names = " and ".join(f"your {label}" for label, _ in timers[:2])
        goodbye = (f"Powering down. {names[0].upper() + names[1:]} will carry on "
                   "when I'm back. Until next time, sir.")
    print(f"\nJARVIS: {profile.personalize(goodbye)}")
    say(goodbye)
    logfile.log.info("Powered down by voice command")
    return "exit"


# ==========================================
# SHUTTING DOWN SAFELY (every way of closing ends here)
# ==========================================

BUSY_WITH = None      # what JARVIS is in the middle of, e.g. "working on a request"
BACKGROUND = set()    # long jobs closing would cut off, e.g. {"downloading Gemma"}
_shut_down = False


def busy_reasons():
    """What closing right now would interrupt (for a "close anyway?" question)."""
    return ([BUSY_WITH] if BUSY_WITH else []) + sorted(BACKGROUND)


def shutdown():
    """Close everything in a safe order. Safe to call more than once; if anything
    hangs, JARVIS quits anyway after a few seconds."""
    global _shut_down
    if _shut_down:
        return
    _shut_down = True
    import logging
    import os
    watchdog = threading.Timer(6, lambda: os._exit(0))   # never get stuck half-closed
    watchdog.daemon = True
    watchdog.start()
    busy = busy_reasons()
    log.info("Shutting down%s", f" (interrupting: {', '.join(busy)})" if busy else "")
    orb = sys.modules.get("orb")
    for step in (desktop.end_request,          # hand back the mouse and window
                 save_recap,                   # the last exchanges, for next time
                 brain.stop,                  # Claude and any command it's running
                 voice.shutdown,               # voice and hearing engines
                 gemma.unload,                 # free the graphics card
                 orb.stop if orb else None):   # the face
        try:
            if step:
                step()
        except Exception:
            log.exception("Problem while shutting down")
    if RESTARTING:
        try:
            start_again()
        except Exception:
            log.exception("Couldn't start JARVIS again")
    logging.shutdown()


atexit.register(shutdown)


def power_down_jarvis():
    """Tool: the brain decided the user wants JARVIS himself to close."""
    global POWERING_DOWN
    if CHANNEL in ("phone", "mobile"):
        return ("Not done: JARVIS can't be switched off from the phone, because "
                "nobody could start him again from there. Tell the user so.")
    POWERING_DOWN = True
    logfile.log.info("Powering down (asked in conversation)")
    return "JARVIS will close as soon as you finish this reply. Say a brief goodbye."


tools.FUNCTIONS["power_down_jarvis"] = power_down_jarvis
tools.TOOLS.append({"type": "function", "function": {
    "name": "power_down_jarvis",
    "description": "Close JARVIS himself (this program) when the user clearly wants "
                   "you to switch off, go to sleep or shut yourself down. NOT for "
                   "shutting down the computer (that's the power tool). If it's "
                   "unclear which they mean, ask.",
    "parameters": {"type": "object", "properties": {}, "required": []}}})


def restart_jarvis():
    """Tool: the brain decided the user wants JARVIS to restart himself."""
    global POWERING_DOWN, RESTARTING
    POWERING_DOWN = RESTARTING = True
    logfile.log.info("Restarting (asked in conversation)")
    return ("JARVIS will restart as soon as you finish this reply (about 10 seconds; "
            "your conversation recap comes with him). Say so briefly.")


tools.FUNCTIONS["restart_jarvis"] = restart_jarvis
tools.TOOLS.append({"type": "function", "function": {
    "name": "restart_jarvis",
    "description": "Restart JARVIS himself (this program): close and start again, e.g. "
                   "to pick up new settings or code, or when the user says 'restart "
                   "yourself'. NOT for restarting the computer (that's the power tool).",
    "parameters": {"type": "object", "properties": {}, "required": []}}})


THAT_WAS_ALL =("(The user didn't say any more after: \"{said}\". Answer it as best "
                "you can, or ask what they meant. Don't reply [go on] this time.)")


# Ways of telling him, after pausing him, to drop what he was saying
DROP_IT = re.compile(r"(jarvis,? )?(never ?mind|forget (it|about it)|drop it|skip it|"
                     r"stop|cancel|enough|that's (enough|all|fine)|no(,| need)?,? "
                     r"(thanks|thank you|that's fine)|leave it)(,? jarvis)?")

CUT_OFF_NOTE = (
    "(You were cut off mid-reply: the user said \"{phrase}\" while you were "
    "talking. The last sentence they heard (perhaps not to the end) was: "
    "\"{last}\". {rest}"
    "If they want you to stop, drop it, or move on to something else, do what "
    "they ask and don't go back to it. Otherwise, deal with what they said "
    "briefly (answer a quick question, take a correction on board), then carry "
    "on with your earlier reply from where you were cut off. Don't start over or "
    "repeat what they already heard; a short link back (\"As I was saying, "
    "sir...\") is fine. If what they said wasn't meant for you, just carry on.)\n")
CARRY_ON = ("(The user paused you and then said nothing more: carry on with your "
            "earlier reply from where you were cut off.)")


def carry_on():
    """After the user cut JARVIS off mid-reply, listen for what they want.
    Silence: he carries on from where he was (but not after "stop"). Words: he
    deals with them first, then carries on, unless they've told him to drop it
    or moved on. Returns (outcome, what the user said)."""
    global CUT_OFF
    cut, CUT_OFF = CUT_OFF, None
    if not cut:
        return "done", ""
    # The brain is told the last sentence the user heard, plus what it had
    # written so far (it may have been stopped mid-thought, so it might not
    # remember the unfinished part itself)
    last = cut["heard"][-1] if cut["heard"] else "(nothing yet)"
    written = cut["written"]
    rest = (f"What you'd written so far: \"{written[-2000:]}\". " if written else "")
    note = CUT_OFF_NOTE.format(phrase=cut["phrase"], last=last, rest=rest)
    more = next_answer(timeout=PAUSE_SECONDS)
    try:
        Exposure.carried = cut.get("exposure")
        if not more and cut["phrase"] in voice.STOP_PHRASES:
            log.info("Stopped by %r and nothing more said: not carrying on", cut["phrase"])
            return "done", ""
        if not more:
            print("(Carrying on.)")
            log.info("Nothing said after the pause: carrying on")
            # (the full model, as routing would treat this as a quick message)
            return ask_jarvis(CARRY_ON, full_model=True, note=note) or "done", ""
        if DROP_IT.fullmatch(more.lower().strip(" .,!?")):
            logfile.heard(more, "to JARVIS")
            print(f"\nJARVIS: {profile.personalize('Very good, sir.')}\n")
            say("Very good, sir.")
            return "done", ""
        log.info("Answering what was said after the pause, then carrying on")
        # The full model: the quick one tends to answer and forget to go back
        return handle(more, note=note, full_model=True), more
    finally:
        Exposure.carried = None            # never left over for an unrelated request


def hear_the_rest(outcome, said=""):
    """If the brain said you were cut off mid-sentence, listen for the rest. If
    nothing more comes, you'd finished after all: he answers what he heard
    rather than dropping it (that used to end in silence). If you paused him
    mid-reply, he listens and then carries on (carry_on)."""
    while outcome in ("go on", "paused") or (outcome == "interrupted" and CUT_OFF):
        if outcome in ("paused", "interrupted"):
            outcome, said = carry_on()
            continue
        face.state("listening")
        more = voice.listen(timeout=6, show=False)
        if not more:
            if not said:
                return "done"
            print("(Nothing more - answering what I heard.)")
            outcome = ask_jarvis(THAT_WAS_ALL.format(said=said)) or "done"
            return "done" if outcome == "go on" else outcome   # never wait twice
        print(f"You (spoken): {more}")
        said = f"{said} {more}".strip()
        outcome = handle(more)
    return outcome


def choose_brain():
    """Ask how JARVIS should think: Claude (API key or subscription) or Gemma only."""
    global BRAIN
    print("\nHow should JARVIS think?")
    print("  1. Claude, with your own Claude API key - smartest; pay-per-use on your "
          "Anthropic account (console.anthropic.com)")
    print("  2. Claude, with your Claude subscription - needs Claude Code installed and "
          "signed in (personal use)")
    print("  3. Gemma only - free, private and offline, runs on this PC (needs Ollama)")
    choice = ""
    while choice not in ("1", "2", "3"):
        choice = input("Choose 1, 2 or 3: ").strip()
    if choice == "1":
        import getpass
        key = getpass.getpass("Paste your Claude API key (hidden as you type; Enter to "
                              "add it later): ").strip()
        if key:
            cloud.save_api_key(key)
        else:
            print("No problem: add it later with  python extras/set_api_key.py")
    cloud.CONNECTION = {"1": "api_key", "2": "subscription", "3": "none"}[choice]
    BRAIN = "gemma" if choice == "3" else "claude"
    if choice != "3" and not cloud.find_claude_code():
        print("Note: Claude Code isn't installed yet, so Gemma will answer until it is.")


def first_run():
    """A new user: ask who they are (typed, before JARVIS starts listening)."""
    print("\nWelcome! Let's set JARVIS up for you.")
    profile.NAME = input("What's your name? ").strip() or "friend"
    call = input("What should JARVIS call you? (Enter for 'sir'; or ma'am, your name, "
                 "a nickname, or 'nothing'): ").strip()
    profile.CALL_ME = "" if call.lower() == "nothing" else (call or "sir")
    profile.SPEECH_HINTS = input("Any app, game or people's names he should recognise? "
                                 "(comma-separated, Enter to skip): ").strip()
    choose_brain()
    settings.save()
    print(f"Thanks, {profile.NAME}. You can change these any time by asking JARVIS.\n")
    global INTERVIEW_AT_START
    INTERVIEW_AT_START = input("Would you like JARVIS to get to know you with a short "
                               "interview once he's started? (y/n): ").strip().lower()[:1] == "y"


INTERVIEW_AT_START = False   # set by first_run
LEARN_VOICE_AT_START = False  # the app's setup asked to learn the user's voice


SHOW_ORB = True   # setting show_orb
FACE = "constellation"   # setting face (the app window's face)


def start_orb():
    """TEMPORARY: show the particle orb as JARVIS's face (the orb folder). If the
    folder has been deleted, JARVIS simply runs without a face."""
    if not SHOW_ORB:
        return
    try:
        import orb
    except ImportError:
        return
    try:
        url = orb.start(face, profile.DATA_DIR)
        log.info("Orb running at %s", url)
    except Exception:
        log.exception("The orb couldn't start")


def keyboard_reader(typed):
    """Background thread: anything typed + ENTER goes into the queue."""
    while True:
        try:
            line = input().strip()
        except (EOFError, KeyboardInterrupt):
            typed.put("exit")
            return
        if line:
            typed.put(line)


# ==========================================
# MAIN PROGRAM
# ==========================================

def boot():
    """Logging, personal files and saved settings. The first thing either way of
    running JARVIS does (main() in a terminal, app.py in a window)."""
    logfile.setup()     # <data folder>/logs/jarvis.log
    moved = profile.move_old_files()   # personal files used to sit in the code folder
    if moved:
        print(f"(Moved your {', '.join(moved)} to {profile.DATA_DIR})")
    settings.load()     # settings you changed by voice last time
    load_recap()        # what you were talking about before he was closed


def needs_setup():
    """A new user who hasn't been through first-run setup yet."""
    return not profile.NAME


def start_engines(ask_about_mic=True):
    """Pick the mic, then load the brain, the voice and speech recognition all at
    once. With the Claude brain, Gemma isn't loaded (your graphics card stays
    free); he only loads if he's needed as the backup."""
    log.info("Brain: %s | Claude connection: %s%s | Gemma: %s", BRAIN, cloud.CONNECTION,
             "" if cloud.available() else f" (not available: {cloud.why_unavailable()})",
             gemma.MODEL)
    voice.setup_mic(ask=ask_about_mic)   # saved mic if plugged in, otherwise ask
    began = time.time()
    startup()
    print("(Starting up...)")
    face.state("thinking")
    first_brain = brain.start if use_agent() else lambda: gemma.preload(instructions(gemma.MEMORY_BUDGET, gemma_mind))
    took = {}

    def timed(name, load):
        def run():
            started = time.time()
            load()
            took[name] = time.time() - started
        return threading.Thread(target=run, name=f"load-{name}")
    loaders = [timed("brain", first_brain), timed("voice", voice.warm_up),
               timed("listening", voice.warm_up_listening)]   # Vosk + Whisper
    for loader in loaders:
        loader.start()
    # Gemma can finish loading after the greeting (a question asked meanwhile just
    # waits for him); Claude's connection must be up first.
    for loader in loaders if use_agent() else loaders[1:]:
        loader.join()
    log.info("Ready in %.0fs (%s)", time.time() - began,
             ", ".join(f"{name} {seconds:.0f}s" for name, seconds in took.items())
             + ("" if "brain" in took else ", brain still loading"))
    from jarvis import phonebox
    phonebox.start()                  # live state and replies on the PhoneBox panel, if paired
    from jarvis import mqtt_control
    mqtt_control.start()              # buttons on the PhoneBox panel (MQTT broker on this PC)
    say("JARVIS online. How may I assist you, sir?")
    finished = tools.resume_timers()     # timers carry on across restarts
    if finished:
        names = " and ".join(f"your {label}" for label in finished[:3])
        say(f"While I was away, {names} finished, sir.")
    routines.start(events)   # morning briefing, email checks, meeting reminders...
    telegram.start(events)   # messages from the phone, once set up (telegram.py)
    mobile.start(sys.modules[__name__])   # the phone app, if switched on (mobile.py)
    threading.Thread(target=_watch_for_quiet, name="fresh-session", daemon=True).start()
    threading.Thread(target=check_for_update_quietly, name="update-check", daemon=True).start()


def main():
    """Run JARVIS in a terminal (app.py runs him in a window)."""
    if instance.already_running():
        print("JARVIS is already running (in his window or another terminal).")
        return
    boot()
    if needs_setup():
        first_run()
    start_engines()
    threading.Thread(target=keyboard_reader, args=(typed,), daemon=True).start()
    start_orb()              # TEMPORARY face (the orb folder); harmless if removed
    if INTERVIEW_AT_START:   # a new user asked to be interviewed during setup
        interview()
    listen_loop()
    shutdown()


def listen_loop():
    """Wait for his name (or typed messages, routines, reminders) and handle each
    request, until he's told to power down."""
    while True:
        answering = False            # a request is being handled (vs. just listening)
        try:
            print('[Waiting for "JARVIS"...]')
            face.state("idle")
            source, text = voice.wait_for_wake_word(typed, events)
            answering = True
            if source == "event":
                outcome = hear_the_rest(run_event(text))   # JARVIS speaking up on his own
                if outcome in ("quiet", "ignored"):
                    continue                    # nothing said: no need to listen for a reply
            else:
                uncertain = source == "mentioned"   # "I told Jarvis..." vs "Jarvis, ..."
                if source == "typed":
                    print(f"You: {text}")
                elif uncertain:
                    print(f"You (mentioned JARVIS): {text}")
                else:
                    if not text:
                        # Just his name: acknowledge, then listen for the command
                        import random
                        ack = random.choice([
                            "Yes, sir?", "At your service, sir.", "Sir?",
                            "How can I help, sir?", "I'm listening, sir.",
                            "What can I do for you, sir?", "Ready when you are, sir.",
                            "Go ahead, sir.", "You rang, sir?",
                        ])
                        print(profile.personalize(f"JARVIS: {ack}"))
                        say(ack)
                        face.state("listening")
                        text = voice.listen()
                        if not text:
                            print("(Didn't catch anything.)\n")
                            continue
                    print(f"You (spoken): {text}")
                outcome = hear_the_rest(handle(text, uncertain), text)

            if outcome == "exit":
                break
            if outcome == "ignored":
                continue                       # not for him: back to waiting for his name

            # Follow-up window: keep talking without saying his name again. You
            # might be talking to someone else now, so the brain judges that.
            while FOLLOW_UP_SECONDS > 0 and typed.empty():
                wait = follow_up_wait()
                print(f"[Listening for a follow-up for {wait}s...]")
                face.state("listening")
                # A request from the phone (or a reminder) doesn't wait out the window
                text = voice.listen(timeout=wait, show=False,
                                    give_up=lambda: not events.empty())
                if not text:
                    break
                print(f"You (spoken): {text}")
                outcome = hear_the_rest(handle(text, uncertain=True), text)
                if outcome == "exit":
                    return
                if outcome == "ignored":
                    break
            if source != "event":
                offer_question()               # a quiet moment: anything he's wondering?

        except KeyboardInterrupt:
            print("\n\nJARVIS: Shutting down.")
            break
        except Exception as error:
            log.exception("Problem in the listening loop")
            if answering:
                # Something broke while answering: say so, rather than just
                # going quiet (this used to show only in the terminal)
                print(f"\nJARVIS: Something went wrong with that request: {error}\n")
                face.note("Something went wrong - see the log")
                try:
                    say("Forgive me, sir, something went wrong with that. Please try again.")
                except Exception:
                    log.exception("Couldn't say so, either")
            else:
                print(f"\nJARVIS: Microphone problem: {error}")
                print("Retrying in 3 seconds...\n")
                time.sleep(3)


if __name__ == "__main__":
    main()
