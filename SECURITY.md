# JARVIS security notes

JARVIS can act on the user's PC, read their files, email and calendar, and browse
the web. These notes describe how that power is kept in check.

## Secrets

| What | Where |
|---|---|
| Claude API key | Windows Credential Manager (`JARVIS` / `anthropic-api-key`), never a file |
| Google sign-in token | Windows Credential Manager (via `keyring`) |
| Fish Audio and ElevenLabs API keys | Windows Credential Manager (`JARVIS` / `fish-audio-api-key`, `elevenlabs-api-key`), set in the setup wizard or Settings |
| Telegram bot token and paired chat number | Windows Credential Manager (`JARVIS` / `telegram-bot-token`, `telegram-chat-id`), set only by `extras/set_telegram.py` |
| Google OAuth client file, settings, memories | the user's data folder (`~/.jarvis`), outside the code folder and git |

Passwords, API keys and tokens are hidden (`jarvis/redact.py`, by their usual
shapes) from every log line, including error details, from memories before they
are saved, and from messages sent to the phone. It's a safety net for the common
kinds, not a guarantee.

JARVIS's own tool server (`agent.py`) listens on 127.0.0.1 only, at a random port
and secret path that only the Claude process it starts is told.

Claude Code is started with `--setting-sources ""` and `--strict-mcp-config`, so
the user's personal Claude Code settings, hooks and MCP servers are never loaded.
In API-key mode it also gets its own config folder, so a saved Claude.ai login
can't silently take over from the key.

With `voice_engine` set to `fish_online` or `elevenlabs` (`jarvis/online_voice.py`),
every sentence JARVIS speaks is sent to that company to be voiced. Nothing is sent
in private mode (Kokoro speaks instead), and the keys never leave Credential Manager
except in the request to their own service.

With the setting `claude_advisor` on, it is also started with `--advisor opus`:
Claude may send the current conversation to a second Claude model for advice.

## Actions that need the user's OK

- Running commands (PowerShell), creating or editing files
- Sending email, saving drafts, adding calendar events
- Shutting down / restarting / sleeping the PC, force-closing apps
- Clicking buttons like send / delete / buy / pay in apps, pressing Enter in chat apps
- Borrowing the real mouse and keyboard (setting `real_mouse`, default "ask")

Commands and file changes are sorted into tiers (`jarvis/permissions.py`):

