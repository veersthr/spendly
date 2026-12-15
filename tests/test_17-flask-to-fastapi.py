"""Step 17: Flask -> FastAPI. Behaviour is covered by every other test file;
these check what the port added or had to rebuild by hand."""

import base64
import json
import os
import subprocess
import sys
import time

import pytest
from itsdangerous import TimestampSigner

import app as app_module
from conftest import csrf_headers

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = {"email": "demo@spendly.com", "password": "demo123"}
HUGE_ID = "99999999999999999999"  # above SQLite's largest INTEGER


class _AgedSigner(TimestampSigner):
    """Signs as if it were `age` seconds ago."""

    def __init__(self, secret, age):
        super().__init__(secret)
        self.age = age

    def get_timestamp(self):
        return int(time.time()) - self.age


def session_cookie(data, age=0):
    signer = _AgedSigner(str(app_module.SECRET_KEY), age)
    raw = base64.b64encode(json.dumps(data).encode("utf-8"))
    return signer.sign(raw).decode("utf-8")


def demo_session_cookie(client, age):
    client._http.cookies.set(
        app_module.SESSION_COOKIE,
        session_cookie({"user_id": 1, "user_name": "Demo User"}, age),
        domain="testserver.local",
        path="/",
    )


class TestSessionCookie:
    def test_login_cookie_round_trips_through_session_transaction(self, client):
        response = client.post("/login", data=DEMO)
        assert response.status_code == 302
        with client.session_transaction() as sess:
            assert sess["user_id"] == 1
            sess["user_name"] = "Renamed In Test"
        html = client.get("/profile").get_data(as_text=True)
        assert "Renamed In Test" in html

    def test_login_cookie_is_httponly_lax_and_browser_session(self, client):
        response = client._http.post("/login", data=DEMO)
        cookie = response.headers["set-cookie"].lower()
        assert cookie.startswith(app_module.SESSION_COOKIE + "=")
        assert "httponly" in cookie and "samesite=lax" in cookie
        assert "max-age" not in cookie and "expires" not in cookie

    def test_session_signed_30_days_ago_still_works(self, client):
        demo_session_cookie(client, age=30 * 24 * 3600)
        assert client.get("/profile").status_code == 200

    def test_session_signed_over_31_days_ago_is_refused(self, client):
        demo_session_cookie(client, age=app_module.SESSION_LIFETIME + 60)
        response = client.get("/profile")
        assert response.status_code == 302
        assert response.headers["Location"].endswith("/login")

    def test_forged_session_is_refused(self, client):
        client._http.cookies.set(
            app_module.SESSION_COOKIE,
            TimestampSigner("wrong-key")
            .sign(base64.b64encode(b'{"user_id": 1}'))
            .decode(),
            domain="testserver.local",
            path="/",
        )
        assert client.get("/profile").status_code == 302

    @pytest.mark.parametrize("env, secure", [("production", True), ("", False)])
    def test_secure_flag_only_in_production(self, tmp_path, env, secure):
        environ = dict(os.environ)
        environ.update(
            SPENDLY_ENV=env,
            SPENDLY_SECRET_KEY="test-secret",
            SPENDLY_DB_PATH=str(tmp_path / "fresh.db"),
            LANGSMITH_TRACING="false",
        )
        code = (
            "import app\n"
            "m = [m for m in app.app.user_middleware "
            "if m.cls is app.SpendlySessionMiddleware][0]\n"
            "print(m.kwargs['https_only'])\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=ROOT,
            env=environ,
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == str(secure)


class TestIdsOutOfRange:
    @pytest.mark.parametrize("action", ["edit", "delete"])
    @pytest.mark.parametrize("method", ["get", "post"])
    def test_huge_expense_id_is_404_not_500(self, client, action, method):
        client.post("/login", data=DEMO)
        response = getattr(client, method)(f"/expenses/{HUGE_ID}/{action}")
        assert response.status_code == 404

    def test_wrong_method_on_out_of_range_id_is_still_405(self, client):
        response = client.get("/chat/threads/0/delete")
        assert response.status_code == 405
        assert response.headers["Allow"] == "OPTIONS, POST"


class TestChatBody:
    def test_deepest_nesting_under_the_limit_is_a_clean_400(self, client):
        client.post("/login", data=DEMO)
        depth = 8000  # 16,000 bytes: the deepest JSON that fits the 16 KB limit
        response = client.post(
            "/chat/message",
            data="[" * depth + "]" * depth,
            content_type="application/json",
            headers=csrf_headers(client),
        )
        assert response.status_code == 400


class TestFrameworkLayer:
    def test_api_docs_are_off(self, client):
        for path in ("/docs", "/redoc", "/openapi.json"):
            assert client.get(path).status_code == 404

    def test_url_for_is_relative_and_drops_none(self):
        assert app_module.url_for("chat", thread=5) == "/chat?thread=5"
        assert app_module.url_for("profile", start=None, end=None) == "/profile"
        assert app_module.url_for("edit_expense", id=7) == "/expenses/7/edit"
        assert (
            app_module.url_for("static", filename="css/style.css")
            == "/static/css/style.css"
        )

    def test_json_bytes_match_flask(self):
        body = app_module.SortedJSONResponse({"b": "₹", "a": 1}).body
        assert body == b'{"a":1,"b":"\\u20b9"}\n'
