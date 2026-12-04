"""
Updates for JARVIS: finds a newer release on GitHub and installs it.

How it works, in plain terms:
  * You publish a release on GitHub (a tag like v0.2.0). JARVIS asks GitHub for
    the latest one, and compares its number with his own (jarvis/__init__.py).
  * Nothing is installed until the user says yes (the Update button, or "yes" to
    his question). Then he downloads that release's code, checks it, installs any
    new libraries it needs, copies the new files over the old ones (keeping a copy
    of what was replaced) and restarts.
  * Personal data (settings, memory, keys) lives outside the code folder, so an
    update never touches it. Big downloaded engines (the .venv, voice models) are
    never overwritten either.
  * If JARVIS runs from a git checkout (a developer's copy), he never overwrites
    it: use `git pull` there.

Only releases of the one repository named in REPO are ever used, only over https.
"""

import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

import requests

from . import __version__, profile
from .log import log

REPO = "Crilium/JARVIS"
RELEASE_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
DOWNLOAD_HOSTS = ("api.github.com", "codeload.github.com")   # where a release's code may come from
MAX_DOWNLOAD = 150 * 1024 * 1024          # a release bigger than this is refused
MAX_FILES = 5000
CODE_DIR = profile.CODE_DIR
BACKUP_DIR = profile.data_file("update_backup")

# Never replaced or added by an update (top-level folders / names, and engine files)
KEEP_FOLDERS = {".venv", "venv", ".git", "__pycache__", "speaker", "kokoro/env", "whisper/models"}
KEEP_SUFFIXES = (".onnx", ".bin", ".pt", ".gguf", ".safetensors", ".pyc")

ENABLED = True            # check for a new release when JARVIS starts (setting)
_last = {}                # the answer of the latest check


def version_tuple(text):
    """'v1.2.3' -> (1, 2, 3). Anything that isn't a plain number version -> None
    (so a release called 'nightly' or '1.2-beta' is never offered)."""
    match = re.fullmatch(r"v?(\d+)\.(\d+)(?:\.(\d+))?", str(text).strip())
    return tuple(int(part or 0) for part in match.groups()) if match else None


def is_git_checkout():
    return os.path.exists(os.path.join(CODE_DIR, ".git"))


def check():
    """Ask GitHub for the latest release. Returns {"current", "latest", "available",
    "notes", "zip_url", "why"}. Never raises: if it can't tell, "available" is False
    and "why" says so. (Nothing about the user is sent: it's a plain public request.)"""
    result = {"current": __version__, "latest": None, "available": False,
              "notes": "", "zip_url": "", "why": "", "git": is_git_checkout()}
    try:
        reply = requests.get(RELEASE_URL, timeout=10, headers={
            "Accept": "application/vnd.github+json", "User-Agent": "JARVIS-updater"})
        if reply.status_code == 404:
            result["why"] = "No release has been published yet."
        else:
            reply.raise_for_status()
            release = reply.json()
            latest = version_tuple(release.get("tag_name", ""))
            if release.get("draft") or release.get("prerelease") or latest is None:
                result["why"] = "The newest release isn't a normal version."
            else:
                result["latest"] = ".".join(map(str, latest))
                result["notes"] = str(release.get("body") or "")[:1500]
                result["zip_url"] = str(release.get("zipball_url") or "")
                result["available"] = latest > version_tuple(__version__)
    except Exception as error:
        log.info("Update check failed: %s", error)
        result["why"] = "I couldn't reach GitHub."
    _last.clear()
    _last.update(result)
    return result


def last_check():
    return dict(_last)


def _safe_url(url):
    from urllib.parse import urlparse
    parts = urlparse(url)
    return parts.scheme == "https" and parts.hostname in DOWNLOAD_HOSTS \
        and parts.path.startswith(f"/repos/{REPO}/")


def _download(url):
    """The release's zip, as bytes. Refuses other sites and anything too big."""
    if not _safe_url(url):
        raise RuntimeError("That download isn't from JARVIS's own GitHub page, so I won't use it.")
    with requests.get(url, timeout=30, stream=True,
                      headers={"User-Agent": "JARVIS-updater"}) as reply:
        reply.raise_for_status()
        if not _safe_url(reply.url) and not reply.url.startswith("https://codeload.github.com/"):
            raise RuntimeError("The download was sent somewhere unexpected.")
        data = io.BytesIO()
        for chunk in reply.iter_content(1 << 16):
            data.write(chunk)
            if data.tell() > MAX_DOWNLOAD:
                raise RuntimeError("The update is far bigger than expected, so I stopped.")
    return data.getvalue()


