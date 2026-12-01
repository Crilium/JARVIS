"""
Agent Skills (https://agentskills.io): folders of instructions JARVIS can learn
new jobs from.

A skill is a folder with a SKILL.md file: a short YAML header (name and
description) and Markdown instructions, optionally with scripts/, references/
and assets/ folders. JARVIS finds the skills in

    <his data folder>\\skills\\<name>\\SKILL.md      (his own; "install skill" puts them here)
    ~\\.agents\\skills\\<name>\\SKILL.md             (shared with other AI apps)

Only each skill's name and description go into his instructions. When a request
matches one, the brain calls use_skill to read the full instructions, then
follows them (reading the skill's other files with read_skill_file when told to).

Skills are instructions he follows, so only install ones you trust: a skill
can't do anything his normal safety rules wouldn't allow (deleting, sending,
running scripts and the like still ask you first), but a bad one could ask him
to try. Installing a skill always asks you first.

Skills can also be installed straight from GitHub ("install hermes:arxiv"), from
Nous Research's Hermes Agent collection, the OpenClaw community collection, or
any repository: see GITHUB SKILLS below.
"""

import os
import re
import shutil
import tempfile
import zipfile
from urllib.parse import quote

import yaml

from . import face, profile
from .log import log

ENABLED = True                  # setting skills
SHARED_FOLDER = os.path.join(os.path.expanduser("~"), ".agents", "skills")
# The skills you've given Claude Code are his too (setting claude_code_skills)
USE_CLAUDE_CODE_SKILLS = True
CLAUDE_CODE_FOLDER = os.path.join(os.path.expanduser("~"), ".claude", "skills")
SUMMARY_CHARS = 160             # each skill's description in Claude's list (full text on use)
MAX_SKILLS = 200
MAX_DEPTH = 3                   # folder levels searched below each skills folder
MAX_FILE_CHARS = 20000          # longest file read_skill_file returns
# "synced": the Claude app's own skills (its browser and the like), not JARVIS's
SKIP = {".git", "node_modules", "__pycache__", ".venv", "synced"}
NAME_RULE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")

confirm = None                  # set by main: ask the user yes/no (installing)


def own_folder():
    return os.path.join(profile.DATA_DIR, "skills")


def folders():
    """Where skills are looked for, lowest priority first (a skill of the same
    name in a later folder wins)."""
    return ([CLAUDE_CODE_FOLDER] if USE_CLAUDE_CODE_SKILLS else []) + [SHARED_FOLDER, own_folder()]


def parse(path):
    """(header dict, instructions) from a SKILL.md, or raises ValueError."""
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        text = f.read()
    match = re.match(r"^---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)(.*)$", text, re.S)
    if not match:
        raise ValueError("no --- header at the top")
    header_text, body = match.groups()
    try:
        header = yaml.safe_load(header_text)
    except yaml.YAMLError:
        # a common slip: an unquoted colon in a value ("description: Does X: Y")
        fixed = "\n".join(re.sub(r"^(\s*[\w-]+):\s+(.*:.*)$",
                                 lambda m: f'{m[1]}: "{m[2].replace(chr(34), chr(39))}"', line)
                          for line in header_text.splitlines())
        try:
            header = yaml.safe_load(fixed)
        except yaml.YAMLError as error:
            raise ValueError(f"its header isn't valid YAML ({error})")
    if not isinstance(header, dict):
        raise ValueError("its header isn't a list of fields")
    description = str(header.get("description") or "").strip()
    if not description:
        raise ValueError("it has no description")
    header["description"] = description
    return header, body.strip()


def _skill_files(root):
    """Every SKILL.md below root (a few levels deep, skipping junk folders)."""
    if not os.path.isdir(root):
        return
    base = root.rstrip("\\/").count(os.sep)
    for folder, subfolders, files in os.walk(root):
        subfolders[:] = [s for s in subfolders if s not in SKIP]
        if folder.count(os.sep) - base >= MAX_DEPTH:
            subfolders[:] = []
        if "SKILL.md" in files:
            yield os.path.join(folder, "SKILL.md")
            subfolders[:] = []          # a skill's own folders aren't more skills


