"""Agent Skills (agentskills.io): finding, reading and installing skills."""

import os
import zipfile

import pytest

from jarvis import profile, skills


def make_skill(root, name, description="Makes tea. Use when the user wants tea.",
               body="1. Boil water.\n2. See references/STEEP.md.", header=None):
    folder = root / name
    (folder / "references").mkdir(parents=True)
    head = header if header is not None else f"name: {name}\ndescription: {description}"
    (folder / "SKILL.md").write_text(f"---\n{head}\n---\n{body}\n", encoding="utf-8")
    (folder / "references" / "STEEP.md").write_text("Steep for 4 minutes.", encoding="utf-8")
    return folder


@pytest.fixture
def places(tmp_path, monkeypatch):
    monkeypatch.setattr(profile, "DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(skills, "SHARED_FOLDER", str(tmp_path / "shared"))
    monkeypatch.setattr(skills, "CLAUDE_CODE_FOLDER", str(tmp_path / "no-claude-code"))
    monkeypatch.setattr(skills, "ENABLED", True)
    return tmp_path / "data" / "skills", tmp_path / "shared"


def test_no_skills_no_catalog(places):
    assert skills.discover() == {} and skills.catalog() == ""
    assert "No skills installed" in skills.list_skills()


def test_finds_skills_and_lists_them_in_his_instructions(places):
    own, shared = places
    make_skill(own, "make-tea")
    make_skill(shared, "plan-trip",
               description="Plans trips: flights, hotels")          # unquoted colon
    (shared / "broken").mkdir(parents=True)
    (shared / "broken" / "SKILL.md").write_text("no header here")
    found = skills.discover()
    assert set(found) == {"make-tea", "plan-trip"}                  # broken one skipped
    assert found["plan-trip"]["description"] == "Plans trips: flights, hotels"
    text = skills.catalog()
    assert "use_skill" in text and "- make-tea: Makes tea." in text


def test_his_own_folder_wins_a_name_clash(places):
    own, shared = places
    make_skill(shared, "make-tea", description="Old tea.")
    make_skill(own, "make-tea", description="New tea.")
    assert skills.discover()["make-tea"]["description"] == "New tea."


def test_using_a_skill_and_its_files(places):
    own, _ = places
    folder = make_skill(own, "make-tea")
    text = skills.use_skill("make-tea")
    assert '<skill_content name="make-tea">' in text and "Boil water" in text
    assert str(folder) in text and os.path.join("references", "STEEP.md") in text
    assert skills.read_skill_file("make-tea", "references/STEEP.md") == "Steep for 4 minutes."
    assert "isn't inside" in skills.read_skill_file("make-tea", "../../secret.txt")
    assert "no skill called" in skills.use_skill("make-coffee")


def test_turned_off(places, monkeypatch):
    make_skill(places[0], "make-tea")
    monkeypatch.setattr(skills, "ENABLED", False)
    assert skills.catalog() == ""


def test_installing_asks_first(places, tmp_path, monkeypatch):
    downloads = tmp_path / "Downloads"
    make_skill(downloads, "make-tea")
    asked = []
    monkeypatch.setattr(skills, "confirm", lambda q: asked.append(q) or False)
    assert "Not installed" in skills.install_skill(str(downloads / "make-tea"))
    assert "make-tea" in asked[0] and skills.discover() == {}
    monkeypatch.setattr(skills, "confirm", lambda q: True)
    assert "Installed the skill 'make-tea'" in skills.install_skill(str(downloads / "make-tea"))
    assert "make-tea" in skills.discover()


def test_installing_from_a_zip(places, tmp_path, monkeypatch):
    monkeypatch.setattr(skills, "confirm", lambda q: True)
    folder = make_skill(tmp_path / "src", "make-tea")
    archive = tmp_path / "make-tea.zip"
    with zipfile.ZipFile(archive, "w") as z:
        for file in folder.rglob("*"):
            z.write(file, file.relative_to(folder.parent))
    assert "Installed" in skills.install_skill(str(archive))
    assert skills.read_skill_file("make-tea", "references/STEEP.md") == "Steep for 4 minutes."


def test_refuses_unsafe_zips_and_non_skills(places, tmp_path, monkeypatch):
    monkeypatch.setattr(skills, "confirm", lambda q: True)
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("../../evil/SKILL.md", "---\nname: evil\ndescription: x\n---\n")
    assert "unsafe" in skills.install_skill(str(bad))
    (tmp_path / "empty").mkdir()
    assert "isn't a skill" in skills.install_skill(str(tmp_path / "empty"))


def test_both_brains_get_the_skill_tools(tmp_path, monkeypatch):
    import main
    from jarvis import tools
    monkeypatch.setattr(main.settings, "SETTINGS_FILE", str(tmp_path / "settings.json"))
    names = {t["function"]["name"] for t in tools.TOOLS}
    assert {"use_skill", "read_skill_file", "install_skill", "list_skills"} <= names
    assert tools.FUNCTIONS["use_skill"] is skills.use_skill
    assert main.settings.change_setting("skills", "on").startswith("Setting changed")


def test_claude_code_skills_and_short_lists(places, tmp_path, monkeypatch):
    claude_code = tmp_path / "claude_skills"
    make_skill(claude_code, "code-review",
               description="Conducts multi-axis code review. Use before merging any change. "
                           "Use when reviewing code written by yourself or another agent.")
    make_skill(claude_code / "synced", "app-browser")          # the Claude app's own: skipped
    monkeypatch.setattr(skills, "CLAUDE_CODE_FOLDER", str(claude_code))
    monkeypatch.setattr(skills, "USE_CLAUDE_CODE_SKILLS", True)
    assert set(skills.discover()) == {"code-review"}
    assert "- code-review: Conducts multi-axis code review.\n" in skills.catalog() + "\n"
    assert "Use before merging" not in skills.catalog()           # summary only
    assert "Skills: code-review." in skills.catalog(compact=True)
    monkeypatch.setattr(skills, "USE_CLAUDE_CODE_SKILLS", False)
    assert skills.discover() == {}


def test_github_sources_are_recognised(tmp_path):
    assert skills._github_source("hermes:arxiv") == ("NousResearch", "hermes-agent", None,
                                                     "?arxiv")
    assert skills._github_source("openclaw:bob/weather")[3] == "skills/bob/weather"
    assert skills._github_source(
        "https://github.com/me/tools/tree/dev/skills/tea") == ("me", "tools", "dev",
                                                               "skills/tea")
    assert skills._github_source("me/tools/skills/tea") == ("me", "tools", None, "skills/tea")
    assert skills._github_source(str(tmp_path)) is None              # a folder on this PC
    assert skills._github_source(r"C:\Users\me\Downloads\tea.zip") is None


def test_install_from_github_downloads_then_asks(places, monkeypatch):
    own, _ = places
    asked = []
    monkeypatch.setattr(skills, "confirm", lambda q: asked.append(q) or True)

    def fake_download(owner, repo, ref, path, into):
        import pathlib
        folder = pathlib.Path(into)
        (folder / "SKILL.md").write_text("---\nname: arxiv\ndescription: Finds papers on "
                                         "arXiv.\n---\nSearch arxiv.org.", encoding="utf-8")
        (folder / "search.py").write_text("print('hi')", encoding="utf-8")
    monkeypatch.setattr(skills, "_hermes_skills", lambda: {"arxiv": "skills/research/arxiv"})
    monkeypatch.setattr(skills, "_download", fake_download)
    result = skills.install_skill("hermes:arxiv")
    assert result.startswith("Installed") and (own / "arxiv" / "SKILL.md").exists()
    assert "github.com/NousResearch/hermes-agent" in asked[0] and "1 script file" in asked[0]
    assert "Similar: arxiv" in skills.install_skill("hermes:arx")
    assert skills.install_skill("hermes:nothing-like-it").startswith("Error")


def test_github_path_tricks_are_refused(places):
    assert skills.install_from_github("me/tools/../../evil").startswith("Error")