def _protected(relative):
    """True for files an update must leave alone."""
    path = relative.replace("\\", "/")
    if path.lower().endswith(KEEP_SUFFIXES):
        return True
    return any(path == folder or path.startswith(folder + "/") for folder in KEEP_FOLDERS)


def _files_in(zip_bytes):
    """[(path inside the release, zip entry)] for every normal file, checking that
    nothing could land outside the JARVIS folder. GitHub puts everything in one
    top folder; that is removed."""
    archive = zipfile.ZipFile(io.BytesIO(zip_bytes))
    entries = [e for e in archive.infolist() if not e.is_dir()]
    if not entries or len(entries) > MAX_FILES:
        raise RuntimeError("The update has an unexpected number of files.")
    top = {e.filename.split("/")[0] for e in entries}
    if len(top) != 1:
        raise RuntimeError("The update isn't laid out the way GitHub releases are.")
    files = []
    for entry in entries:
        name = entry.filename.split("/", 1)[1] if "/" in entry.filename else ""
        parts = name.replace("\\", "/").split("/")
        if (not name or name.startswith(("/", "\\")) or ".." in parts or ":" in parts[0]
                or os.path.isabs(name)):
            raise RuntimeError(f"The update has an unsafe file name: {entry.filename[:80]}")
        files.append((name, entry))
    return archive, files


def _same_text(a, b):
    """True if two files hold the same text, ignoring Windows vs. Unix line endings
    (a Windows copy of requirements.txt would otherwise always look 'changed')."""
    def clean(data):
        return hashlib.sha256(data.replace(b"\r\n", b"\n")).digest()
    return clean(a) == clean(b)


def _install_requirements(archive, files):
    """If the new version needs different libraries, install them BEFORE touching
    any code, so a failure leaves JARVIS exactly as he was."""
    new = next((e for n, e in files if n == "requirements.txt"), None)
    if new is None:
        return
    wanted = archive.read(new)
    path = os.path.join(CODE_DIR, "requirements.txt")
    if os.path.exists(path) and _same_text(open(path, "rb").read(), wanted):
        return                                    # same libraries as now
    with tempfile.TemporaryDirectory() as folder:
        needs = os.path.join(folder, "requirements.txt")
        with open(needs, "wb") as f:
            f.write(wanted)
        log.info("Update: installing the libraries the new version needs")
        done = subprocess.run([sys.executable, "-m", "pip", "install", "-r", needs],
                              capture_output=True, text=True, timeout=1200,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if done.returncode != 0:
        log.warning("Update: pip failed: %s", done.stderr[-500:])
        raise RuntimeError("I couldn't install the libraries the new version needs, "
                           "so nothing was changed.")


def install(zip_url, version):
    """Download and install a release, keeping a copy of every file it replaces in
    ~/.jarvis/update_backup/<old version>. Returns how many files changed. The
    caller restarts JARVIS afterwards. Raises RuntimeError with a plain message."""
    if is_git_checkout():
        raise RuntimeError("This copy of JARVIS is a git checkout, so I won't overwrite "
                           "it. Run 'git pull' in his folder instead.")
    if version_tuple(version) is None:
        raise RuntimeError("That isn't a normal version number.")
    archive, files = _files_in(_download(zip_url))
    _install_requirements(archive, files)

    backup = os.path.join(BACKUP_DIR, f"{__version__}-{time.strftime('%Y%m%d-%H%M%S')}")
    changed = 0
    for name, entry in files:
        if _protected(name):
            continue
        target = os.path.normpath(os.path.join(CODE_DIR, *name.split("/")))
        if os.path.commonpath([target, CODE_DIR]) != os.path.normpath(CODE_DIR):
            raise RuntimeError("The update tried to write outside JARVIS's folder.")
        data = archive.read(entry)
        if os.path.exists(target):
            with open(target, "rb") as f:
                if f.read() == data:
                    continue                      # unchanged
            kept = os.path.join(backup, *name.split("/"))
            os.makedirs(os.path.dirname(kept), exist_ok=True)
            shutil.copy2(target, kept)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target + ".new", "wb") as f:    # whole file or nothing
            f.write(data)
        os.replace(target + ".new", target)
        changed += 1
    log.info("Update: %d files updated to %s (old ones kept in %s)", changed, version, backup)
    return changed
