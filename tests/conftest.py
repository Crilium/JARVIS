"""
Shared test setup.

Run the quick tests (no internet, microphone or AI needed, a few seconds):
    .venv\\Scripts\\python -m pytest

Also run the live tests (real Claude, Gemma, voice and speech recognition;
a few minutes, uses a little of your Claude plan):
    .venv\\Scripts\\python -m pytest --live

Every test uses a throwaway data folder, so your real settings and memories are
never touched.
"""

import os
import sys
import tempfile

import pytest

# Must happen before any jarvis module is imported: personal files go here
_DATA = tempfile.mkdtemp(prefix="jarvis_tests_")
os.environ["JARVIS_DATA"] = _DATA
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def pytest_addoption(parser):
    parser.addoption("--live", action="store_true",
                     help="also run tests that use the real brains, voice and audio")


def pytest_configure(config):
    config.addinivalue_line("markers", "live: needs Claude/Gemma/voice; run with --live")


def pytest_collection_modifyitems(config, items):
    if config.getoption("--live"):
        return
    skip = pytest.mark.skip(reason="live test: run with --live")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def _no_meaning_search(monkeypatch):
    """Quick tests never call Ollama for memory embeddings (tests that check
    meaning search turn it back on with a fake)."""
    from jarvis import memory
    monkeypatch.setattr(memory, "SEMANTIC", False)


@pytest.fixture
def fresh_memory(tmp_path, monkeypatch):
    """An empty memory database for one test."""
    from jarvis import memory
    monkeypatch.setattr(memory, "DB_FILE", str(tmp_path / "memory.db"))
    monkeypatch.setattr(memory, "OLD_FILE", str(tmp_path / "memory.json"))
    monkeypatch.setattr(memory, "_ready", False)
    yield memory
    monkeypatch.setattr(memory, "_ready", False)
