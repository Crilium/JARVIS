# JARVIS phone API (version 1)

The phone app's web page and a future native Kotlin app both use this same API,
served by `jarvis/mobile.py` on the PC (default port 8787). Everything is JSON unless noted.

**Reaching it:** the server listens on `127.0.0.1:8787` only. Tailscale Serve
publishes it inside your tailnet as `https://<pc>.<tailnet>.ts.net/`. A native app
should use that HTTPS address and let Android's normal certificate checks apply
(Tailscale's certificates are real ones). Requests must carry that `.ts.net` name
as their `Host` (any HTTP client does this by itself).

**Signing in:** `POST /api/v1/login` with the password gives a token. Send it on
every other call as `Authorization: Bearer <token>`. Keep it in the Android
Keystore / EncryptedSharedPreferences. It lasts 30 days; a `401` means sign in again.

| Call | Body | Answer |
|---|---|---|
| `GET /api/v1/health` | – (no token) | `{"ok": true, "service": "jarvis", "api": 1}` |
| `POST /api/v1/login` | `{"password", "device"}` | `{"token", "days", "api"}`; `401` wrong password; `429` locked out, with `retry_after` seconds |
| `POST /api/v1/logout` | `{}` | `{"ok": true}` |
| `GET /api/v1/state` | – | `{"name", "state": "idle"\|"thinking", "question": text or null, "ready"}` |
| `POST /api/v1/chat` | `{"text"}` (up to 4000 characters) | `{"ok": true, "queued": bool}`; the reply arrives on the event stream |
| `POST /api/v1/voice` | raw **WAV** bytes, `Content-Type: audio/wav`: 16 kHz, 16-bit, mono, up to 4 MB | `{"ok": true, "text": what was heard, "queued"}` or `{"ok": false, "message"}` if nothing was heard; the reply arrives on the event stream |
| `GET /api/v1/events?after=N` | – | live stream (below) |
| `GET /api/v1/speech/<reply id>?part=N` | – | the reply read aloud in short pieces of whole sentences (`N` from 0): the first piece is small so it starts fast; the `X-Speech-Parts` header says how many there are; `404` past the last |
| `GET /api/v1/speech/<reply id>` | – | the reply read aloud: `audio/wav` or `audio/mpeg`; `503` if the PC's voice is unavailable (then use Android's own TextToSpeech) |
| `POST /api/v1/answer` | `{"id", "yes": true\|false}` or `{"id", "text"}` | `{"ok": bool}`; false if that question is no longer open |
| `GET /api/v1/notes` | – | `{"text", "version"}` |
| `PUT /api/v1/notes` | `{"text", "version"}` (the version you read) | `{"text", "version"}`; `409` with the current `{"text", "version"}` if the notes changed on the PC meanwhile (send again with the new version to overwrite) |

Errors are `{"error": "plain English message"}` with a matching HTTP status.

## The event stream

`GET /api/v1/events?after=N` is a Server-Sent Events stream (`text/event-stream`;
OkHttp's `EventSources` reads it, with the Authorization header). Each event has
an `id:` line (remember the highest one; after a dropped connection ask for
`?after=<that>`; the last 200 events are kept) and a JSON `data:` line with a `type`:

| `type` | Other fields | Meaning |
|---|---|---|
| `user` | `id`, `text`, `source` (`typed`/`voice`), `time` | a message was sent (from any phone) |
| `partial` | `text` | the reply so far, while JARVIS is still writing it (not kept in the history; empty text = drop it); the finished `reply` replaces it |
| `reply` | `id`, `text`, `time` | JARVIS answered; `id` is for `/speech/<id>` |
| `state` | `value` (`idle`/`thinking`) | what JARVIS is doing |
| `question` | `id`, `text`, `yesno` | JARVIS needs an answer (an approval). Show Yes/No (or a text box if `yesno` is false) and `POST /answer`. No answer in 10 minutes counts as no. |
| `question_done` | `id` | that question is over |
| `live` | – | everything before this was missed while you were away: show it, but don't read it aloud |

## Safety rules the client can rely on

- Anything JARVIS may do from the phone goes through the same permission checks
  as at the PC; approvals come as `question` events.
- JARVIS can't be switched off from the phone.
- Replies never contain passwords, keys or tokens (they're hidden before sending).
- Funnel (public internet) requests are rejected, and so is any `Host` that isn't
  `localhost` or a `*.ts.net` name.
