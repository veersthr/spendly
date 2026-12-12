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
    def _new(client, name="Asha Rao", email="asha@example.com",
             password="password123"):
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
