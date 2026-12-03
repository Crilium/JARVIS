"""Updates from GitHub releases: version checks, safe unpacking, and that
nothing personal or heavy is ever overwritten. No internet: GitHub is faked."""

import io
import os
import zipfile

import pytest

from jarvis import updater


def release_zip(files, top="Crilium-JARVIS-abc123"):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        for name, content in files.items():
            z.writestr(f"{top}/{name}" if top else name, content)
    return data.getvalue()


@pytest.fixture
def folder(tmp_path, monkeypatch):
    code = tmp_path / "jarvis_folder"
    code.mkdir()
    monkeypatch.setattr(updater, "CODE_DIR", str(code))
    monkeypatch.setattr(updater, "BACKUP_DIR", str(tmp_path / "backup"))
    return code


def fake_download(monkeypatch, files, **kwargs):
    monkeypatch.setattr(updater, "_download", lambda url: release_zip(files, **kwargs))


def test_version_numbers():
    assert updater.version_tuple("v1.2.3") == (1, 2, 3)
    assert updater.version_tuple("0.2") == (0, 2, 0)
    assert updater.version_tuple("nightly") is None
    assert updater.version_tuple("1.2-beta") is None
    assert updater.version_tuple("v0.10.0") > updater.version_tuple("v0.9.0")   # numbers, not text


class Reply:
    def __init__(self, status=200, body=None):
        self.status_code, self._body = status, body or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError("bad")

    def json(self):
        return self._body


def test_check_finds_a_newer_release(monkeypatch):
    monkeypatch.setattr(updater, "__version__", "0.1.0")
    monkeypatch.setattr(updater.requests, "get", lambda *a, **k: Reply(body={
        "tag_name": "v0.2.0", "body": "New things", "zipball_url":
        "https://api.github.com/repos/Crilium/JARVIS/zipball/v0.2.0"}))
    found = updater.check()
    assert found["available"] and found["latest"] == "0.2.0" and found["notes"] == "New things"


def test_check_ignores_same_old_draft_and_prerelease(monkeypatch):
    monkeypatch.setattr(updater, "__version__", "0.2.0")
    for extra in ({"tag_name": "v0.2.0"}, {"tag_name": "v0.1.0"},
                  {"tag_name": "v0.3.0", "prerelease": True},
                  {"tag_name": "v0.3.0", "draft": True}, {"tag_name": "latest"}):
        monkeypatch.setattr(updater.requests, "get", lambda *a, extra=extra, **k: Reply(body=extra))
        assert updater.check()["available"] is False


def test_check_survives_no_internet_and_no_release(monkeypatch):
    def offline(*a, **k):
        raise OSError("no network")
    monkeypatch.setattr(updater.requests, "get", offline)
    assert updater.check()["available"] is False
    monkeypatch.setattr(updater.requests, "get", lambda *a, **k: Reply(status=404))
    assert "No release" in updater.check()["why"]


def test_only_this_repositorys_github_downloads_are_used():
    good = "https://api.github.com/repos/Crilium/JARVIS/zipball/v1.0.0"
    assert updater._safe_url(good)
    for bad in ("http://api.github.com/repos/Crilium/JARVIS/zipball/v1",      # not https
                "https://evil.example/repos/Crilium/JARVIS/zipball/v1",       # other site
                "https://api.github.com/repos/someone/else/zipball/v1",       # other repo
                "https://api.github.com.evil.example/repos/Crilium/JARVIS/x"):
        assert not updater._safe_url(bad)


def test_install_replaces_code_adds_files_and_keeps_a_backup(folder, monkeypatch):
    (folder / "main.py").write_text("old")
    (folder / "same.py").write_text("same")
    fake_download(monkeypatch, {"main.py": "new", "same.py": "same", "jarvis/new.py": "x"})
    assert updater.install("u", "0.2.0") == 2          # unchanged file isn't counted
    assert (folder / "main.py").read_text() == "new"
    assert (folder / "jarvis" / "new.py").read_text() == "x"
    saved = [os.path.join(r, f) for r, _, fs in os.walk(updater.BACKUP_DIR) for f in fs]
    assert len(saved) == 1 and open(saved[0]).read() == "old"
    assert not list(folder.rglob("*.new"))


def test_install_never_touches_engines_or_the_venv(folder, monkeypatch):
    (folder / "kokoro").mkdir()
    (folder / "kokoro" / "kokoro-v1.0.onnx").write_text("big model")
    fake_download(monkeypatch, {"kokoro/kokoro-v1.0.onnx": "x", ".venv/lib.py": "x",
                                "kokoro/env/python.py": "x", ".git/config": "x",
                                "kokoro/kokoro_server.py": "ok"})
    updater.install("u", "0.2.0")
    assert (folder / "kokoro" / "kokoro-v1.0.onnx").read_text() == "big model"
    assert not (folder / ".venv").exists() and not (folder / "kokoro" / "env").exists()
    assert not (folder / ".git").exists()
    assert (folder / "kokoro" / "kokoro_server.py").read_text() == "ok"


@pytest.mark.parametrize("name", ["../evil.py", "a/../../evil.py", "C:/evil.py", "/evil.py"])
def test_unsafe_file_names_are_refused_before_anything_changes(folder, monkeypatch, name):
    (folder / "main.py").write_text("old")
    fake_download(monkeypatch, {"main.py": "new", name: "x"})
    with pytest.raises(RuntimeError):
        updater.install("u", "0.2.0")
    assert (folder / "main.py").read_text() == "old"


def test_a_zip_that_isnt_a_github_release_is_refused(folder, monkeypatch):
    fake_download(monkeypatch, {"main.py": "new"}, top="")      # no single top folder
    with pytest.raises(RuntimeError):
        updater.install("u", "0.2.0")


def test_a_git_checkout_is_never_overwritten(folder, monkeypatch):
    (folder / ".git").mkdir()
    (folder / "main.py").write_text("mine")
    fake_download(monkeypatch, {"main.py": "new"})
    with pytest.raises(RuntimeError, match="git"):
        updater.install("u", "0.2.0")
    assert (folder / "main.py").read_text() == "mine"


def test_failed_library_install_changes_nothing(folder, monkeypatch):
    (folder / "main.py").write_text("old")
    (folder / "requirements.txt").write_text("requests==1\n")
    fake_download(monkeypatch, {"main.py": "new", "requirements.txt": "requests==2\n"})

    class Done:
        returncode, stderr = 1, "boom"
    monkeypatch.setattr(updater.subprocess, "run", lambda *a, **k: Done())
    with pytest.raises(RuntimeError, match="libraries"):
        updater.install("u", "0.2.0")
    assert (folder / "main.py").read_text() == "old"


def test_libraries_are_only_installed_when_they_changed(folder, monkeypatch):
    (folder / "requirements.txt").write_text("requests==1\n")
    fake_download(monkeypatch, {"requirements.txt": "requests==1\n", "main.py": "x"})
    monkeypatch.setattr(updater.subprocess, "run",
                        lambda *a, **k: pytest.fail("pip should not run"))
    updater.install("u", "0.2.0")


def test_the_brain_cannot_start_an_update():
    """Updating downloads and runs new code, so only the user's own words or the
    Update button may start it: there is no AI tool for it."""
    import main
    names = {t["function"]["name"] for t in main.tools.TOOLS}
    assert not any("update" in name for name in names)
    assert not any("update" in name for name in main.tools.FUNCTIONS)
