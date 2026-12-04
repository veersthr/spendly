DEMO = {"email": "demo@spendly.com", "password": "demo123"}


def login(client, **overrides):
    return client.post("/login", data={**DEMO, **overrides})


def session_user_id(client):
    with client.session_transaction() as sess:
        return sess.get("user_id")


def test_get_login_renders_form(client):
    response = client.get("/login")
    assert response.status_code == 200
    assert b"Welcome back" in response.data
    assert b"auth-error" not in response.data


def test_demo_login_sets_session_and_shows_nav(client):
    response = login(client)
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/profile")

    with client.session_transaction() as sess:
        assert sess.get("user_id") is not None
        assert sess.get("user_name") == "Demo User"

    home = client.get("/")
    assert b"Demo User" in home.data
    assert b"Sign out" in home.data
    assert b"Get started" not in home.data


def test_login_email_is_case_insensitive(client):
    response = login(client, email="Demo@Spendly.com")
    assert response.status_code == 302
    assert session_user_id(client) is not None


def test_wrong_password_rejected(client):
    response = login(client, password="wrong-password")
    assert response.status_code == 200
    assert b"Invalid email or password." in response.data
    assert session_user_id(client) is None


def test_unknown_email_gets_same_message(client):
    response = login(client, email="nobody@example.com")
    assert response.status_code == 200
    assert b"Invalid email or password." in response.data
    assert session_user_id(client) is None


def test_empty_fields_rejected(client):
    for data in ({"email": "", "password": "demo123"},
                 {"email": "demo@spendly.com", "password": ""}):
        response = client.post("/login", data=data)
        assert response.status_code == 200
        assert b"Please enter your email and password." in response.data
    assert session_user_id(client) is None


def test_error_keeps_email_not_password(client):
    response = login(client, password="wrong-password")
    assert b'value="demo@spendly.com"' in response.data
    assert b"wrong-password" not in response.data


def test_registered_user_can_log_in(client):
    client.post("/register", data={
        "name": "Asha Rao",
        "email": "asha@example.com",
        "password": "password123",
    })
    response = login(client, email="asha@example.com", password="password123")
    assert response.status_code == 302
    with client.session_transaction() as sess:
        assert sess.get("user_name") == "Asha Rao"


def test_logout_clears_session(client):
    login(client)
    response = client.get("/logout")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/")
    assert session_user_id(client) is None

    home = client.get("/")
    assert b"Sign in" in home.data
    assert b"Get started" in home.data
    assert b"Sign out" not in home.data


def test_logout_when_logged_out(client):
    response = client.get("/logout")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/")


def test_logged_in_user_redirected_from_login_and_register(client):
    login(client)
    for path in ("/login", "/register"):
        response = client.get(path)
        assert response.status_code == 302
        assert response.headers["Location"].endswith("/profile")


def test_login_clears_previous_session_data(client):
    with client.session_transaction() as sess:
        sess["stale"] = "junk"
    login(client)
    with client.session_transaction() as sess:
        assert "stale" not in sess
        assert sess.get("user_id") is not None
