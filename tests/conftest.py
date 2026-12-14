import base64
import json
import os
import sys
from contextlib import contextmanager

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as app_module  # noqa: E402
import database.db as db  # noqa: E402
from app import app as spendly_app  # noqa: E402


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    db.seed_db()
    return spendly_app


@pytest.fixture
def client(app):
    return SpendlyClient(app)


# ------------------------------------------------------------------ #
# Test client                                                         #
# ------------------------------------------------------------------ #
# The tests were written against Flask's test client. SpendlyClient gives
# them that same API (get/post, get_data, get_json, data, mimetype,
# session_transaction, no redirect following by default) on top of the
# web framework's own client, so moving frameworks changes only this file.


class SpendlyResponse:
    """The Flask-test-client response attributes the tests use."""

    def __init__(self, status_code, headers, data, mimetype, path):
        self.status_code = status_code
        self.headers = headers
        self.data = data
        self.mimetype = mimetype
        self.request = _RequestInfo(path)

    def get_data(self, as_text=False):
        return self.data.decode("utf-8") if as_text else self.data

    def get_json(self):
        if self.mimetype != "application/json" and not (self.mimetype or "").endswith(
            "+json"
        ):
            return None
        return json.loads(self.data)


class _RequestInfo:
    def __init__(self, path):
        self.path = path


class SpendlyClient:
    """Flask-style test client for the Spendly app (Flask or FastAPI)."""

    def __init__(self, app):
        self.app = app
        if hasattr(app, "test_client"):  # Flask
            self._flask = app.test_client()
            self._http = None
        else:  # FastAPI / Starlette
            from starlette.testclient import TestClient

            self._flask = None
            self._http = TestClient(app, follow_redirects=False)

    def get(self, url, **kwargs):
        return self.open(url, method="GET", **kwargs)

    def post(self, url, **kwargs):
        return self.open(url, method="POST", **kwargs)

    def open(
        self,
        url,
        method="GET",
        data=None,
        json=None,
        headers=None,
        content_type=None,
        query_string=None,
        follow_redirects=False,
    ):
        if self._flask is not None:
            response = self._flask.open(
                url,
                method=method,
                data=data,
                json=json,
                headers=headers,
                content_type=content_type,
                query_string=query_string,
                follow_redirects=follow_redirects,
            )
            return SpendlyResponse(
                response.status_code,
                response.headers,
                response.get_data(),
                response.mimetype,
                response.request.path,
            )

        # Header values go out as latin-1, as Flask's (WSGI) client sends them.
        headers = {
            k: v.encode("latin-1") if isinstance(v, str) else v
            for k, v in (headers or {}).items()
        }
        if content_type is not None:
            headers["Content-Type"] = content_type
        kwargs = {}
        if isinstance(data, (str, bytes)):
            kwargs["content"] = data
        elif data is not None:
            kwargs["data"] = data
        if json is not None:
            kwargs["json"] = json
        response = self._http.request(
            method,
            url,
            headers=headers,
            params=query_string,
            follow_redirects=follow_redirects,
            **kwargs,
        )
        ctype = response.headers.get("content-type")
        mimetype = ctype.split(";")[0].strip().lower() if ctype else None
        return SpendlyResponse(
            response.status_code,
            response.headers,
            response.content,
            mimetype,
            response.request.url.path,
        )

    @contextmanager
    def session_transaction(self):
        """Read and change the client's session, like Flask's helper."""
        if self._flask is not None:
            with self._flask.session_transaction() as sess:
                yield sess
            return

        from itsdangerous import BadSignature, TimestampSigner

        signer = TimestampSigner(str(app_module.SECRET_KEY))
        jar = self._http.cookies.jar
        domain = "testserver.local"
        sess = {}
        for cookie in list(jar):
            if cookie.name == app_module.SESSION_COOKIE:
                domain = cookie.domain
                try:
                    raw = signer.unsign(cookie.value.encode("utf-8"))
                    sess = json.loads(base64.b64decode(raw))
                except (BadSignature, ValueError):
                    sess = {}
        yield sess
        for cookie in list(jar):
            if cookie.name == app_module.SESSION_COOKIE:
                jar.clear(cookie.domain, cookie.path, cookie.name)
        if sess:
            value = signer.sign(base64.b64encode(json.dumps(sess).encode("utf-8")))
            self._http.cookies.set(
                app_module.SESSION_COOKIE,
                value.decode("utf-8"),
                domain=domain,
                path="/",
            )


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
