"""
JARVIS's memory, modelled on a human's.

  WORKING MEMORY (short-term)  always in mind: who you are, your preferences,
      anything very important, and whatever was learned or used recently. It has a
      fixed size, so JARVIS stays quick no matter how much he knows.

  LONG-TERM MEMORY  everything he has ever learned, kept in memory.db (SQLite)
      and searched when needed, in two ways:
      - being REMINDED: before each message, JARVIS searches with your words and
        slips the best matches in for the brain to see;
      - trying to REMEMBER: the brain calls recall() itself ("what was that
        restaurant?") and can try different words.

  ASSOCIATIONS
      - tags: when saving "the user drives a 2018 Honda Civic", the brain also tags
        it car, vehicle, honda, civic, driving... so "my car" finds it;
      - links: related memories point to each other (car <-> insurance renewal <->
        mechanic), so recalling one brings the others along.

  IMPORTANCE AND FADING
      Each memory has an importance from 1 (trivial) to 5 (core, e.g. your name).
      Using a memory refreshes it into working memory; unused, unimportant ones
      fade out of working memory but are never deleted from long-term memory.

Settings with a switch (speaking speed, approvals...) live in settings.json.
"""

import datetime
import difflib
import json
import os
import re
import sqlite3

from . import face, redact  # noqa: E402
from .profile import CODE_DIR, data_file  # noqa: E402

DB_FILE = data_file("memory.db")
OLD_FILE = os.path.join(CODE_DIR, "memory.json")   # very old format: imported once

CATEGORIES = ["about_user", "preference", "people", "projects", "conversation", "other"]
ALWAYS_IN_MIND = ("about_user", "preference")      # who you are + how you like things
RECENT_DAYS = 14             # learned or used this recently = in working memory
WORKING_MEMORY_CHARS = 10000  # Claude's working memory (~2.5k tokens)
REMINDERS_PER_MESSAGE = 5    # long-term memories slipped in with each message

# Words too common to search on
STOPWORDS = set("""
a about above after again all also am an and any are as at be because been before
being below between both but by can could did do does doing down during each few for
from further had has have having he her here hers herself him himself his how i if
in into is it its itself just let me more most my myself no nor not now of off on
once only or other our ours ourselves out over own same she should so some such than
that the their theirs them themselves then there these they this those through to too
under until up very was we were what when where which while who whom why will with
would you your yours yourself yourselves jarvis please thanks thank sir hey okay ok
yes yeah tell know think want need like get got going go say said make made really
something anything thing things one two can't don't i'm it's that's what's you're
could would should shall may might much many well right just still even back time
""".split())


# ==========================================
# DATABASE
# ==========================================

_ready = False