def discover():
    """{name: {"name", "description", "folder", "path"}} of every usable skill."""
    found = {}
    if not ENABLED:
        return found
    for root in folders():
        for path in _skill_files(root):
            folder = os.path.dirname(path)
            try:
                header, _ = parse(path)
            except (ValueError, OSError) as error:
                log.warning("Skill %s skipped: %s", path, error)
                continue
            name = str(header.get("name") or os.path.basename(folder)).strip()
            if not NAME_RULE.match(name) or len(name) > 64:
                log.warning("Skill %s: name %r doesn't follow the rules (still used)", path, name)
            if name != os.path.basename(folder):
                log.info("Skill %s: name %r differs from its folder name", path, name)
            if name in found and found[name]["description"] != header["description"][:1024]:
                log.info("Skill %r in %s replaces a different one in %s", name, folder,
                         found[name]["folder"])
            found[name] = {"name": name, "description": header["description"][:1024],
                           "folder": folder, "path": path}
            if len(found) >= MAX_SKILLS:
                return found
    return found


def summary(description, limit=SUMMARY_CHARS):
    """A description's first sentence, at most limit characters."""
    first = re.split(r"(?<=[.!?])\s", " ".join(description.split()), 1)[0]
    return first if len(first) <= limit else first[:limit].rsplit(" ", 1)[0] + "..."


def catalog(compact=False):
    """The part of his instructions that lists his skills ("" if none). It goes
    with every message, so it's kept short: a one-sentence summary of each, or
    only the names (compact, for Gemma's small memory). use_skill has the rest."""
    found = discover()
    if not found:
        return ""
    if compact:
        lines = "Skills: " + ", ".join(found) + "."
    else:
        lines = "\n".join(f"- {s['name']}: {summary(s['description'])}"
                          for s in found.values())
    match = ("might match a skill (by its name; list_skills describes them)" if compact
             else "matches a skill's description")
    return ("\n\nSKILLS: extra know-how you've been given, each for particular "
            f"tasks. When a request {match}, call use_skill "
            "with its name BEFORE doing the task, then follow its instructions "
            "(they may tell you to read more of its files with read_skill_file, "
            "or to run its scripts: use the full paths it gives).\n" + lines)


def _get(name):
    found = discover()
    skill = found.get(str(name).strip())
    if not skill:
        known = ", ".join(found) or "none installed"
        raise ValueError(f"There's no skill called '{name}' (skills: {known}).")
    return skill


def use_skill(name):
    """The full instructions of one skill, for the brain to follow."""
    try:
        skill = _get(name)
        header, body = parse(skill["path"])
    except (ValueError, OSError) as error:
        return f"Error: {error}"
    files = []
    for folder, subfolders, names in os.walk(skill["folder"]):
        subfolders[:] = [s for s in subfolders if s not in SKIP]
        for file in names:
            if file != "SKILL.md":
                files.append(os.path.relpath(os.path.join(folder, file), skill["folder"]))
        if len(files) > 50:
            break
    face.tool("use_skill")
    log.info("Skill used: %s", skill["name"])
    listing = ("\nIts other files (read with read_skill_file when the instructions "
               "say to):\n" + "\n".join(f"- {f}" for f in sorted(files)[:50])) if files else ""
    return (f'<skill_content name="{skill["name"]}">\n{body}\n</skill_content>\n'
            f"Skill folder: {skill['folder']} (relative paths in the instructions "
            f"are inside it).{listing}")


def read_skill_file(name, path):
    """A file from inside a skill's folder (never outside it)."""
    try:
        skill = _get(name)
    except ValueError as error:
        return f"Error: {error}"
    root = os.path.realpath(skill["folder"])
    target = os.path.realpath(os.path.join(root, str(path)))
    if os.path.commonpath([root, target]) != root:
        return "Error: that file isn't inside the skill's folder."
    if not os.path.isfile(target):
        return f"Error: the skill has no file '{path}'."
    with open(target, encoding="utf-8", errors="replace") as f:
        text = f.read(MAX_FILE_CHARS + 1)
    if len(text) > MAX_FILE_CHARS:
        text = text[:MAX_FILE_CHARS] + "\n[... the rest of the file is cut off]"
    return text


