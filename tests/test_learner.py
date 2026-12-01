"""Background fact extraction (auto_remember) and meaning search in memory."""

import numpy

import main
from jarvis import learner


def test_parse_keeps_good_facts_and_drops_bad_ones():
    text = ('{"facts": [{"fact": "The user\'s sister is called Emma", "category": "people",'
            ' "importance": 5, "tags": ["sister", "emma"]}, {"fact": "hi"}, "junk",'
            ' {"fact": "The user is building a robot arm", "category": "weird"}]}')
    facts = learner.parse(text)
    assert [f["fact"] for f in facts] == ["The user's sister is called Emma",
                                          "The user is building a robot arm"]
    assert facts[0]["importance"] == 4                 # never top importance
    assert facts[1]["category"] == "other"
    assert learner.parse("not json at all") == []
    assert learner.parse('Sure! {"facts": []}') == []


def test_learns_only_from_clean_exchanges(monkeypatch):
    learned = []
    monkeypatch.setattr(learner, "learn_from", lambda user, reply: learned.append(user))
    clean = main.Exposure()
    main.learn_from("My sister Emma is visiting", "[warm] Lovely.", None, clean)
    assert learned == ["My sister Emma is visiting"]

    read_web = main.Exposure()
    read_web.saw("WebFetch")                           # could plant "facts"
    main.learn_from("Summarise that page", "It says...", None, read_web)
    saved = main.Exposure()
    saved.remembered = True                            # the brain already saved one
    main.learn_from("My sister Emma is visiting", "Noted.", None, saved)
    main.learn_from("hmm", "", "ignored", clean)       # not meant for JARVIS
    assert learned == ["My sister Emma is visiting"]


def test_learner_saves_new_facts_and_skips_known_ones(fresh_memory, monkeypatch):
    fresh_memory.remember("The user's sister is called Emma", "people", 3, ["sister"])
    monkeypatch.setattr(learner, "extract", lambda user, reply: [
        {"fact": "The user's sister is called Emma", "category": "people",
         "importance": 3, "tags": []},
        {"fact": "The user works night shifts at the hospital", "category": "about_user",
         "importance": 3, "tags": ["work", "hospital"]}])
    learner._learn("...", "...")
    assert "night shifts" in fresh_memory.recall("work hospital")
    assert fresh_memory.list_memories().startswith("2 memories")


def test_meaning_search_finds_differently_worded_memories(fresh_memory, monkeypatch):
    fresh_memory.remember("The user drives a 2018 Honda Civic", "about_user", 4, [])
    fresh_memory.remember("The user's favourite food is ramen", "preference", 3, [])
    assert "Honda" not in fresh_memory.recall("motor")          # no shared words

    def fake_embed(texts, kind):
        rows = [[1.0, 0.0] if any(w in t.lower() for w in ("honda", "motor")) else
                [0.0, 1.0] for t in texts]
        return numpy.array(rows, dtype=numpy.float32)
    monkeypatch.setattr(fresh_memory, "SEMANTIC", True)
    monkeypatch.setattr(fresh_memory, "_embed", fake_embed)
    result = fresh_memory.recall("motor")
    assert "Honda" in result and "ramen" not in result


def test_meaning_search_unavailable_falls_back_to_words(fresh_memory, monkeypatch):
    fresh_memory.remember("The user drives a 2018 Honda Civic", "about_user", 4, ["car"])
    monkeypatch.setattr(fresh_memory, "SEMANTIC", True)
    monkeypatch.setattr(fresh_memory, "_embed", lambda texts, kind: None)
    assert "Honda" in fresh_memory.recall("my car")