def _db():
    global _ready
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    if not _ready:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS memories (
                id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL, category TEXT,
                tags TEXT DEFAULT '', importance INTEGER DEFAULT 3,
                created TEXT, last_used TEXT, uses INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS links (a INTEGER, b INTEGER, PRIMARY KEY (a, b));
            CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
                text, tags, content='memories', content_rowid='id',
                tokenize='porter unicode61');
            CREATE TRIGGER IF NOT EXISTS m_add AFTER INSERT ON memories BEGIN
                INSERT INTO memories_fts(rowid, text, tags) VALUES (new.id, new.text, new.tags);
            END;
            CREATE TRIGGER IF NOT EXISTS m_del AFTER DELETE ON memories BEGIN
                INSERT INTO memories_fts(memories_fts, rowid, text, tags)
                VALUES ('delete', old.id, old.text, old.tags);
                DELETE FROM links WHERE a = old.id OR b = old.id;
            END;
            CREATE TRIGGER IF NOT EXISTS m_upd AFTER UPDATE OF text, tags ON memories BEGIN
                INSERT INTO memories_fts(memories_fts, rowid, text, tags)
                VALUES ('delete', old.id, old.text, old.tags);
                INSERT INTO memories_fts(rowid, text, tags) VALUES (new.id, new.text, new.tags);
            END;
        """)
        _ready = True
        _import_old(conn)
    return conn


def _import_old(conn):
    """Bring memories over from the old memory.json, once."""
    if not os.path.exists(OLD_FILE):
        return
    try:
        with open(OLD_FILE, encoding="utf-8") as f:
            items = json.load(f)
    except (OSError, ValueError):
        return
    with conn:
        for m in items:
            if isinstance(m, dict) and m.get("text"):
                category = m.get("category", "other")
                conn.execute(
                    "INSERT INTO memories (text, category, importance, created, last_used) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (m["text"], category, 5 if category in ALWAYS_IN_MIND else 3,
                     m.get("saved", _now()), m.get("saved", _now())))
    os.replace(OLD_FILE, OLD_FILE + ".imported")


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")


def _words(text):
    """Searchable words: lower case, no common words."""
    text = re.sub(r"'s\b", "", str(text).lower())        # car's -> car
    return [w for w in re.findall(r"[a-z0-9]+", text)
            if w not in STOPWORDS and (len(w) >= 3 or w.isdigit())]


def _search(conn, text, limit, exclude=(), semantic=False):
    """The best matching memories. By words (FTS5), and with semantic=True also by
    meaning (see MEANING SEARCH below), when that's available."""
    words = list(dict.fromkeys(_words(text)))[:30]
    rows = []
    if words:
        query = " OR ".join('"' + w.replace('"', "") + '"' for w in words)
        rows = conn.execute(
            "SELECT m.*, bm25(memories_fts, 1.0, 1.5) AS score FROM memories_fts "
            "JOIN memories m ON m.id = memories_fts.rowid WHERE memories_fts MATCH ? "
            "ORDER BY score LIMIT ?", (query, limit + len(exclude))).fetchall()
    if semantic:
        rows = _blend(rows, _by_meaning(conn, text, limit + len(exclude)))
    return [r for r in rows if r["id"] not in exclude][:limit]


# ==========================================
# MEANING SEARCH (optional: needs an embedding model in Ollama)
# ==========================================
# Word search misses memories phrased differently ("my motor" vs "the user drives
# a Honda Civic" with no "car" tag). If Ollama has EMBED_MODEL installed
# (ollama pull nomic-embed-text, ~270 MB), each memory is also turned into a list
# of numbers describing its meaning (an "embedding", kept in memory.db), and
# recall and reminders also find memories close in meaning. The two rankings are
# merged (reciprocal rank fusion). Without the model, or with the setting
# semantic_memory off, everything works by words as before. All on this PC.

SEMANTIC = True                    # setting semantic_memory
EMBED_MODEL = "nomic-embed-text"
EMBED_URL = "http://localhost:11434/api/embed"
MIN_SIMILARITY = 0.6               # weaker matches by meaning are ignored
RETRY_SECONDS = 600                # after Ollama or the model is missing
_embed_down_until = 0.0


def _embed(texts, kind):
    """Embeddings for texts (kind "search_query" or "search_document", as
    nomic-embed-text expects), or None if they can't be made right now."""
    global _embed_down_until
    import time
    if not SEMANTIC or time.time() < _embed_down_until or not texts:
        return None
    try:
        import numpy
        import requests
        response = requests.post(EMBED_URL, timeout=(1, 20), json={
            "model": EMBED_MODEL, "input": [f"{kind}: {t}" for t in texts],
            "keep_alive": "30m"})
        if response.status_code != 200:
            raise ValueError(response.text[:200])
        vectors = numpy.array(response.json()["embeddings"], dtype=numpy.float32)
        if vectors.shape[0] != len(texts):
            raise ValueError("wrong number of embeddings")
    except Exception as error:
        _embed_down_until = time.time() + RETRY_SECONDS
        from .log import log
        log.info("Meaning search unavailable for now (%s): searching by words",
                 str(error)[:200])
        return None
    norms = numpy.linalg.norm(vectors, axis=1, keepdims=True)
    return vectors / numpy.maximum(norms, 1e-9)


