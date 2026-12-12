import os
import re
from datetime import date

import app as app_module
import database.db as db

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = {"email": "demo@spendly.com", "password": "demo123"}
HEX_COLOUR = re.compile(r"#[0-9a-fA-F]{3,8}\b")
TODAY_ISO = date.today().isoformat()


# ---------- helpers ----------


def login(client):
    return client.post("/login", data=DEMO)


def read_file(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


def query_one(sql, params=()):
    conn = db.get_db()
    try:
        return conn.execute(sql, params).fetchone()
    finally:
        conn.close()


def all_rows():
    """{id: row dict} for every expense of every user."""
    conn = db.get_db()
    try:
        rows = conn.execute("SELECT * FROM expenses").fetchall()
    finally:
        conn.close()
    return {r["id"]: dict(r) for r in rows}


def demo_id():
    return db.get_user_by_email(DEMO["email"])["id"]


def demo_expense_ids():
    return [r["id"] for r in db.get_user_expenses(demo_id())]


def expense_id_for(description):
    row = query_one("SELECT id FROM expenses WHERE description = ?", (description,))
    return row["id"]


def groceries_id():
    return expense_id_for("Weekly groceries")


def fetch(expense_id):
    return query_one("SELECT * FROM expenses WHERE id = ?", (expense_id,))


def is_active(expense_id):
    """The row exists and is not soft-deleted."""
    row = fetch(expense_id)
    return row is not None and row["deleted_at"] is None


def is_deleted(expense_id):
    """The row is still stored but soft-deleted (deleted_at set)."""
    row = fetch(expense_id)
    return row is not None and row["deleted_at"] is not None


def expense_count():
    """Active (not soft-deleted) expenses across all users."""
    return query_one("SELECT COUNT(*) FROM expenses WHERE deleted_at IS NULL")[0]


def delete_url(expense_id):
    return f"/expenses/{expense_id}/delete"


def profile_html(client):
    return client.get("/profile").get_data(as_text=True)


def stat_value(html, label):
    match = re.search(
        r'<span class="stat-label">\s*'
        + re.escape(label)
        + r'\s*</span>\s*<span class="stat-value">\s*([^<]*?)\s*</span>',
        html,
    )
    assert match, f"stat {label!r} not found on profile"
    return match.group(1)


def category_total(html, name):
    """The breakdown total for a category, or None if it isn't listed."""
    match = re.search(
        r'<span class="category-name">'
        + re.escape(name)
        + r'</span>\s*<span class="category-total">([^<]*)</span>',
        html,
    )
    return match.group(1) if match else None


# ---------- auth guard ----------


class TestAuthGuard:
    def test_get_logged_out_redirects_to_login(self, client):
        response = client.get(delete_url(groceries_id()))
        assert response.status_code == 302
        assert response.headers["Location"].endswith("/login")

    def test_post_logged_out_redirects_and_deletes_nothing(self, client):
        eid = groceries_id()
        before = expense_count()
        response = client.post(delete_url(eid))
        assert response.status_code == 302
        assert response.headers["Location"].endswith("/login")
        assert is_active(eid)
        assert expense_count() == before

    def test_deleted_session_user_post_deletes_nothing(self, client, new_user):
        user_id = new_user(client)
        conn = db.get_db()
        try:
            conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
            conn.commit()
        finally:
            conn.close()

        eid = groceries_id()
        before = expense_count()
        response = client.post(delete_url(eid))
        assert response.status_code == 302
        assert response.headers["Location"].endswith("/login")
        assert is_active(eid)
        assert expense_count() == before
        with client.session_transaction() as sess:
            assert "user_id" not in sess

    def test_deleted_session_user_is_logged_out(self, client, new_user):
        user_id = new_user(client)
        conn = db.get_db()
        try:
            conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
            conn.commit()
        finally:
            conn.close()

        response = client.get(delete_url(groceries_id()))
        assert response.status_code == 302
        assert response.headers["Location"].endswith("/login")
        with client.session_transaction() as sess:
            assert "user_id" not in sess


# ---------- profile links ----------


class TestProfileLinks:
    def test_every_row_has_a_delete_link(self, client):
        login(client)
        html = profile_html(client)
        ids = demo_expense_ids()
        assert len(ids) == 8
        assert html.count('class="txn-delete"') == 8
        for eid in ids:
            assert f'href="{delete_url(eid)}"' in html

    def test_existing_table_structure_unchanged(self, client):
        login(client)
        html = profile_html(client)
        assert html.count('class="txn-edit"') == 8
        assert html.count('class="txn-row"') == 8

    def test_delete_link_has_accessible_name(self, client):
        login(client)
        assert 'aria-label="Delete Weekly groceries on ' in profile_html(client)

    def test_delete_link_follows_edit_link(self, client):
        login(client)
        html = profile_html(client)
        for eid in demo_expense_ids():
            edit_at = html.index(f'href="/expenses/{eid}/edit"')
            delete_at = html.index(f'href="{delete_url(eid)}"')
            assert edit_at < delete_at


# ---------- confirmation page ----------


class TestConfirmPage:
    def test_shows_expense_details_and_form(self, client):
        login(client)
        eid = groceries_id()
        response = client.get(delete_url(eid))
        assert response.status_code == 200
        html = response.get_data(as_text=True)
        row = fetch(eid)
        assert "₹450.00" in html
        assert "Food" in html
        assert app_module._display_date(row["date"]) in html
        assert "Weekly groceries" in html
        assert re.search(
            r'<button type="submit"[^>]*aria-describedby="delete-warning"[^>]*>'
            r"Delete expense</button>",
            html,
        )
        assert 'id="delete-warning">This can\'t be undone.</p>' in html
        assert 'method="post"' in html
        assert f'action="{delete_url(eid)}"' in html
        assert re.search(r'<a [^>]*href="/profile"[^>]*>Cancel</a>', html)

    def test_null_description_shows_placeholder(self, client, add_expense):
        login(client)
        eid = add_expense(demo_id(), 99.0, "Other", TODAY_ISO, description=None)
        html = client.get(delete_url(eid)).get_data(as_text=True)
        assert "No description" in html

    def test_get_does_not_delete(self, client):
        login(client)
        eid = groceries_id()
        before = expense_count()
        client.get(delete_url(eid))
        assert is_active(eid)
        assert expense_count() == before
        assert "Weekly groceries" in profile_html(client)


# ---------- successful delete ----------


class TestSuccessfulDelete:
    def test_delete_updates_profile(self, client):
        login(client)
        html = profile_html(client)
        assert stat_value(html, "Total spent") == "₹6,800.50"
        assert stat_value(html, "Transactions") == "8"
        assert category_total(html, "Food") == "₹770.50"

        eid = groceries_id()
        response = client.post(delete_url(eid))
        assert response.status_code == 302
        assert response.headers["Location"].endswith("/profile")
        assert is_deleted(eid)

        html = profile_html(client)
        assert "Weekly groceries" not in html
        assert stat_value(html, "Total spent") == "₹6,350.50"
        assert stat_value(html, "Transactions") == "7"
        assert category_total(html, "Food") == "₹320.50"

    def test_last_expense_in_category_removes_category(self, client):
        login(client)
        assert category_total(profile_html(client), "Transport") is not None
        client.post(delete_url(expense_id_for("Metro card recharge")))
        assert category_total(profile_html(client), "Transport") is None

    def test_deleting_everything_shows_empty_state(self, client):
        login(client)
        for eid in demo_expense_ids():
            assert client.post(delete_url(eid)).status_code == 302
        html = profile_html(client)
        assert stat_value(html, "Total spent") == "₹0.00"
        assert stat_value(html, "Transactions") == "0"
        assert stat_value(html, "Top category") == "—"
        assert "No expenses yet." in html


# ---------- ownership and missing ids ----------


class TestOwnership:
    def test_already_deleted_expense_is_404(self, client):
        login(client)
        eid = groceries_id()
        client.post(delete_url(eid))
        assert client.get(delete_url(eid)).status_code == 404
        assert client.post(delete_url(eid)).status_code == 404

    def test_unknown_id_is_404(self, client):
        login(client)
        before = expense_count()
        assert client.get(delete_url(99999)).status_code == 404
        assert client.post(delete_url(99999)).status_code == 404
        assert expense_count() == before

    def test_other_users_expense_is_404(self, client, new_user):
        eid = groceries_id()
        before = dict(fetch(eid))
        new_user(client)
        assert client.get(delete_url(eid)).status_code == 404
        assert client.post(delete_url(eid)).status_code == 404
        assert dict(fetch(eid)) == before

    def test_body_fields_are_ignored(self, client, add_expense):
        other_id = db.create_user("Other Person", "other@example.com", "pw123456")
        other_eid = add_expense(other_id, 99.0, "Food", TODAY_ISO, "Other's lunch")
        login(client)
        eid = groceries_id()
        before = expense_count()

        response = client.post(
            delete_url(eid), data={"id": other_eid, "user_id": other_id}
        )
        assert response.status_code == 302
        assert is_deleted(eid)
        assert is_active(other_eid)
        assert expense_count() == before - 1


# ---------- integrity ----------


class TestIntegrity:
    def test_other_rows_untouched(self, client, add_expense):
        other_id = db.create_user("Other Person", "other@example.com", "pw123456")
        add_expense(other_id, 120.0, "Transport", TODAY_ISO, "Auto ride")
        login(client)
        eid = groceries_id()
        before = all_rows()

        client.post(delete_url(eid))
        after = all_rows()
        assert before[eid]["deleted_at"] is None
        assert after[eid]["deleted_at"] is not None
        del before[eid], after[eid]
        assert after == before

    def test_race_with_concurrent_delete_is_404(self, client, monkeypatch):
        login(client)
        monkeypatch.setattr(app_module, "db_delete_expense", lambda *a, **k: 0)
        assert client.post(delete_url(groceries_id())).status_code == 404


# ---------- DB helper ----------


class TestDbHelpers:
    def test_foreign_owner_deletes_nothing(self, app):
        other_id = db.create_user("Other Person", "other@example.com", "pw123456")
        eid = groceries_id()
        assert db.delete_expense(eid, other_id) == 0
        assert is_active(eid)

    def test_missing_id_returns_zero(self, app):
        assert db.delete_expense(99999, demo_id()) == 0

    def test_deletes_once(self, app):
        eid = groceries_id()
        assert db.delete_expense(eid, demo_id()) == 1
        assert is_deleted(eid)
        assert db.delete_expense(eid, demo_id()) == 0


# ---------- static checks ----------


class TestStatic:
    def test_template_extends_base(self):
        html = read_file("templates", "delete_expense.html")
        assert html.lstrip().startswith('{% extends "base.html" %}')

    def test_template_has_no_banned_content(self):
        html = read_file("templates", "delete_expense.html")
        for banned in (
            'href="/',
            'action="/',
            "style=",
            "<style",
            "<script",
            "$",
            "confirm(",
        ):
            assert banned not in html, f"{banned!r} found in delete_expense.html"

    def test_no_hex_colours(self):
        for parts in (
            ("templates", "delete_expense.html"),
            ("static", "css", "add_expense.css"),
            ("static", "css", "profile.css"),
        ):
            assert not HEX_COLOUR.search(read_file(*parts)), "/".join(parts)
