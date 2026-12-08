import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = {"email": "demo@spendly.com", "password": "demo123"}
PROFILE_LINK = re.compile(r'<a href="/profile"[^>]*class="nav-user[^"]*"[^>]*>')


def login(client):
    return client.post("/login", data=DEMO)


def nav_html(client, path):
    html = client.get(path).get_data(as_text=True)
    return html[html.index('<nav class="navbar">'):html.index("</nav>")]


def test_no_profile_link_when_logged_out(client):
    nav = nav_html(client, "/")
    assert 'href="/profile"' not in nav
    assert "nav-user" not in nav


def test_user_name_links_to_profile_on_every_page(client):
    login(client)
    for path in ["/", "/analytics", "/expenses/add", "/terms", "/profile"]:
        nav = nav_html(client, path)
        assert PROFILE_LINK.search(nav), f"no profile link in nav on {path}"
        assert "Demo User" in nav


def test_profile_link_shows_initial(client):
    login(client)
    nav = nav_html(client, "/analytics")
    assert '<span class="nav-user-icon" aria-hidden="true">D</span>' in nav


def test_profile_link_has_accessible_name(client):
    login(client)
    nav = nav_html(client, "/analytics")
    assert 'aria-label="Demo User: your profile"' in nav


def test_profile_link_active_only_on_profile(client):
    login(client)
    profile_nav = nav_html(client, "/profile")
    link = PROFILE_LINK.search(profile_nav).group(0)
    assert "is-active" in link
    assert 'aria-current="page"' in link

    other_nav = nav_html(client, "/analytics")
    link = PROFILE_LINK.search(other_nav).group(0)
    assert "is-active" not in link
    assert 'aria-current="page"' not in link


def test_clicking_profile_link_opens_profile(client):
    login(client)
    response = client.get("/profile")
    assert response.status_code == 200
    assert "Transaction history" in response.get_data(as_text=True)


def test_profile_link_kept_on_small_screens():
    with open(os.path.join(ROOT, "static", "css", "style.css"),
              encoding="utf-8") as fh:
        css = fh.read()
    assert ".nav-links a:not(.nav-cta):not(.nav-user) { display: none; }" in css