def _vectors(conn):
    """(ids, matrix) of every memory's embedding, making any that are missing."""
    import numpy
    conn.execute("CREATE TABLE IF NOT EXISTS memory_vectors "
                 "(id INTEGER PRIMARY KEY, model TEXT, vec BLOB)")
    conn.execute("CREATE TRIGGER IF NOT EXISTS mv_del AFTER DELETE ON memories BEGIN "
                 "DELETE FROM memory_vectors WHERE id = old.id; END")
    conn.execute("CREATE TRIGGER IF NOT EXISTS mv_upd AFTER UPDATE OF text ON memories "
                 "BEGIN DELETE FROM memory_vectors WHERE id = old.id; END")
    missing = conn.execute(
        "SELECT id, text, tags FROM memories WHERE id NOT IN "
        "(SELECT id FROM memory_vectors WHERE model = ?) LIMIT 256", (EMBED_MODEL,)).fetchall()
    if missing:
        made = _embed([f"{r['text']} ({r['tags']})" if r["tags"] else r["text"]
                       for r in missing], "search_document")
        if made is None:
            return None
        with conn:
            conn.executemany("INSERT OR REPLACE INTO memory_vectors VALUES (?, ?, ?)",
                             [(r["id"], EMBED_MODEL, v.tobytes())
                              for r, v in zip(missing, made)])
    rows = conn.execute("SELECT id, vec FROM memory_vectors WHERE model = ?",
                        (EMBED_MODEL,)).fetchall()
    if not rows:
        return None
    return ([r["id"] for r in rows],
            numpy.vstack([numpy.frombuffer(r["vec"], dtype=numpy.float32) for r in rows]))


def _by_meaning(conn, text, limit):
    """Memories closest in meaning to text (best first), or [] if unavailable."""
    if not SEMANTIC or not str(text).strip():
        return []
    try:
        stored = _vectors(conn)
        query = stored and _embed([str(text)[:2000]], "search_query")
        if query is None or not stored:
            return []
        ids, matrix = stored
        if matrix.shape[1] != query.shape[1]:
            return []
        scores = matrix @ query[0]
        best = [i for i in scores.argsort()[::-1][:limit] if scores[i] >= MIN_SIMILARITY]
        if not best:
            return []
        chosen = [ids[i] for i in best]
        found = {r["id"]: r for r in conn.execute(
            f"SELECT * FROM memories WHERE id IN ({','.join('?' * len(chosen))})", chosen)}
        return [found[i] for i in chosen if i in found]
    except Exception:
        from .log import log
        log.exception("Meaning search failed; searching by words")
        return []


def _blend(by_words, by_meaning, k=60):
    """Merge two rankings: a memory high in either (or both) comes out on top."""
    if not by_meaning:
        return by_words
    score, rows = {}, {}
    for ranking in (by_words, by_meaning):
        for rank, row in enumerate(ranking):
            score[row["id"]] = score.get(row["id"], 0) + 1 / (k + rank)
            rows[row["id"]] = row
    return [rows[i] for i in sorted(score, key=score.get, reverse=True)]


def _linked(conn, ids, exclude=()):
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    rows = conn.execute(
        f"SELECT DISTINCT m.* FROM links l JOIN memories m ON m.id = l.b "
        f"WHERE l.a IN ({marks}) ORDER BY m.importance DESC", list(ids)).fetchall()
    return [r for r in rows if r["id"] not in exclude and r["id"] not in ids]


def _links_of(conn, memory_id):
    return [r[0] for r in conn.execute("SELECT b FROM links WHERE a = ?", (memory_id,))]


def _link(conn, a, b):
    if a != b:
        conn.execute("INSERT OR IGNORE INTO links VALUES (?, ?)", (a, b))
        conn.execute("INSERT OR IGNORE INTO links VALUES (?, ?)", (b, a))


def _resolve(conn, ref):
    """A memory id from '#12', '12', or a description of the memory."""
    ref = str(ref).strip()
    digits = ref.lstrip("#")
    if digits.isdigit():
        row = conn.execute("SELECT id FROM memories WHERE id = ?", (int(digits),)).fetchone()
        return row[0] if row else None
    best = _search(conn, ref, 5)
    if not best:
        return None
    top = max(best, key=lambda r: difflib.SequenceMatcher(
        None, r["text"].lower(), ref.lower()).ratio())
    words = set(_words(ref))
    overlap = len(words & set(_words(top["text"] + " " + top["tags"]))) / max(len(words), 1)
    similar = difflib.SequenceMatcher(None, top["text"].lower(), ref.lower()).ratio()
    return top["id"] if max(overlap, similar) >= 0.5 else None


def _clean_tags(tags):
    if isinstance(tags, str):
        tags = re.split(r"[,;]", tags)
    words = []
    for tag in tags or []:
        words += re.findall(r"[a-z0-9][a-z0-9'\-]*", str(tag).lower())
    return " ".join(dict.fromkeys(words))


