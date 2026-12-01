# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

JARVIS is a Windows voice assistant (Python 3.12, `.venv`). Code comments and docstrings are written in plain English for a non-specialist reader; keep that style.

## Commands

- Run with window: `.venv\Scripts\python app.py` (`--browser` opens the UI in a normal browser for testing)
- Run in terminal, no window: `.venv\Scripts\python main.py`
- Quick tests (no internet/mic/AI, seconds): `.venv\Scripts\python -m pytest`
- Single test: `.venv\Scripts\python -m pytest tests/test_router.py::test_name`
- Live tests (real Claude, Gemma, voice; uses Claude plan): add `--live` (tests marked `live` are skipped otherwise)
- Lint: `.venv\Scripts\python -m pyflakes main.py app jarvis tests`
- Set API key: `.venv\Scripts\python extras\set_api_key.py`; desktop shortcuts: `extras\make_shortcuts.py`

`tests/conftest.py` sets `JARVIS_DATA` to a temp folder before any `jarvis` import, so tests never touch real user data. Keep that ordering when adding test setup.

## Architecture

- **`main.py`** is the hub: startup, the listen loop, `handle()` for each request, and registration of every voice-changeable setting (`settings.register(...)` with plain-English descriptions the AI reads). `app.py` wraps it in a pywebview window; `app/server.py` is the window's local HTTP server (`POST /api/<action>`, `GET /events` stream, secret token, 127.0.0.1 only) serving `app/ui/`.
- **Brains:** `BRAIN = "claude"` runs one long-lived Claude Code process (`jarvis/agent.py`), with Gemma via Ollama (`jarvis/gemma.py`) as offline/private-mode backup. `jarvis/cloud.py` finds Claude Code and handles the connection mode (`api_key` / `subscription` / `none`). `jarvis/router.py` picks Haiku vs. the full model with offline regex rules, switching model inside the same session. `jarvis/personality.py` builds the system prompt both brains share.
- **JARVIS's tools** (`jarvis/tools.py`, `desktop.py`, `app_agent.py`, `solidcraft.py`, `google_mcp.py`) are served to Claude by `agent.py` as a private local MCP server (random port + secret path). Every tool call and approval is handed to the main thread so speech, confirmations and actions never overlap.
- **Safety** (see `SECURITY.md`, which must stay accurate): `jarvis/permissions.py` sorts commands/file changes into free / implied / ask tiers; `main.Exposure` tracks per request whether untrusted (`agent.UNTRUSTED_SOURCES`) or private (`agent.PRIVATE_SOURCES`) content was read, which tightens approvals and web fetches. Claude Code is launched with `--setting-sources ""` and `--strict-mcp-config`. Security rules are covered by `tests/test_security.py` and `tests/test_permissions.py`.
- **Voice** (`jarvis/voice.py`): Vosk wake word + Whisper speech recognition, Kokoro speech; fallbacks edge-tts then Windows voice. Kokoro and Whisper run as separate one-line-JSON subprocess servers (`kokoro/kokoro_server.py`, `whisper/whisper_server.py`) under their own interpreter `kokoro/env`. Optional Fish Speech (`jarvis/fishspeech.py`) runs from the user's external Fish Speech install's `.venv`.
- **Memory** (`jarvis/memory.py`): SQLite `memory.db` with a fixed-size working memory injected into the prompt plus searchable long-term memory (tags, links, importance/fading). `curiosity.py` and `routines.py` drive proactive questions and scheduled events.
- **User data** lives outside the repo in `~/.jarvis` (or `JARVIS_DATA`): `settings.json`, `mic.json`, `memory.db`, `google_client.json`, logs at `logs\jarvis.log`. Secrets (API key, Google token) are in Windows Credential Manager via `keyring`, never files. Use `profile.data_file(name)` for paths.
- Large engine files (Kokoro model/voices, Vosk/Whisper models, speaker model, Ollama `gemma4:12b`) are downloaded separately and not in git.
