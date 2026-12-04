"""The release build leaves out private/dev files and keeps everything needed."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "packaging"))
import build_release  # noqa: E402


def test_release_has_what_it_needs_and_nothing_private():
    files = build_release.wanted(build_release.tracked_files())
    assert build_release.missing(files) == []
    assert not any(f.startswith(("tests/", ".github/", "packaging/")) for f in files)
    assert not any(f.endswith((".db", ".onnx", ".bin")) or f == "settings.json" for f in files)


def test_installer_script_matches_install_script():
    root = build_release.ROOT
    iss = open(os.path.join(root, "packaging", "jarvis.iss"), encoding="utf-8").read()
    ps1 = open(os.path.join(root, "install.ps1"), encoding="utf-8").read()
    assert "-NoShortcuts" in iss and "$NoShortcuts" in ps1