def _line(row, links=None):
    linked = f" (linked: {', '.join('#' + str(i) for i in links)})" if links else ""
    return (f"#{row['id']} [{row['category']}, importance {row['importance']}] "
            f"{row['text']}{linked}")


def _touch(conn, ids):
    if ids:
        conn.execute(f"UPDATE memories SET last_used = ?, uses = uses + 1 "
                     f"WHERE id IN ({','.join('?' * len(ids))})", [_now(), *ids])


# ==========================================
# TOOLS THE BRAINS CAN CALL
# ==========================================

def remember(fact, category="other", importance=3, tags=None, related_to=None,
             replaces=None):
    """Save a memory, with tags to find it by and links to related memories."""
    fact = " ".join(str(fact).split())
    if not fact:
        return "Error: nothing to remember."
    if redact.has_secret(fact):
        # Memories are shown to the brain all the time, so never keep a secret here
        fact = redact.strip(fact)
        hidden = (" (A password, key or token in it was hidden: secrets belong in "
                  "a password manager, not my memory.)")
    else:
        hidden = ""
    category = category if category in CATEGORIES else "other"
    try:
        importance = max(1, min(5, int(importance)))
    except (TypeError, ValueError):
        importance = 3
    tag_text = _clean_tags(tags)
    conn = _db()
    with conn:
        old = _resolve(conn, replaces) if replaces else None
        # Already known (same words, maybe different punctuation)? Just strengthen it.
        # Small differences like "March" vs "April" count as new information.
        plain = " ".join(_words(fact))
        for row in _search(conn, fact, 5, exclude={old} if old else ()):
            if " ".join(_words(row["text"])) == plain:
                merged = _clean_tags([row["tags"], tag_text])
                conn.execute("UPDATE memories SET tags = ?, importance = MAX(importance, ?), "
                             "last_used = ? WHERE id = ?",
                             (merged, importance, _now(), row["id"]))
                face.memory("recalled", [row["id"]])
                return f"Already remembered as #{row['id']}: {row['text']}"
        links, note = set(), ""
        if replaces:
            if old:
                old_row = conn.execute("SELECT * FROM memories WHERE id = ?", (old,)).fetchone()
                links.update(_links_of(conn, old))      # the new memory keeps its links
                importance = max(importance, old_row["importance"])
                conn.execute("DELETE FROM memories WHERE id = ?", (old,))
                note = f" It replaces #{old} ({old_row['text']})."
        for ref in related_to or []:
            other = _resolve(conn, ref)
            if other:
                links.add(other)
        cur = conn.execute(
            "INSERT INTO memories (text, category, tags, importance, created, last_used) "
            "VALUES (?, ?, ?, ?, ?, ?)", (fact, category, tag_text, importance, _now(), _now()))
        new_id = cur.lastrowid
        links.discard(new_id)
        for other in links:
            _link(conn, new_id, other)
    face.memory("saved", {"id": new_id, "text": fact[:120], "category": category,
                          "importance": importance, "links": sorted(links)})
    linked = f" Linked to {', '.join('#' + str(i) for i in sorted(links))}." if links else ""
    return f"Remembered as #{new_id}: {fact.rstrip('.')}.{linked}{note}{hidden}"


def known(fact):
    """True if a memory very like this one is already saved (for learner.py,
    which would rather skip a fact than save a near-copy)."""
    return _resolve(_db(), fact) is not None


def recall(query, limit=8):
    """Search long-term memory; linked memories come along too."""
    conn = _db()
    try:
        limit = max(1, min(30, int(limit)))
    except (TypeError, ValueError):
        limit = 8
    with conn:
        found = _search(conn, query, limit, semantic=True)
        ids = [r["id"] for r in found]
        linked = _linked(conn, ids)[:limit]
        _touch(conn, ids)                  # remembering something refreshes it
        lines = [_line(r, _links_of(conn, r["id"])) for r in found]
        lines += ["linked: " + _line(r) for r in linked]
    face.memory("recalled", ids + [r["id"] for r in linked])
    if not lines:
        return f"Nothing in memory matches '{query}'. Try other words, or it isn't known."
    return "From memory:\n" + "\n".join(lines)


