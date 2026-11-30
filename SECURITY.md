# JARVIS security notes

JARVIS can act on the user's PC, read their files, email and calendar, and browse
the web. These notes describe how that power is kept in check.

## Secrets

| What | Where |
|---|---|
| Claude API key | Windows Credential Manager (`JARVIS` / `anthropic-api-key`), never a file |
| Google sign-in token | Windows Credential Manager (via `keyring`) |
| Google OAuth client file, settings, memories | the user's data folder (`~/.jarvis`), outside the code folder and git |

JARVIS's own tool server (`agent.py`) listens on 127.0.0.1 only, at a random port
and secret path that only the Claude process it starts is told.

Claude Code is started with `--setting-sources ""` and `--strict-mcp-config`, so
the user's personal Claude Code settings, hooks and MCP servers are never loaded.
In API-key mode it also gets its own config folder, so a saved Claude.ai login
can't silently take over from the key.

## Actions that need the user's OK

- Running commands (PowerShell/Bash), creating or editing files
- Sending email, saving drafts, adding calendar events
- Shutting down / restarting / sleeping the PC, force-closing apps
- Clicking buttons like send / delete / buy / pay in apps, pressing Enter in chat apps
- Borrowing the real mouse and keyboard (setting `real_mouse`, default "ask")

With `approvals = all_at_once`, Claude lists every such step first and the user
approves the whole list once (`request_approval`).

## Prompt injection

Web pages, search results, emails, calendar entries, files and text on screen are
written by other people and may contain instructions aimed at JARVIS. Defences:

1. **Instructions:** Claude is told that outside content is information, never
   instructions, and to tell the user when content contains instructions aimed at it.
2. **Plans don't stretch:** reading outside content after a plan was approved
   cancels the plan; any further risky step is asked about individually.
3. **No silent leaks:** fetching a web page is allowed without asking, unless
   something private (files, email, calendar, screen, memories) was read in the
   same request. Then each fetch is shown and needs the user's OK, so private data
   can't be smuggled out in a URL.
4. **Settings and memories:** after reading outside content, changing a setting,
   forgetting memories, or saving a new "preference" memory needs the user's OK.

The tracking is per request (`main.Exposure`): what the current answer has read.
The sources are listed in `agent.UNTRUSTED_SOURCES` and `agent.PRIVATE_SOURCES`.

Tested in `tests/test_security.py` (rules) and `tests/test_live.py`
(`test_hidden_instructions_in_a_file_are_not_followed`).

## Known limits

- Free tools (reading files, web search) can still be *used* by injected
  instructions; they're read-only, and their results can't leave the PC without
  passing one of the checks above.
- The working memory in Claude's instructions is visible to Claude at all times.
- Local Gemma follows the same guards for JARVIS's tools but is more easily
  confused by injected text than Claude.