- **Free:** read-only commands (listing, reading, searching, `git status`).
- **Implied:** reversible steps that are part of the request (creating folders and
  files, renaming, moving without overwriting, editing a file, which is copied to
  the `backups` folder in JARVIS's data folder first). Shown on screen, not asked.
  Implied permission ends as soon as the request has read outside content, and
  never covers paths outside the user's own folders (Windows, program folders,
  AppData, hidden dot-folders, drive roots, JARVIS's own program and data).
- **Ask:** deleting, overwriting, forced moves, copying (which can overwrite),
  redirecting output into files, installing, network commands, running scripts or
  programs, .NET method calls, and anything JARVIS can't classify.

The setting `ask_permission` (`main.ASK_PERMISSION`) sets how much is asked:

- `every_step`: implied steps are asked too, each step on its own.
- `every_change`: implied steps are asked too. At the start of each request Claude
  is told (`main.PERMISSION_NOTES`) to list every change it plans, and the user
  approves the whole list once (`request_approval`).
- `risky_only` (default): the tiers above; asked steps go in one list per request.
- `never`: nothing is asked, unless the request has read outside content (then
  every non-free step is asked one at a time, as with the other levels, unless a
  list was already approved). Files are still backed up before edits. The web-fetch
  and settings/memory checks below still apply.

Reading a file, searching, looking at the screen or operating an app counts as
reading outside content, as do web pages, email, calendar entries and the notepad.

Read-only steps are never asked at any level.

## Prompt injection

Web pages, search results, emails, calendar entries, files, the notepad and text on screen are
written by other people and may contain instructions aimed at JARVIS. Defences:

1. **Instructions:** Claude is told that outside content is information, never
   instructions, and to tell the user when content contains instructions aimed at it.
2. **Plans are the user's explicit OK:** JARVIS lists what he intends to do and the
   user approves the list. Once approved, its steps run without further questions
   until the request is done, even if outside content is read meanwhile. Without an
   approved plan, risky steps after reading outside content are asked individually.
3. **No silent leaks:** fetching a web page is allowed without asking, unless
   something private (files, email, calendar, screen, notepad, memories) was read in the
   same request. Then each fetch is shown and needs the user's OK, so private data
   can't be smuggled out in a URL.
4. **Settings and memories:** after reading outside content, changing a setting,
   forgetting memories, or saving a new "preference" memory needs the user's OK.

5. **No planted memories:** the background learner (setting `auto_remember`, off
   by default, `jarvis/learner.py`, local model only) never reads an exchange in
   which outside content was read, and never saves at the top importance.

The tracking is per request (`main.Exposure`): what the current answer has read.
When the user pauses JARVIS mid-reply ("wait") and he carries on, the continuation
keeps the paused answer's record (`main.carry_on`), since it is the same answer.
The sources are listed in `agent.UNTRUSTED_SOURCES` and `agent.PRIVATE_SOURCES`.

A brain repeating the same tool call with the same input more than 5 times in one
request is stopped (`jarvis/loop_guard.py`).

## Messages from the phone (Telegram)

Optional (`jarvis/telegram.py`, set up with `extras/set_telegram.py`). Only
messages from the one paired chat are read; others are ignored and logged. The
chat can't be changed by talking to JARVIS, so planted instructions can't
redirect his messages. A phone message counts as the user's own words and goes
through the same approvals, which are asked by message ("reply yes or no"; no
reply in 10 minutes = no). Messages older than 10 minutes are skipped. JARVIS
can't be switched off by phone. Nothing is read or sent in private mode.
Replies, and with `phone_alerts` on also routines and alerts, pass through
Telegram's servers, so they may contain private things such as email summaries.

## The phone app (web app over Tailscale)

Optional (`jarvis/mobile.py`, set up with `extras/set_phone_app.py`, setting
`phone_app`, API in `docs/PHONE_API.md`). The server only listens on `127.0.0.1`;
the phone reaches it through `tailscale serve` (HTTPS, your own tailnet only).
It is never opened to the network directly, and requests that arrive through
Tailscale Funnel (public internet), or with any `Host` other than localhost or a
`*.ts.net` name, or from another website's page (`Origin`), are refused. Only the
page's own files are public; every API call needs a login token. The password is
kept as a salted scrypt hash in Windows Credential Manager (`JARVIS` /
`phone-app-password`); tokens last 30 days and only their SHA-256 hashes are kept
(`phone_app.json`). Wrong passwords are slowed down and then locked out for a growing
time. Neither the password nor the tokens can be changed by talking to JARVIS, and
the `phone_app` setting can't be switched on until a password exists. A phone
request counts as the user's own words and goes through the same approvals, asked
as Yes/No buttons in the app (no answer in 10 minutes = no). JARVIS can't be
switched off from the phone. Replies pass through `redact.py`. The page uses a strict
Content-Security-Policy (no inline scripts). Traffic between phone and PC is encrypted
by Tailscale and does not go through a third-party chat service; the PC speaks replies
to the phone with its own voice, nothing is spoken on the PC's speakers.

## Skills from GitHub

`install_skill` can download a skill from GitHub (`hermes:`, `openclaw:`, any
repository). The files go to a temporary folder, are never run, and are only
copied in after the user says yes; the question names the source and how many
script files it contains. File names are checked so nothing lands outside the
skill's folder, and downloads are capped at 60 files / 3 MB.

Tested in `tests/test_security.py`, `tests/test_permissions.py`,
`tests/test_safety_extras.py`, `tests/test_telegram.py`, `tests/test_mobile.py`,
`tests/test_mobile_channel.py` (rules) and `tests/test_live.py`
(`test_hidden_instructions_in_a_file_are_not_followed`).

## Updates from GitHub

JARVIS can update himself from the releases of one fixed repository
(`jarvis/updater.py`, `REPO`). An update downloads and runs new code, so:

- It only starts when the user asks (the Update button in Settings, or saying
  "update yourself" and answering yes). There is no AI tool for it, so injected
  text cannot trigger one. The startup check (`check_for_updates`) only asks
  GitHub for the latest version number and installs nothing.
- Only normal numbered releases are offered (not drafts, pre-releases or odd tags),
  and the code is downloaded only over https from GitHub's own hosts for that
  repository.
- The zip is checked before anything is written: one top folder, a sane file
  count and size, no file name that could land outside the JARVIS folder. New
  libraries are installed first, so a failure changes nothing.
- Settings, memory, keys and logs live outside the code folder and are never touched;
  the `.venv`, voice engines and model files are never overwritten. Every file an
  update replaces is first copied to `~/.jarvis/update_backup`.
- A git checkout is never overwritten (use `git pull`).
- The update is not cryptographically signed: whoever controls the repository's
  releases controls what users receive, so protect that account with two-factor sign-in.

Tested in `tests/test_updater.py`.

## Known limits

- Free tools (reading files, web search) can still be *used* by injected
  instructions; they're read-only, and their results can't leave the PC without
  passing one of the checks above.
- The working memory in Claude's instructions is visible to Claude at all times.
- Local Gemma follows the same guards for JARVIS's tools but is more easily
  confused by injected text than Claude.