def list_skills():
    found = discover()
    if not found:
        return (f"No skills installed. Put skill folders (each with a SKILL.md) in "
                f"{own_folder()}, or ask me to install one.")
    return "Skills:\n" + "\n".join(f"- {s['name']}: {s['description'][:200]}"
                                   for s in found.values())


def install_skill(path):
    """Install a skill into JARVIS's skills folder, after asking the user: from
    this PC (its folder, or a .zip of it) or from GitHub (see GITHUB SKILLS)."""
    source = str(path).strip().strip('"')
    if _github_source(source):
        return install_from_github(source)
    return _install_local(source)


def _install_local(path, origin=None):
    """Copy a skill folder (or .zip) from this PC. origin = where it was
    downloaded from, for the question and the log."""
    path = os.path.expandvars(os.path.expanduser(str(path).strip().strip('"')))
    if not os.path.exists(path):
        return f"Error: there's nothing at {path}."
    unpacked = None
    try:
        if zipfile.is_zipfile(path):
            unpacked = tempfile.mkdtemp(prefix="jarvis_skill_")
            with zipfile.ZipFile(path) as z:
                for member in z.namelist():         # refuse paths that escape the folder
                    target = os.path.realpath(os.path.join(unpacked, member))
                    if os.path.commonpath([os.path.realpath(unpacked), target]) != \
                            os.path.realpath(unpacked):
                        return "Error: that zip has unsafe file paths, so I didn't install it."
                z.extractall(unpacked)
            source = unpacked
        else:
            source = path if os.path.isdir(path) else os.path.dirname(path)
        skill_files = list(_skill_files(source))
        if not skill_files:
            return "Error: there's no SKILL.md in it, so it isn't a skill."
        if len(skill_files) > 1:
            return ("Error: that holds several skills; install them one folder at a time: "
                    + ", ".join(os.path.dirname(f) for f in skill_files[:5]))
        folder = os.path.dirname(skill_files[0])
        try:
            header, _ = parse(skill_files[0])
        except ValueError as error:
            return f"Error: that skill can't be used: {error}."
        name = str(header.get("name") or os.path.basename(folder)).strip()
        if not NAME_RULE.match(name) or len(name) > 64:
            name = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:64] or "skill"
        target = os.path.join(own_folder(), name)
        replacing = os.path.exists(target)
        scripts = [f for _, _, files in os.walk(folder) for f in files
                   if f.lower().endswith(SCRIPT_TYPES)]
        question = (f"Install the skill '{name}'"
                    + (f" from {origin}" if origin else "")
                    + f"? It says: {header['description'][:200]}"
                    + (f" It includes {len(scripts)} script file"
                       f"{'s' if len(scripts) != 1 else ''}, which would still need your "
                       "OK to run." if scripts else "")
                    + (" It replaces the one you have with that name." if replacing else ""))
        if confirm is None or not confirm(question):
            return "Not installed: the user said no."
        if replacing:
            shutil.rmtree(target)
        shutil.copytree(folder, target, ignore=shutil.ignore_patterns(*SKIP))
        log.info("Skill installed: %s (from %s)", name, origin or path)
        return (f"Installed the skill '{name}'. It's available now: call use_skill "
                f"with '{name}' when a request matches it.")
    finally:
        if unpacked:
            shutil.rmtree(unpacked, ignore_errors=True)


# ==========================================
# GITHUB SKILLS (download one skill folder, then install it as above)
# ==========================================
# Accepted forms:
#   hermes:arxiv                         a skill from Nous Research's Hermes Agent
#                                        (~180 skills; find_skills searches them)
#   openclaw:<owner>/<skill>             a community skill from openclaw/skills
#   owner/repo/path/to/skill             any GitHub repository
#   https://github.com/owner/repo/tree/<branch>/path/to/skill
# The files are downloaded to a temporary folder (never run), the user is asked
# as usual, and only then copied into the skills folder.

SOURCES = {"hermes": ("NousResearch", "hermes-agent", "skills"),
           "openclaw": ("openclaw", "skills", "skills")}
