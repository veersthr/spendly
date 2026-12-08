import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = {"email": "demo@spendly.com", "password": "demo123"}
HEX_COLOUR = re.compile(r"#[0-9a-fA-F]{3,8}\b")
ACTIVE_LINK = 'class="is-active" aria-current="page">Analytics</a>'


def login(client):
    return client.post("/login", data=DEMO)


def read_file(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


def test_analytics_redirects_when_logged_out(client):
    response = client.get("/analytics")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")


def test_analytics_redirects_when_session_user_missing(client):
    with client.session_transaction() as sess:
        sess["user_id"] = 99999
        sess["user_name"] = "Ghost"
    response = client.get("/analytics")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")
    with client.session_transaction() as sess:
        assert "user_id" not in sess


def test_analytics_renders_coming_soon_page(client):
    login(client)
    response = client.get("/analytics")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "Advanced Analytics" in html
    assert "Coming soon" in html
    assert "Spending patterns" in html
    assert "Illustrative data" in html
    assert "css/analytics.css" in html


def test_nav_link_hidden_when_logged_out(client):
    html = client.get("/").get_data(as_text=True)
    assert ">Analytics</a>" not in html


def test_nav_link_visible_when_logged_in(client):
    login(client)
    html = client.get("/profile").get_data(as_text=True)
    assert 'href="/analytics"' in html
    assert ACTIVE_LINK not in html


def test_nav_link_active_on_analytics_page(client):
    login(client)
    html = client.get("/analytics").get_data(as_text=True)
    assert ACTIVE_LINK in html


def test_analytics_assets_exist():
    for name in ("status-indicator.svg", "progress-motif.svg",
                 "preview-indicator.svg"):
        path = os.path.join(ROOT, "static", "images", "analytics", name)
        assert os.path.getsize(path) > 0


def test_analytics_uses_css_variables_only():
    template = read_file("templates", "analytics.html")
    stylesheet = read_file("static", "css", "analytics.css")
    assert not HEX_COLOUR.search(template)
    assert not HEX_COLOUR.search(stylesheet)
    assert "style=" not in template
