"""
Builds the folder (and zip) that the Windows installer wraps.

    python packaging/build_release.py            # -> packaging/dist/JARVIS-<version>/ and .zip

It copies only the files git tracks for the app itself (code, UI, icon, the
install script), so private data, engines, the .venv and tests never end up in a
release. It runs on any computer, so the same step works on the build server.

    --check-tag v0.3.0   stop unless the tag matches jarvis/__init__.py's version
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(ROOT, "packaging", "dist")

# Not part of the app people install
LEFT_OUT = ("tests/", "packaging/", ".github/", "docs/", "extras/session_learner.py",
            "extras/compare_kokoro.py", "extras/mic_test.py", "requirements-dev.txt",
            "pytest.ini", "CLAUDE.md", ".gitignore")
# Must always be there, or the install would be broken
MUST_HAVE = ("app.py", "main.py", "requirements.txt", "install.ps1", "app/jarvis.ico",
             "app/ui/", "jarvis/__init__.py", "kokoro/kokoro_server.py",
             "whisper/whisper_server.py", "mobile/ui/", "orb/")


def version():
    text = open(os.path.join(ROOT, "jarvis", "__init__.py"), encoding="utf-8").read()
    return re.search(r'__version__\s*=\s*"([^"]+)"', text).group(1)


def tracked_files():
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, check=True,
                         capture_output=True, text=True).stdout
    return [f for f in out.split("\0") if f]


def wanted(files):
    return [f for f in files if not f.startswith(LEFT_OUT) and f not in LEFT_OUT]


def missing(files):
    return [m for m in MUST_HAVE if not any(f == m or f.startswith(m) for f in files)]


def build():
    files = wanted(tracked_files())
    lost = missing(files)
    if lost:
        raise SystemExit("The release would be missing: " + ", ".join(lost))
    name = f"JARVIS-{version()}"
    folder = os.path.join(DIST, name)
    shutil.rmtree(folder, ignore_errors=True)
    for f in files:
        target = os.path.join(folder, *f.split("/"))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copy2(os.path.join(ROOT, f), target)
    archive = folder + ".zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            z.write(os.path.join(folder, *f.split("/")), f"{name}/{f}")
    return folder, archive


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check-tag", help="e.g. v0.3.0; must match the version in the code")
    args = parser.parse_args()
    if args.check_tag and args.check_tag.lstrip("v") != version():
        sys.exit(f"Tag {args.check_tag} doesn't match the code's version {version()}.")
    folder, archive = build()
    print(folder)
    print(archive)