SCRIPT_TYPES = (".py", ".ps1", ".sh", ".bat", ".cmd", ".js", ".mjs", ".ts", ".exe", ".vbs")
MAX_DOWNLOAD_FILES = 60
MAX_DOWNLOAD_BYTES = 3_000_000
GITHUB_API = "https://api.github.com/repos/{owner}/{repo}"
_SAFE_PART = re.compile(r"^[A-Za-z0-9._-]+$")


def _github_source(text):
    """(owner, repo, ref, path) for a GitHub skill source, or None if it isn't one
    (a path on this PC). ref None = the repository's main branch."""
    text = str(text).strip().strip('"').rstrip("/")
    prefix, _, rest = text.partition(":")
    prefix = prefix.lower()
    if prefix in SOURCES and rest and "\\" not in rest:
        owner, repo, base = SOURCES[prefix]
        rest = rest.strip("/")
        if prefix == "hermes" and "/" not in rest:
            return owner, repo, None, "?" + rest     # just a name: looked up later
        return owner, repo, None, f"{base}/{rest}"
    match = re.match(r"^https?://github\.com/([^/]+)/([^/]+)(?:/tree/([^/]+))?/?(.*)$", text)
    if match:
        owner, repo, ref, path = match.groups()
        return owner, repo.removesuffix(".git"), ref, path
    if re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(/[A-Za-z0-9_./-]+)?$", text) \
            and not os.path.exists(os.path.expanduser(text)) and ":" not in text:
        owner, repo, *path = text.split("/")
        return owner, repo, None, "/".join(path)
    return None


def _http_json(url):
    import requests
    response = requests.get(url, timeout=20, headers={"Accept": "application/vnd.github+json"})
    if response.status_code == 404:
        raise ValueError("GitHub has nothing at that address")
    if response.status_code == 403:
        raise ValueError("GitHub's limit for downloads without an account is reached; "
                         "try again in an hour")
    response.raise_for_status()
    return response.json()


def _hermes_skills():
    """{skill name: path} of every Hermes Agent skill (one GitHub request)."""
    owner, repo, base = SOURCES["hermes"]
    tree = _http_json(GITHUB_API.format(owner=owner, repo=repo)
                      + "/git/trees/HEAD?recursive=1").get("tree", [])
    found = {}
    for item in tree:
        path = item.get("path", "")
        if path.startswith(base + "/") and path.endswith("/SKILL.md"):
            folder = path.rsplit("/", 1)[0]
            found.setdefault(folder.rsplit("/", 1)[-1], folder)
    return found


def _download(owner, repo, ref, path, into):
    """Copy one GitHub folder (and its subfolders) into the folder `into`."""
    import requests
    api = GITHUB_API.format(owner=owner, repo=repo) + "/contents/{path}"
    pending, files, size = [(path, into)], 0, 0
    while pending:
        folder, local = pending.pop()
        url = api.format(path=quote(folder, safe="/")) + (f"?ref={quote(ref)}" if ref else "")
        listing = _http_json(url)
        if isinstance(listing, dict):          # a single file was given
            listing = [listing]
        for item in listing:
            name = item.get("name", "")
            if not _SAFE_PART.match(name) or name in SKIP:
                continue                       # odd names never reach the disk
            target = os.path.join(local, name)
            if item.get("type") == "dir":
                os.makedirs(target, exist_ok=True)
                pending.append((item["path"], target))
            elif item.get("type") == "file" and item.get("download_url"):
                files += 1
                size += item.get("size", 0)
                if files > MAX_DOWNLOAD_FILES or size > MAX_DOWNLOAD_BYTES:
                    raise ValueError("that skill is too big to download "
                                     f"(over {MAX_DOWNLOAD_FILES} files or 3 MB)")
                data = requests.get(item["download_url"], timeout=30)
                data.raise_for_status()
                with open(target, "wb") as f:
                    f.write(data.content)


