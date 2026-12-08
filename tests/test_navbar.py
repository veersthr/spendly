import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = {"email": "demo@spendly.com", "password": "demo123"}
HEX_COLOUR = re.compile(r"#[0-9a-fA-F]{3,8}\b")
NAV_ICONS = ("spendly-diamond.svg", "analytics.svg", "chevron-down.svg",
             "chevron-up.svg", "profile.svg", "sign-out.svg")


def login(client):
    return client.post("/login", data=DEMO)


def nav_html(client, path):
    html = client.get(path).get_data(as_text=True)
    return html[html.index('<nav class="navbar">'):html.index("</nav>")]


def read_file(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


# ---------- logged out ----------

def test_logged_out_nav_shows_sign_in_and_get_started(client):
    nav = nav_html(client, "/")
    assert 'href="/login"' in nav and "Sign in" in nav
    assert 'href="/register"' in nav and "Get started" in nav
    assert "account-menu" not in nav
    assert 'href="/analytics"' not in nav
    assert 'href="/profile"' not in nav
    assert 'href="/logout"' not in nav


def test_brand_uses_diamond_svg_and_links_home(client):
    nav = nav_html(client, "/")
    assert '<a href="/" class="nav-brand">' in nav
    assert "images/nav/spendly-diamond.svg" in nav
    assert '<span class="brand-name">Spendly</span>' in nav


# ---------- logged in ----------

def test_logged_in_nav_has_tab_and_account_menu(client):
    login(client)
    nav = nav_html(client, "/analytics")
    assert "nav-tab" in nav and "images/nav/analytics.svg" in nav
    assert '<details class="account-menu" data-account-menu>' in nav
    assert "Sign in" not in nav and "Get started" not in nav


def test_profile_button_shows_initial_name_and_chevrons(client):
    login(client)
    nav = nav_html(client, "/analytics")
    assert '<summary class="nav-user" aria-label="Account menu for Demo User">' in nav
    assert '<span class="nav-user-icon" aria-hidden="true">D</span>' in nav
    assert '<span class="nav-user-name">Demo User</span>' in nav
    assert "images/nav/chevron-down.svg" in nav
    assert "images/nav/chevron-up.svg" in nav


def test_account_menu_identity_block(client):
    login(client)
    nav = nav_html(client, "/analytics")
    assert '<span class="account-avatar" aria-hidden="true">D</span>' in nav
    assert '<span class="account-name">Demo User</span>' in nav
    assert '<span class="account-status">Signed in</span>' in nav


def test_account_menu_links_to_profile_and_logout(client):
    login(client)
    for path in ["/", "/analytics", "/expenses/add", "/terms", "/profile"]:
        nav = nav_html(client, path)
        assert re.search(r'<a href="/profile" class="account-item"', nav), path
        assert "Profile settings" in nav
        assert '<a href="/logout" class="account-item account-item-danger">' in nav
        assert "Sign out" in nav


def test_profile_settings_marked_current_only_on_profile(client):
    login(client)
    link = re.compile(r'<a href="/profile" class="account-item"[^>]*>')
    assert 'aria-current="page"' in link.search(nav_html(client, "/profile")).group(0)
    assert 'aria-current="page"' not in link.search(nav_html(client, "/analytics")).group(0)


def test_profile_settings_link_opens_profile(client):
    login(client)
    response = client.get("/profile")
    assert response.status_code == 200
    assert "Transaction history" in response.get_data(as_text=True)


def test_sign_out_link_logs_out(client):
    login(client)
    response = client.get("/logout")
    assert response.status_code == 302
    with client.session_transaction() as sess:
        assert "user_id" not in sess


# ---------- assets, styles, script ----------

def test_nav_icons_exist_and_keep_their_size():
    for name in NAV_ICONS:
        svg = read_file("static", "images", "nav", name)
        assert svg.lstrip().startswith("<svg"), name
        assert 'width="' in svg and 'height="' in svg, name


def test_nav_has_no_hardcoded_urls_or_inline_styles():
    base = read_file("templates", "base.html")
    nav = base[base.index('<nav class="navbar">'):base.index("</nav>")]
    assert 'href="/' not in nav
    assert 'src="/' not in nav
    assert "style=" not in nav
    assert not HEX_COLOUR.search(nav)


def test_nav_colours_come_from_variables():
    css = read_file("static", "css", "style.css")
    start = css.index("/* Navbar                ")
    end = css.index("/* Main                  ")
    assert not HEX_COLOUR.search(css[start:end])
    assert "--nav-height: 72px;" in css


def test_mobile_hides_labels_but_keeps_account_menu():
    css = read_file("static", "css", "style.css")
    mobile = css[css.index("@media (max-width: 600px)"):]
    assert ".nav-tab-label,\n    .nav-user-name { display: none; }" in mobile
    assert ".nav-signin { display: none; }" in mobile


def test_account_menu_script_closes_on_outside_click_and_escape():
    js = read_file("static", "js", "main.js")
    assert "[data-account-menu]" in js
    assert '"Escape"' in js
    assert "menu.open = false" in js
