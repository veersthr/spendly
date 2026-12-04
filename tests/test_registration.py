from werkzeug.security import check_password_hash

from database.db import get_db

VALID = {"name": "Asha Rao", "email": "asha@example.com", "password": "password123"}


def count_users():
    conn = get_db()
    try:
        return conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    finally:
        conn.close()


def test_get_renders_form(client):
    response = client.get("/register")
    assert response.status_code == 200
    assert b"Create your account" in response.data
    assert b"auth-error" not in response.data


def test_valid_registration_redirects_to_login(client):
    before = count_users()
    response = client.post("/register", data=VALID)
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")
    assert count_users() == before + 1


def test_password_is_hashed(client):
    client.post("/register", data=VALID)
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT password_hash FROM users WHERE email = ?", (VALID["email"],)
        ).fetchone()
    finally:
        conn.close()
    assert row["password_hash"] != VALID["password"]
    assert check_password_hash(row["password_hash"], VALID["password"])


def test_duplicate_email_rejected(client):
    before = count_users()
    response = client.post("/register", data={**VALID, "email": "demo@spendly.com"})
    assert response.status_code == 200
    assert b"already exists" in response.data
    assert count_users() == before


def test_duplicate_email_is_case_insensitive(client):
    before = count_users()
    response = client.post("/register", data={**VALID, "email": "Demo@Spendly.com"})
    assert response.status_code == 200
    assert b"already exists" in response.data
    assert count_users() == before


def test_invalid_input_rejected(client):
    cases = [
        ({**VALID, "name": "   "}, b"full name"),
        ({**VALID, "email": "not-an-email"}, b"valid email"),
        ({**VALID, "email": "a@b"}, b"valid email"),
        ({**VALID, "password": "short"}, b"at least 8"),
    ]
    before = count_users()
    for data, message in cases:
        response = client.post("/register", data=data)
        assert response.status_code == 200
        assert message in response.data
    assert count_users() == before


def test_form_keeps_values_but_not_password_on_error(client):
    response = client.post("/register", data={**VALID, "password": "short"})
    assert b'value="Asha Rao"' in response.data
    assert b'value="asha@example.com"' in response.data
    assert b'value="short"' not in response.data
