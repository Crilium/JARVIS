"""Long-term memory: tags, links, recall, reminders, updates and working memory."""


def _car_memories(m):
    m.remember("The user's name is Sam", "about_user", 5, ["name", "sam"])
    m.remember("The user drives a 2018 Honda Civic", "about_user", 4,
               ["car", "vehicle", "honda", "civic"])
    m.remember("The car insurance renews in March", "other", 3, ["insurance", "renewal"],
               related_to=["Honda Civic"])
    m.remember("The user's mechanic is Dave on Elm Street", "people", 3,
               ["mechanic", "garage", "repair"], related_to=["#2"])


def test_tags_find_memory_by_other_words(fresh_memory):
    _car_memories(fresh_memory)
    result = fresh_memory.recall("my car")
    assert "Honda Civic" in result


def test_word_endings_match(fresh_memory):
    _car_memories(fresh_memory)
    assert "Honda Civic" in fresh_memory.recall("cars")


def test_links_bring_related_memories(fresh_memory):
    _car_memories(fresh_memory)
    result = fresh_memory.recall("honda")
    assert "insurance" in result and "Dave" in result


def test_exact_repeat_is_not_duplicated(fresh_memory):
    _car_memories(fresh_memory)
    result = fresh_memory.remember("The user drives a 2018 Honda Civic.", "about_user", 4,
                                   ["automobile"])
    assert result.startswith("Already remembered")


def test_replaces_updates_and_keeps_links(fresh_memory):
    _car_memories(fresh_memory)
    result = fresh_memory.remember("The car insurance renews in April", "other", 3,
                                   ["insurance"], replaces="insurance renews in March")
    assert "replaces" in result
    recalled = fresh_memory.recall("insurance")
    assert "April" in recalled and "March" not in recalled and "Civic" in recalled


def test_ids_are_never_reused(fresh_memory):
    fresh_memory.remember("First fact about apples", "other", 3, ["apples"])
    fresh_memory.forget(["#1"])
    assert "#2" in fresh_memory.remember("Second fact about pears", "other", 3, ["pears"])


def test_forget_many_at_once(fresh_memory):
    _car_memories(fresh_memory)
    result = fresh_memory.forget(["#3", "#4"])
    assert result.startswith("Forgotten 2")


def test_reminders_follow_links_from_memories_in_mind(fresh_memory):
    _car_memories(fresh_memory)
    in_mind = {1, 2}                       # name and car in mind; mechanic has faded
    note, ids = fresh_memory.reminders("My car's making a grinding noise", in_mind)
    assert "Dave" in note and 4 in ids
    again, _ = fresh_memory.reminders("the car again", in_mind)
    assert again == ""                      # already reminded this conversation


def test_working_memory_respects_budget_and_priority(fresh_memory):
    fresh_memory.remember("The user's name is Sam", "about_user", 5, ["name"])
    for i in range(80):
        fresh_memory.remember(f"Trivial fact number {i} about pebbles", "other", 1,
                              ["pebble"])
    text, ids = fresh_memory.working_memory(char_budget=600)
    assert "name is Sam" in text
    assert len(text) < 1400 and len(ids) < 20
    assert "LONG-TERM MEMORY holds" in text
