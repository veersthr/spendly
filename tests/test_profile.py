import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = {"email": "demo@spendly.com", "password": "demo123"}
HEX_COLOUR = re.compile(r"#[0-9a-fA-F]{3,8}\b")


def login(client):
    return client.post("/login", data=DEMO)


def profile_html(client):
    login(client)
    response = client.get("/profile")
    assert response.status_code == 200
    return response.get_data(as_text=True)


def read_file(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


def test_profile_redirects_when_logged_out(client):
    response = client.get("/profile")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")


def test_profile_renders_when_logged_in(client):
    login(client)
    assert client.get("/profile").status_code == 200


def test_user_card(client):
    html = profile_html(client)
    assert "Demo User" in html
    assert "demo@spendly.com" in html
    assert "profile-avatar" in html
    assert "Member since" in html


def test_summary_stats(client):
    html = profile_html(client)
    for label in ("Total spent", "Transactions", "Top category"):
        assert label in html
    assert "₹6,800.50" in html
    assert "Shopping" in html


def test_transaction_table_has_rows_with_badges(client):
    html = profile_html(client)
    assert html.count('class="txn-row"') >= 3
    assert html.count('class="badge badge-') >= 3


def test_category_breakdown(client):
    html = profile_html(client)
    assert html.count('class="category-bar"') >= 3
    assert "₹770.50" in html


def test_amounts_use_rupees_only(client):
    assert "$" not in profile_html(client)


def test_navbar_shows_logged_in_state(client):
    html = profile_html(client)
    assert "Sign out" in html


def test_profile_css_is_linked(client):
    assert "css/profile.css" in profile_html(client)


def test_no_hex_colours_or_inline_styles():
    template = read_file("templates", "profile.html")
    stylesheet = read_file("static", "css", "profile.css")
    assert not HEX_COLOUR.search(template)
    assert not HEX_COLOUR.search(stylesheet)
    assert "style=" not in template


def test_login_lands_on_profile(client):
    response = client.post("/login", data=DEMO, follow_redirects=True)
    assert response.status_code == 200
    assert response.request.path == "/profile"
    assert "profile-card" in response.get_data(as_text=True)


def test_stale_session_user_redirects_and_clears_session(client):
    with client.session_transaction() as sess:
        sess["user_id"] = 9999
        sess["user_name"] = "Ghost"
    response = client.get("/profile")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")
    with client.session_transaction() as sess:
        assert "user_id" not in sess


def test_new_user_card_shows_own_details(client, new_user):
    new_user(client)
    html = client.get("/profile").get_data(as_text=True)
    assert "Asha Rao" in html
    assert "asha@example.com" in html
    assert ">AR<" in html
    assert "Demo User</h1>" not in html


def test_member_since_comes_from_created_at(client):
    from datetime import datetime

    import database.db as db

    conn = db.get_db()
    try:
        created_at = conn.execute(
            "SELECT created_at FROM users WHERE email = ?", (DEMO["email"],)
        ).fetchone()["created_at"]
    finally:
        conn.close()
    expected = datetime.strptime(created_at[:10], "%Y-%m-%d").strftime("%b %Y")
    assert f"Member since {expected}" in profile_html(client)


def test_no_hardcoded_profile_constants():
    assert "PROFILE_" not in read_file("app.py")