def forget(memories=None, memory=None):
    """Delete memories (by #id or description), one or many at once."""
    wanted = memories if isinstance(memories, list) else [memories] if memories else []
    if memory:
        wanted.append(memory)
    conn = _db()
    gone, missing = [], []
    with conn:
        for ref in wanted:
            memory_id = _resolve(conn, ref)
            row = memory_id and conn.execute(
                "SELECT text FROM memories WHERE id = ?", (memory_id,)).fetchone()
            if not row:
                missing.append(str(ref))
                continue
            conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            gone.append(f"#{memory_id} {row['text']}")
            face.memory("forgotten", [memory_id])
    result = f"Forgotten {len(gone)}: " + " | ".join(gone) if gone else "Nothing forgotten."
    if missing:
        result += f" No match for: {' | '.join(missing)}. Use recall to find them."
    return result


def link_memories(memories):
    """Connect related memories (by #id or description) so they recall together."""
    conn = _db()
    with conn:
        ids = [i for i in (_resolve(conn, ref) for ref in memories or []) if i]
        ids = list(dict.fromkeys(ids))
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                _link(conn, a, b)
    if len(ids) < 2:
        return "Error: need at least two existing memories to link."
    face.memory("linked", ids)
    return f"Linked {', '.join('#' + str(i) for i in ids)}."


def list_memories(topic=None):
    """With a topic, the memories about it. Without, a summary of what's known."""
    if topic:
        conn = _db()
        rows = _search(conn, topic, 25, semantic=True)
        return ("Memories about " + topic + ":\n" + "\n".join(_line(r) for r in rows)
                if rows else f"No memories about '{topic}'.")
    conn = _db()
    counts = conn.execute("SELECT category, COUNT(*) FROM memories GROUP BY category").fetchall()
    total = sum(c[1] for c in counts)
    if not total:
        return "No memories saved yet."
    text, ids = working_memory()
    rows = conn.execute(f"SELECT * FROM memories WHERE id IN ({','.join('?' * len(ids))})",
                        list(ids)).fetchall() if ids else []
    return (f"{total} memories in total (" + ", ".join(f"{c[1]} {c[0]}" for c in counts)
            + "). In working memory now:\n" + "\n".join(_line(r) for r in rows))


# ==========================================
# WORKING MEMORY AND REMINDERS (used by main.py)
# ==========================================

def working_memory(char_budget=None):
    """(text for the brain's instructions, ids included). Fills the budget with:
    who the user is and their preferences, then very important memories, then
    recent ones, then important ones."""
    budget = WORKING_MEMORY_CHARS if char_budget is None else char_budget
    conn = _db()
    total = conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
    recent = (datetime.datetime.now() - datetime.timedelta(days=RECENT_DAYS)
              ).strftime("%Y-%m-%d %H:%M")
    when = "COALESCE(last_used, created)"
    tiers = [
        ("category IN ('about_user', 'preference') OR importance >= 5",
         f"importance DESC, {when} DESC"),
        (f"{when} >= ?", f"{when} DESC"),
        ("importance >= 4", f"importance DESC, {when} DESC"),
    ]
    chosen, used, rows = [], 0, {}
    for where, order in tiers:
        args = [recent] if "?" in where else []
        for row in conn.execute(f"SELECT * FROM memories WHERE {where} ORDER BY {order} "
                                f"LIMIT 500", args):
            if row["id"] in rows:
                continue
            cost = len(row["text"]) + 30
            if used + cost > budget:
                continue
            rows[row["id"]] = row
            chosen.append(row)
            used += cost
    lines = "\n".join(_line(r) for r in chosen) or "(nothing yet)"
    rest = total - len(chosen)
    return ("\n\nWORKING MEMORY (always in mind; where a preference conflicts with your "
            "defaults, follow the preference):\n" + lines +
            f"\n\nLONG-TERM MEMORY holds {rest} more. Relevant ones are shown to you as "
            "'Reminded' notes with the user's messages; search it yourself with recall.\n",
            set(rows))


