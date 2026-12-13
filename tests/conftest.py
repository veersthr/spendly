import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import database.db as db  # noqa: E402
from app import app as flask_app  # noqa: E402


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    db.seed_db()
    flask_app.config["TESTING"] = True
    return flask_app


@pytest.fixture
def add_expense(app):
    """Factory: insert an expense directly and return its id."""

    def _add(user_id, amount, category, date_iso, description="x"):
        conn = db.get_db()
        try:
            cursor = conn.execute(
                "INSERT INTO expenses (user_id, amount, category, date, description) "
                "VALUES (?, ?, ?, ?, ?)",
                (user_id, amount, category, date_iso, description),
            )
            conn.commit()
            return cursor.lastrowid
        finally:
            conn.close()

    return _add


@pytest.fixture
def new_user(app):
    """Factory: create a user, log them in on `client`, return the user id."""

    def _new(client, name="Asha Rao", email="asha@example.com", password="password123"):
        user_id = db.create_user(name, email, password)
        client.post("/login", data={"email": email, "password": password})
        return user_id

    return _new


def csrf_headers(client):
    """{"X-CSRF-Token": ...} for client's session, creating the token if needed.

    Call it after logging in: login clears the session (and its token).
    """
    with client.session_transaction() as sess:
        token = sess.get("csrf_token")
        if not token:
            token = sess["csrf_token"] = "test-csrf-token"
    return {"X-CSRF-Token": token}


@pytest.fixture(autouse=True)
def no_real_router(monkeypatch):
    """Tests never build the Groq-backed router (even with GROQ_API_KEY set)."""
    import chatbot.graph as chat_graph

    monkeypatch.setattr(chat_graph, "_make_router", lambda: (lambda messages: "rag"))
    monkeypatch.setattr(chat_graph, "_graph", None)


@pytest.fixture(autouse=True)
def no_real_summariser(monkeypatch):
    """Tests never build the Groq-backed summary model (Step 16). A summary
    attempt fails, which app.py logs and ignores, so older tests see no
    summary; Step 16 tests replace chatbot.summarise with a fake."""
    import chatbot
    import chatbot.graph as chat_graph

    def refuse():
        raise RuntimeError("tests never call Groq for summaries")

    monkeypatch.setattr(chat_graph, "_make_summary_model", refuse)
    # A failed summary pauses summaries for a while; each test starts fresh.
    monkeypatch.setattr(chatbot, "_summary_paused_until", 0.0)


@pytest.fixture(autouse=True)
def search_like_backend(monkeypatch):
    """Tests search with SQL LIKE unless they ask for fake_embedder (Step 15):
    no test downloads a model or needs sentence_transformers."""
    import chatbot.search as search

    monkeypatch.setenv("SPENDLY_SEARCH_BACKEND", "like")
    search.set_embedder(None)
    yield
    search.set_embedder(None)


# Words the fake embedder knows, grouped by meaning. A text's vector counts
# how many of its words fall in each group, so "snacks", "nashta", "tea",
# "samosa" and "chips" point the same way and "uber" does not.
FAKE_CONCEPTS = {
    "snack": {
        "snack",
        "snacks",
        "nashta",
        "nashte",
        "tea",
        "chai",
        "samosa",
        "chips",
        "biscuit",
        "biscuits",
        "namkeen",
        "pakoda",
    },
    "travel": {
        "uber",
        "ola",
        "auto",
        "cab",
        "taxi",
        "petrol",
        "metro",
        "bus",
        "travel",
        "office",
    },
    "bills": {"electricity", "bill", "bills", "rent", "wifi", "recharge"},
    "fun": {"movie", "movies", "netflix", "concert"},
}


def fake_embed(texts):
    """Deterministic small vectors for a list of texts (needs numpy)."""
    import re

    import numpy as np

    names = list(FAKE_CONCEPTS)
    rows = []
    for text in texts:
        vec = np.zeros(len(names) + 1, dtype=np.float32)
        for word in re.findall(r"[a-z]+", text.lower()):
            for i, name in enumerate(names):
                if word in FAKE_CONCEPTS[name]:
                    vec[i] += 1
        if not vec.any():
            vec[-1] = 1  # unknown words: their own direction
        rows.append(vec)
    return np.vstack(rows)


@pytest.fixture
def fake_embedder(monkeypatch):
    """Switch search to the embeddings backend with fake_embed; skipped when
    numpy is not installed (it is only in requirements-embeddings.txt)."""
    pytest.importorskip("numpy")
    import chatbot.search as search

    monkeypatch.setenv("SPENDLY_SEARCH_BACKEND", "embeddings")
    search.set_embedder(fake_embed, name="fake")
    yield fake_embed
    search.set_embedder(None)
