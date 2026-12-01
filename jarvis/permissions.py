"""
Implied permissions: which of Claude's steps need the user's OK.

Every command or file change is sorted into one of three tiers:

    FREE     read-only (listing files, reading, git status...): never asked
    IMPLIED  reversible and part of what was asked (creating folders and files,
             renaming, moving, editing a file, which is backed up first): done
             without asking, but shown on screen
    ASK      anything irreversible or outward (delete, overwrite, send, install,
             buy, shut down), anything outside the user's own folders, and
             anything JARVIS can't be sure about: asked once (or covered by an
             approved plan)

main.approve_step makes the final call: implied permission ends as soon as the
request has read outside content (it could hide instructions), and the
"implied_permissions" setting turns it off.
"""

import os
import re
import shutil
import time

from . import profile

FREE, IMPLIED, ASK = "free", "implied", "ask"
ENABLED = True            # setting implied_permissions

JARVIS_FOLDER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKUP_FOLDER = os.path.join(profile.DATA_DIR, "backups")
KEEP_BACKUPS = 200        # oldest backups are removed beyond this many
# Folders that are never "the user's own": changes there are always asked
BLOCKED_FOLDERS = {"windows", "program files", "program files (x86)", "programdata",
                   "appdata", "$recycle.bin", "system volume information", "system32"}

# ---------- commands ----------

# PowerShell cmdlets and aliases, and Bash commands, that only read
READ_COMMANDS = {
    # PowerShell
    "get-childitem", "gci", "ls", "dir", "get-content", "gc", "cat", "type",
    "get-item", "gi", "get-itemproperty", "gp", "get-location", "gl", "pwd",
    "test-path", "resolve-path", "rvpa", "split-path", "join-path", "convert-path",
    "select-string", "sls", "measure-object", "measure", "sort-object", "sort",
    "where-object", "where", "?", "foreach-object", "foreach", "%",
    "select-object", "select", "group-object", "group", "format-table", "ft",
    "format-list", "fl", "format-wide", "fw", "out-string", "out-null", "out-host",
    "write-output", "echo", "write", "write-host", "get-date", "get-process", "ps",
    "get-service", "gsv", "get-command", "gcm", "get-help", "get-filehash",
    "get-acl", "get-computerinfo", "get-volume", "get-psdrive", "gdr", "get-disk",
    "get-netadapter", "get-netipaddress", "get-ciminstance", "gcim", "get-wmiobject",
    "gwmi", "get-hotfix", "get-uptime", "get-member", "gm", "get-variable", "gv",
    "get-history", "h", "get-culture", "get-timezone", "get-clipboard",
    "convertto-json", "convertfrom-json", "convertto-csv", "convertfrom-csv",
    "import-csv", "compare-object", "diff", "tee-object", "hostname", "whoami",
    "ipconfig", "systeminfo", "tasklist", "where.exe",
    "get-winevent", "get-eventlog", "get-printer", "get-appxpackage", "get-package",
    "get-localuser", "get-pnpdevice", "get-netconnectionprofile", "get-random",
    "new-object", "start-sleep", "sleep", "out-gridview",
    # Bash
    "head", "tail", "grep", "wc", "du", "df", "stat", "file", "which", "uniq",
    "cut", "basename", "dirname", "realpath", "readlink", "date", "true", "printf",
    "env", "uname", "tree", "less", "more", "sed", "find", "awk", "jq",
}
# Commands that create, rename or move without ever overwriting (they fail if the
# target exists, unless forced)
REVERSIBLE_COMMANDS = {
    "new-item", "ni", "mkdir", "md", "rename-item", "ren", "rni", "move-item",
    "mi", "move", "compress-archive", "expand-archive", "touch",
}
# PowerShell's mv aliases Move-Item (safe); Bash's mv and cp overwrite unless -n
BASH_NO_CLOBBER = {"mv", "cp"}
# Language words that aren't commands themselves (what they run is checked)
KEYWORDS = {"if", "else", "elseif", "for", "foreach", "while", "do", "switch",
            "try", "catch", "finally", "return", "in", "then", "fi", "done", "param",
            "begin", "process", "end", "break", "continue", "-not", "!"}
READ_GIT = {"status", "log", "diff", "show", "branch", "ls-files", "rev-parse",
            "blame", "remote", "describe", "shortlog", "tag", "config"}
# Harmless .NET methods on values (anything else like .Delete() is asked about)
SAFE_METHODS = {"tostring", "trim", "trimend", "trimstart", "split", "replace",
                "substring", "tolower", "toupper", "contains", "startswith",
                "endswith", "gettype", "indexof", "padleft", "padright", "join",
                "format", "equals", "getfilename", "getextension", "combine",
                "getfilenamewithoutextension", "getdirectoryname", "exists", "now",
                "round", "floor", "ceiling", "abs", "min", "max", "parse"}
# Hides what will really run: always ask
OPAQUE = re.compile(r"(?i)\b(iex|invoke-expression|invoke-command|icm|-enc\w*|"
                    r"frombase64string|scriptblock|add-type|eval|exec|source)\b")


def _strip_strings(command):
    """Replace quoted text with S (so words inside it aren't taken for commands).
    Returns None if a double-quoted string runs a command inside it."""
    for match in re.finditer(r'"(?:[^"`]|`.)*"', command):
        if "$(" in match.group():
            return None
    command = re.sub(r'"(?:[^"`]|`.)*"', "S", command)
    return re.sub(r"'[^']*'", "S", command)