def install_from_github(source):
    """Download a skill from GitHub and install it (asking the user first)."""
    found = _github_source(source)
    if not found:
        return f"Error: '{source}' isn't a GitHub skill address."
    owner, repo, ref, path = found
    workspace = tempfile.mkdtemp(prefix="jarvis_skill_download_")
    try:
        if path.startswith("?"):               # hermes:<name>: look up its folder
            name = path[1:]
            known = _hermes_skills()
            if name not in known:
                close = [k for k in known if name.lower() in k.lower()][:8]
                return (f"Error: Hermes has no skill called '{name}'."
                        + (f" Similar: {', '.join(close)}." if close else
                           " Use find_skills to search them."))
            path = known[name]
        if not path:
            return ("Error: give the folder of one skill inside the repository, e.g. "
                    "owner/repo/skills/my-skill.")
        if any(part in ("..", ".") for part in path.split("/")):
            return "Error: that skill address isn't valid."
        folder_name = path.rstrip("/").rsplit("/", 1)[-1]
        local = os.path.join(workspace, folder_name if _SAFE_PART.match(folder_name)
                             else "skill")
        os.makedirs(local, exist_ok=True)
        _download(owner, repo, ref, path, local)
        return _install_local(local, origin=f"github.com/{owner}/{repo}/{path}")
    except Exception as error:
        log.warning("Skill download from GitHub failed (%s): %s", source, error)
        return f"Error: couldn't download that skill: {error}."
    finally:
        shutil.rmtree(workspace, ignore_errors=True)


def find_skills(query=""):
    """Search the Hermes Agent skill collection by name and folder (category)."""
    try:
        known = _hermes_skills()
    except Exception as error:
        return f"Error: couldn't reach GitHub to search skills: {error}."
    words = [w for w in re.findall(r"[a-z0-9]+", str(query).lower()) if len(w) > 1]
    hits = sorted(name for name, folder in known.items()
                  if not words or any(w in folder.lower() for w in words))
    if not hits:
        return (f"No Hermes skill matches '{query}'. Community skills are also at "
                "clawhub.ai; install one with openclaw:<owner>/<skill>.")
    lines = [f"- hermes:{name} ({known[name].split('/')[1]})" for name in hits[:40]]
    more = f"\n...and {len(hits) - 40} more" if len(hits) > 40 else ""
    return ("Skills you could install (with install_skill, e.g. 'hermes:arxiv'):\n"
            + "\n".join(lines) + more)


def open_skills_folder():
    os.makedirs(own_folder(), exist_ok=True)
    os.startfile(own_folder())
    return f"Opened the skills folder ({own_folder()})."


FUNCTIONS = {"use_skill": use_skill, "read_skill_file": read_skill_file,
             "list_skills": list_skills, "install_skill": install_skill,
             "find_skills": find_skills, "open_skills_folder": open_skills_folder}


def _tool(name, description, properties=None, required=()):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties or {},
                       "required": list(required)}}}


TOOLS = [
    _tool("use_skill", "Load one of your skills' full instructions (the SKILLS list "
          "in your instructions). Call it before a task that matches a skill, then "
          "follow what it says.",
          {"name": {"type": "string", "description": "The skill's name"}}, ["name"]),
    _tool("read_skill_file", "Read a file from inside a skill's folder (e.g. "
          "references/GUIDE.md) when that skill's instructions say to.",
          {"name": {"type": "string", "description": "The skill's name"},
           "path": {"type": "string", "description": "The file, relative to the skill's folder"}},
          ["name", "path"]),
    _tool("list_skills", "List the skills you have installed."),
    _tool("install_skill", "Install a skill: from this PC (a folder with a SKILL.md, or "
          "a .zip of one) or from GitHub ('hermes:arxiv' from the Hermes Agent collection, "
          "'openclaw:<owner>/<skill>' from the OpenClaw community, 'owner/repo/path' or "
          "a github.com link to the skill's folder). Asks the user first.",
          {"path": {"type": "string", "description": "The folder, .zip file or GitHub "
                    "source"}}, ["path"]),
    _tool("find_skills", "Search the Hermes Agent skill collection on GitHub (~180 "
          "skills: research, productivity, media, coding...) for one to install.",
          {"query": {"type": "string", "description": "Words to look for, e.g. 'arxiv' "
                     "or 'research'; empty lists them all"}}),
    _tool("open_skills_folder", "Open the folder where your skills are kept, so the "
          "user can add or remove skills by hand."),
]