def reminders(text, already_in_mind, limit=REMINDERS_PER_MESSAGE):
    """Long-term memories related to what the user just said, plus their links.
    Skips anything already in mind this conversation (and adds what it returns)."""
    conn = _db()
    # Search everything (including what's already in mind), so that mentioning
    # something in mind still brings back what's LINKED to it: "my car" -> the
    # car is in mind, but its mechanic may have faded.
    found = _search(conn, text, limit + 5, semantic=True)
    linked = _linked(conn, [r["id"] for r in found], exclude=already_in_mind)
    new = [r for r in found if r["id"] not in already_in_mind][:limit]
    rows = new + [r for r in linked if r["id"] not in {n["id"] for n in new}][:3]
    if not rows:
        return "", []
    already_in_mind.update(r["id"] for r in rows)
    face.memory("recalled", [r["id"] for r in rows])
    note = ("(Reminded from long-term memory; may or may not be relevant:\n"
            + "\n".join("- " + _line(r) for r in rows) + ")\n\n")
    return note, [r["id"] for r in rows]


def graph():
    """Every memory and link, for the constellation face: {"nodes": [...], "links":
    [[a, b], ...]}. Each node: id, text (shortened), category, importance, uses,
    age in days since it was last used."""
    conn = _db()
    now = datetime.datetime.now()
    nodes = []
    for row in conn.execute("SELECT * FROM memories"):
        try:
            when = datetime.datetime.strptime(row["last_used"] or row["created"],
                                              "%Y-%m-%d %H:%M")
            age = max(0.0, (now - when).total_seconds() / 86400)
        except (TypeError, ValueError):
            age = 0.0
        nodes.append({"id": row["id"], "text": row["text"][:120],
                      "category": row["category"], "importance": row["importance"],
                      "uses": row["uses"] or 0, "age": round(age, 1)})
    links = [[r["a"], r["b"]] for r in conn.execute("SELECT a, b FROM links WHERE a < b")]
    return {"nodes": nodes, "links": links}


# ==========================================
# TOOL DEFINITIONS
# ==========================================

def _tool(name, description, required, **properties):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "required": required, "properties": properties}}}


_LIST = {"type": "array", "items": {"type": "string"}}

TOOLS = [
    _tool("remember",
          "Save something lasting to memory: facts about the user, people in their life, "
          "projects, preferences, and short summaries of meaningful conversations. Not "
          "small talk or one-off requests. category: about_user = facts about them; "
          "preference = how they like things done or how you should behave; people; "
          "projects; conversation = summaries; other = anything else (films watched, "
          "one-off events).", ["fact", "tags", "importance"],
          fact={"type": "string", "description": "One clear standalone sentence, e.g. "
                "'The user drives a 2018 Honda Civic'"},
          category={"type": "string", "enum": CATEGORIES},
          importance={"type": "integer", "description": "5 core (name, key preferences), "
                      "4 important/ongoing, 3 useful, 2 minor, 1 trivial"},
          tags={**_LIST, "description": "EVERY word or name the user might later use for "
                "this, including general terms and synonyms, e.g. for a Honda Civic: car, "
                "vehicle, honda, civic, driving, commute"},
          related_to={**_LIST, "description": "Existing memories this connects to (#id or "
                      "a description), e.g. the car for its insurance date"},
          replaces={"type": "string", "description": "An existing memory (#id or "
                    "description) that this updates or corrects"}),
    _tool("recall",
          "Search long-term memory. Use it whenever the user refers to something you might "
          "know but isn't in your working memory or reminders ('my car', 'that restaurant', "
          "'what we talked about'), before saying you don't know. Try different words if "
          "nothing comes up.", ["query"],
          query={"type": "string", "description": "Words to search for"},
          limit={"type": "integer", "description": "How many (default 8)"}),
    _tool("forget",
          "Delete memories the user wants forgotten or that are no longer true. Pass all of "
          "them in ONE call.", ["memories"],
          memories={**_LIST, "description": "Each memory (#id or description)"}),
    _tool("link_memories",
          "Connect related memories so recalling one brings the others along.", ["memories"],
          memories={**_LIST, "description": "Two or more memories (#id or description)"}),
    _tool("list_memories",
          "Summarize what's in memory, or list the memories about a topic.", [],
          topic={"type": "string", "description": "Optional topic"}),
]
FUNCTIONS = {"remember": remember, "recall": recall, "forget": forget,
             "link_memories": link_memories, "list_memories": list_memories}