def _command_words(command):
    """The word in command position of every part of a command line."""
    words = []
    for part in re.split(r"\|\||&&|[|;\n{}()]|\$\(|@\(|`n", command):
        part = re.sub(r"^\s*\$[\w:]+\s*[-+*/]?=\s*", "", part)   # $x = ...
        part = re.sub(r"^\s*\[[\w.\[\]]+\]\s*", "", part)        # [int] ...
        tokens = part.split()
        if not tokens:
            continue
        first = tokens[0].lower()
        if first == "s" or not re.fullmatch(r"[a-z][\w.\-]*|[?%!&.]", first):
            continue          # a value ($x, -Recurse, 12, a string), not a command
        words.append((first, tokens[1:]))           # & and . (run a script) are asked
    return words


def _paths_in(command):
    return re.findall(r"(?i)(?<![\w])(?:[a-z]:[\\/]|\\\\)[^\s'\";|,)]*", command)


def classify_command(command, shell="PowerShell"):
    """FREE, IMPLIED or ASK for one PowerShell or Bash command line."""
    if not command.strip() or OPAQUE.search(command):
        return ASK
    # Paths outside the user's own folders, or written via environment variables
    # JARVIS can't check, take the step beyond what was asked
    if any(not path_is_ordinary(p) for p in _paths_in(command)) or \
            re.search(r"(?i)\$env:(?!userprofile\b|home\b)|\.\.[\\/]", command):
        return ASK
    stripped = _strip_strings(command)
    if stripped is None:
        return ASK
    # Redirecting output into a file overwrites it (nowhere/$null is fine)
    for target in re.findall(r"\d?\*?>>?\s*(\S*)", stripped):
        if target.lower() not in ("$null", "&1", "/dev/null", "nul"):
            return ASK
    # .NET calls like [IO.File]::Delete(...) or $file.MoveTo(...)
    for method in re.findall(r"(?:::|\.)(\w+)\s*\(", stripped):
        if method.lower() not in SAFE_METHODS:
            return ASK
    tier = FREE
    for word, args in _command_words(stripped):
        word = word.removesuffix(".exe") if word != "where.exe" else word
        rest = " ".join(args).lower()
        if word in KEYWORDS:
            continue
        if word == "git":
            sub = args[0].lower() if args else ""
            if sub in READ_GIT and not re.search(r"(^|\s)-(d|D|m|M|-delete|-set)\b|\s--add\b",
                                                 " ".join(args)):
                continue
            return ASK
        if word in ("sed", "find", "awk") and re.search(
                r"(^|\s)(-i|--in-place|-delete|-exec\w*|-ok)\b|system\s*\(", rest):
            return ASK
        if word in READ_COMMANDS:
            continue
        if shell == "Bash" and word in BASH_NO_CLOBBER:
            if re.search(r"(^|\s)-\w*n\b|--no-clobber", rest):
                tier = IMPLIED
                continue
            return ASK
        if word in REVERSIBLE_COMMANDS and shell != "Bash" or word in ("mkdir", "touch"):
            makes_folder = word in ("mkdir", "md") or re.search(
                r"-(itemtype|type|it)\s+directory\b", rest)
            if re.search(r"(^|\s)-(force|f|confirm:\$false|update)\b", rest) \
                    and not makes_folder:      # forcing a folder can't overwrite anything
                return ASK                     # forced: may overwrite
            tier = IMPLIED
            continue
        return ASK                             # unknown or risky: ask
    return tier


# ---------- files ----------

def path_is_ordinary(path):
    """A path in the user's own folders: not Windows or program folders, app data,
    hidden dot-folders, drive roots or JARVIS's own program."""
    try:
        full = os.path.normcase(os.path.abspath(os.path.expanduser(path)))
    except (TypeError, ValueError):
        return False
    parts = re.split(r"[\\/]+", full)
    if len(parts) < 2 or not parts[0] or not parts[1]:
        return False                                  # a drive root or network share
    if any(p in BLOCKED_FOLDERS or (p.startswith(".") and p not in (".", "..")) for p in parts[1:]):
        return False
    jarvis = os.path.normcase(JARVIS_FOLDER)
    data = os.path.normcase(os.path.abspath(profile.DATA_DIR))
    return not any(full == f or full.startswith(f + os.sep) for f in (jarvis, data))


def classify(tool_name, tool_input):
    """FREE, IMPLIED or ASK for one of Claude's steps."""
    if tool_name in ("PowerShell", "Bash"):
        return classify_command(tool_input.get("command", ""), tool_name)
    if tool_name in ("Edit", "Write"):
        path = tool_input.get("file_path", "")
        if not path_is_ordinary(path):
            return ASK
        if tool_name == "Write" and os.path.exists(path):
            return ASK                         # overwriting a whole file
        return IMPLIED
    return ASK                                 # email, calendar, anything else


def back_up(path):
    """Copy a file before an implied edit, so it can be undone. Returns the copy's
    path, or None if there was nothing to back up."""
    if not os.path.isfile(path):
        return None
    os.makedirs(BACKUP_FOLDER, exist_ok=True)
    copy = os.path.join(BACKUP_FOLDER,
                        f"{time.strftime('%Y%m%d-%H%M%S')}_{os.path.basename(path)}")
    shutil.copy2(path, copy)
    with open(os.path.join(BACKUP_FOLDER, "index.txt"), "a", encoding="utf-8") as index:
        index.write(f"{os.path.basename(copy)}\t{os.path.abspath(path)}\n")
    backups = sorted(f for f in os.listdir(BACKUP_FOLDER) if f != "index.txt")
    for old in backups[:-KEEP_BACKUPS]:
        try:
            os.remove(os.path.join(BACKUP_FOLDER, old))
        except OSError:
            pass
    return copy
