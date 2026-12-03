# J.A.R.V.I.S.

A voice assistant for Windows. Say "Jarvis" and talk to him: he answers out loud,
remembers what you tell him, and can act on your PC (open apps, control music and
volume, set timers, read the screen, work with files, email and calendar), asking
before anything risky. His window is a HUD with widgets he opens and closes when you
ask, and he can show real apps like Chrome or Discord inside them.

His thinking is done by Claude (through Claude Code). Gemma, running on your own PC,
is an optional offline backup.

> JARVIS is still in development. Expect rough edges.

## What you need

- Windows 10 or 11 (64-bit)
- A microphone and speakers
- About 2 GB of free disk space
- Internet, and one of:
  - a **Claude API key** (pay per use, from [console.anthropic.com](https://console.anthropic.com); set a monthly spend limit there), or
  - a **Claude subscription** with Claude Code signed in on this PC
- Optional: [Ollama](https://ollama.com) for the offline Gemma brain and private mode
  (with `nomic-embed-text` pulled, his memory search also understands meaning, not
  just words)

## Installing

1. Download JARVIS (green **Code** button → **Download ZIP**, then unzip it), or
   `git clone` it. Put it somewhere permanent, like `C:\JARVIS`.
2. Double-click **`install.cmd`**. If Windows says **"Windows protected your PC"**,
   click **More info → Run anyway**. Windows shows this for any script downloaded
   from the internet that isn't signed by a company.

The installer sets up Python 3.12 (offering to install it if missing), JARVIS's
packages, his voice (about 350 MB), Claude Code if you want it, and a **JARVIS** icon
on your Desktop and in the Start menu. Run it again any time to repair or update.

## First start

Double-click **JARVIS** on your Desktop. A short setup asks your name, your
microphone, how he should connect to Claude, how careful he should be, voice and
sound options, which voice speaks (Kokoro, Fish Speech, or the online Fish Audio,
ElevenLabs or Microsoft voices), and optional extras (memory search by meaning, speaking up on his
own, Gmail and Google Calendar). The connection choices:

- **API key:** paste your key when asked. It's stored in Windows Credential Manager,
  never in a file. To change it later: `.venv\Scripts\python extras\set_api_key.py`
- **Subscription:** uses Claude Code as signed in on this PC (run `claude` once in
  a terminal to sign in).
- **Local model:** any Ollama model that supports tools does all the thinking, on
  your PC. `gemma4:12b` suits most graphics cards; pick a bigger one if yours can
  take it. Setup can download it. Change it later with the `local_model` setting.

Then say "Jarvis" or type in the box. Starting him while he's open brings his window
to the front.

## Using him

- **Stop:** close the window, or say "Jarvis, power down". "Jarvis, restart yourself" starts
  him fresh.
- **Widgets:** ask for them ("show the clock", "open my notes", "show system stats",
  "close all widgets") or use the dock at the bottom of the window. There are clock,
  system, timers, media, notes and conversation widgets, and he can make his own
  panels ("put a shopping list on screen"). Drag them by their title, resize from
  the corner; they remember where you left them.
- **Apps in widgets:** "Jarvis, put Chrome in a widget" shows the real app inside a
  frame in his window (Chrome, Discord, SolidCraft...). Closing the widget gives the
  app its own window back; the app stays open. His face moves to the corner while
  an app is shown.
- **What he's doing:** each step of a request shows in the window as he works, and
  permission questions have Yes/No buttons (saying yes or no works too).
- **Settings:** the gear button, or just ask ("Jarvis, turn curiosity down",
  "talk a bit faster", "I have something private, don't use Claude").
- **Safety:** he asks before running commands, changing or deleting files, sending
  email, adding calendar events, or clicking buttons like send or buy. The
  `ask_permission` setting chooses how often he asks: `every_step`, `every_change`,
  `risky_only` (default) or `never`. Details in [SECURITY.md](SECURITY.md).
- **Music:** he pauses music and videos while he talks and carries them on after
  (setting `pause_media`).
- **Only your voice:** say "learn my voice", then turn on `only_my_voice` so he
  ignores other people and the TV.
- **Look and sound:** `face`, `animations`, `sound_effects` and `sound_volume` in
  Settings.
- **Your data** (settings, memories, Google sign-in) lives in `%USERPROFILE%\.jarvis`,
  not in the JARVIS folder. Logs are in `%USERPROFILE%\.jarvis\logs\jarvis.log`.

### Fish Speech voice (optional)

A voice cloned from a sample you choose. Needs Fish Speech installed separately and
about 4.5 GB of free graphics memory; otherwise he speaks with Kokoro.

1. In Settings, set `fish_speech_folder` (e.g. `C:\FishSpeech`; on a fast SSD it loads much quicker) and turn on
   `fish_compile` (needs `triton-windows` in Fish Speech's Python; without it Fish
   is too slow).
2. Set `fish_voice_sample` to a clean 10 to 30 second `.wav`, with the exact words
   in a `.txt` file of the same name next to it.
3. Set `voice_engine` to `fish`. Kokoro speaks while Fish loads.

### Online voices (optional)

No graphics card needed, but paid per use and what he says is sent to the company.
Pick one in setup, or in Settings, Voice: set `voice_engine` to `fish_online`
([Fish Audio](https://fish.audio), voice by `fish_online_voice` ID) or `elevenlabs`
([ElevenLabs](https://elevenlabs.io), voice by `elevenlabs_voice` ID), and save its API
key in the box under it (kept in Windows Credential Manager). Kokoro speaks if the
service fails, and always in private mode.

### PhoneBox panel (optional)

If you run the PhoneBox agent on this PC, JARVIS shows his state and replies on it,
and with a local MQTT broker (Mosquitto, port 1883) plus `pip install paho-mqtt` its
buttons can control him. Without them he works the same.

### Phone app (optional, Android)

Chat, push-to-talk, spoken replies and your notes from your phone, served from this
PC and reached only through your own [Tailscale](https://tailscale.com) network
(HTTPS, never the public internet).

Run one command and follow it:

```
.venv\Scripts\python extras\set_phone_app.py
```

It chooses the password, finds (or installs) Tailscale, publishes the app inside your
tailnet, tests the route and shows the address and a QR code to scan with your phone.
You still do three things yourself: sign in to Tailscale (PC and phone, same account),
click "Enable HTTPS" at https://login.tailscale.com/admin/dns once, and on the phone
use Chrome's menu, "Add to Home screen". Restart JARVIS afterwards.

Something not working? `extras\set_phone_app.py --check` tests every step and says what
to fix. Also: `--status`, `--sign-out-all` (lost phone) and `--remove`. The API a native
app can use is in `docs/PHONE_API.md`; the safety rules are in `SECURITY.md`.

## Uninstalling

Delete the JARVIS folder, the JARVIS shortcuts on your Desktop and Start menu, and
(to also remove your settings and memories) `%USERPROFILE%\.jarvis`.

## For developers

- Install as above, then `.venv\Scripts\python -m pip install -r requirements-dev.txt`
- Terminal version, no window: `.venv\Scripts\python main.py`
- Window in your normal browser: `.venv\Scripts\python app.py --browser`
- Tests: `.venv\Scripts\python -m pytest` (add `--live` for the ones that use real
  Claude, Gemma and audio; they use a little of your Claude plan)
- Lint: `.venv\Scripts\python -m pyflakes main.py app jarvis tests`
- Learn from your Claude Code sessions with Gemma (lessons wait for your review):
  `.venv\Scripts\python extras\session_learner.py` (`run`, `review`, `approve N`...)
- Publishing an update: raise `__version__` in `jarvis/__init__.py`, commit, then
  `gh release create v0.2.0 --title "0.2.0" --notes "What's new..."`. The tag must
  match `__version__` and be a plain number like `v0.2.0`. People's JARVIS offers it
  at their next start.
- Testing an update before others get it (do this for a release's first real run).
  An update never replaces a git checkout, so test on a copy without `.git`:
  1. Copy the JARVIS folder (with its `.venv`) somewhere else and delete the copy's `.git`
     folder. Edit the copy's `jarvis/__init__.py` so `__version__` is older than the
     release (for example `0.1.0`).
  2. Start the copy and say "check for updates". It should report the new version and
     ask. Say yes.
  3. It should download, restart, and report the new version. Check that your settings
     and memories are untouched, and that the replaced files are kept in
     `%USERPROFILE%\.jarvis\update_backup`.
  4. If something went wrong, the log (`logs\jarvis.log`) says what, and the backup
     folder holds the old files to copy back. Fix it, then publish a newer version.
- Small updates get small numbers (`v0.1.2`); big features get bigger ones (`v0.2.0`).
  Docs-only changes don't need a release.
- Architecture overview: [CLAUDE.md](CLAUDE.md). Safety design: [SECURITY.md](SECURITY.md)

## License

MIT, see [LICENSE](LICENSE). The orb animation (`orb/`) and three.js (`*/lib/`)
keep their own MIT licenses, included next to them.
