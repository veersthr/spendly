import os
import re
from datetime import date, timedelta

import pytest

import app as app_module
import database.db as db
from app import build_presets

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = {"email": "demo@spendly.com", "password": "demo123"}
HEX_COLOUR = re.compile(r"#[0-9a-fA-F]{3,8}\b")

AMOUNT_ERROR = "Please enter an amount greater than ₹0."
CATEGORY_ERROR = "Please choose a category."
DATE_ERROR = "Please enter a valid date (not in the future)."
DESCRIPTION_ERROR = "Description must be 200 characters or fewer."

TODAY = date.today()
TODAY_ISO = TODAY.isoformat()
TOMORROW_ISO = (TODAY + timedelta(days=1)).isoformat()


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


def demo_id():
    return db.get_user_by_email(DEMO["email"])["id"]


def groceries_id():
    return query_one("SELECT id FROM expenses WHERE description = 'Weekly groceries'")[
        "id"
    ]


def fetch(expense_id):
    return query_one("SELECT * FROM expenses WHERE id = ?", (expense_id,))


def expense_count():
    return query_one("SELECT COUNT(*) FROM expenses")[0]


def edit_url(expense_id):
    return f"/expenses/{expense_id}/edit"


def valid_form(expense_id, **overrides):
    row = fetch(expense_id)
    data = {
        "amount": f"{row['amount']:.2f}",
        "category": row["category"],
        "date": row["date"],
        "description": row["description"] or "",
    }
    data.update(overrides)
    return data


def post_edit(client, expense_id, **overrides):
    return client.post(edit_url(expense_id), data=valid_form(expense_id, **overrides))


def preset(name):
    for p in build_presets(date.today()):
        if p["label"] == name:
            return p
    raise AssertionError(f"preset {name!r} not found")


def stat_value(html, label):
    match = re.search(
        r'<span class="stat-label">\s*'
        + re.escape(label)
        + r'\s*</span>\s*<span class="stat-value">\s*([^<]*?)\s*</span>',
        html,
    )
    assert match, f"stat {label!r} not found on profile"
    return match.group(1)


def snapshot(expense_id):
    return dict(fetch(expense_id))


# ---------- auth guard ----------


class TestAuthGuard:
    def test_get_logged_out_redirects_to_login(self, client):
        response = client.get(edit_url(groceries_id()))
        assert response.status_code == 302
        assert response.headers["Location"].endswith("/login")

    def test_post_logged_out_redirects_and_changes_nothing(self, client):
        eid = groceries_id()
        before = snapshot(eid)
        response = client.post(edit_url(eid), data=valid_form(eid, amount="999"))
        assert response.status_code == 302
        assert response.headers["Location"].endswith("/login")
        assert snapshot(eid) == before

    def test_deleted_session_user_is_logged_out(self, client, new_user):
        user_id = new_user(client)
        conn = db.get_db()
        try:
            conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
            conn.commit()
        finally:
            conn.close()
        response = client.get(edit_url(groceries_id()))
        assert response.status_code == 302
        assert response.headers["Location"].endswith("/login")
        with client.session_transaction() as sess:
            assert "user_id" not in sess


# ---------- profile links ----------


class TestProfileLinks:
    def test_every_row_has_an_edit_link(self, client):
        login(client)
        html = client.get("/profile").get_data(as_text=True)
        ids = [r["id"] for r in db.get_user_expenses(demo_id())]
        assert len(ids) == 8
        for eid in ids:
            assert f'href="/expenses/{eid}/edit"' in html
        assert html.count('class="txn-edit"') == 8
        assert html.count('class="txn-row"') == 8

    def test_edit_link_has_descriptive_label(self, client):
        login(client)
        html = client.get("/profile").get_data(as_text=True)
        assert 'aria-label="Edit Weekly groceries on ' in html

    def test_actions_header_is_visually_hidden(self, client):
        login(client)
        html = client.get("/profile").get_data(as_text=True)
        assert '<span class="visually-hidden">Actions</span>' in html

    def test_empty_state_spans_five_columns(self, client, new_user):
        new_user(client)
        html = client.get("/profile").get_data(as_text=True)
        assert 'colspan="5"' in html
        assert 'colspan="4"' not in html


# ---------- edit form ----------


class TestEditForm:
    def test_prefills_stored_values(self, client):
        login(client)
        eid = groceries_id()
        row = fetch(eid)
        response = client.get(edit_url(eid))
        assert response.status_code == 200
        html = response.get_data(as_text=True)
        assert re.search(r'value="450(?:\.00)?"', html)
        assert '<option value="Food" selected>' in html
        assert f'value="{row["date"]}"' in html
        assert 'value="Weekly groceries"' in html

    def test_form_chrome(self, client):
        login(client)
        eid = groceries_id()
        html = client.get(edit_url(eid)).get_data(as_text=True)
        assert "Edit expense" in html
        assert f'action="/expenses/{eid}/edit"' in html
        assert "Save changes" in html
        assert re.search(r'href="/profile"[^>]*>Cancel<', html) or (
            'href="/profile">Cancel' in html
        )
        assert f'max="{TODAY_ISO}"' in html
        assert "₹" in html
        assert "$" not in html

    def test_null_description_prefills_empty(self, client, add_expense):
        login(client)
        eid = add_expense(demo_id(), 100, "Other", TODAY_ISO, None)
        html = client.get(edit_url(eid)).get_data(as_text=True)
        assert re.search(r'name="description"[^>]*value=""', html, re.S)

    def test_decimal_amount_prefills_two_places(self, client):
        login(client)
        eid = query_one(
            "SELECT id FROM expenses WHERE description = 'Dinner with friends'"
        )["id"]
        html = client.get(edit_url(eid)).get_data(as_text=True)
        assert 'value="320.50"' in html


# ---------- successful edits ----------


class TestSuccessfulEdit:
    def test_amount_change_updates_profile(self, client):
        login(client)
        eid = groceries_id()
        response = post_edit(client, eid, amount="500")
        assert response.status_code == 302
        assert response.headers["Location"].endswith("/profile")
        assert fetch(eid)["amount"] == 500
        html = client.get("/profile").get_data(as_text=True)
        assert "₹500.00" in html
        assert "₹6,850.50" in html
        assert stat_value(html, "Transactions") == "8"

    def test_category_change_moves_category_totals(self, client):
        login(client)
        uid = demo_id()

        def totals():
            return {r["category"]: r["total"] for r in db.get_category_totals(uid)}

        before = totals()
        post_edit(client, groceries_id(), category="Transport")
        after = totals()
        assert after["Food"] == pytest.approx(before["Food"] - 450)
        assert after["Transport"] == pytest.approx(before["Transport"] + 450)

    def test_date_change_moves_row_between_presets(self, client):
        login(client)
        eid = groceries_id()
        last = preset("Last month")
        this = preset("This month")
        post_edit(client, eid, date=last["end"])
        this_html = client.get(
            f"/profile?start={this['start']}&end={this['end']}"
        ).get_data(as_text=True)
        last_html = client.get(
            f"/profile?start={last['start']}&end={last['end']}"
        ).get_data(as_text=True)
        assert "Weekly groceries" not in this_html
        assert "Weekly groceries" in last_html

    def test_blank_description_stores_null(self, client):
        login(client)
        eid = groceries_id()
        post_edit(client, eid, description="   ")
        assert fetch(eid)["description"] is None
        html = client.get("/profile").get_data(as_text=True)
        assert f'href="/expenses/{eid}/edit"' in html

    def test_unchanged_round_trip(self, client):
        login(client)
        eid = groceries_id()
        before = snapshot(eid)
        response = post_edit(client, eid)
        assert response.status_code == 302
        assert snapshot(eid) == before


# ---------- validation ----------

INVALID_CASES = [
    ({"amount": ""}, AMOUNT_ERROR),
    ({"amount": "0"}, AMOUNT_ERROR),
    ({"amount": "-5"}, AMOUNT_ERROR),
    ({"amount": "abc"}, AMOUNT_ERROR),
    ({"amount": "nan"}, AMOUNT_ERROR),
    ({"amount": "inf"}, AMOUNT_ERROR),
    ({"amount": "12.345"}, AMOUNT_ERROR),
    ({"amount": "10000001"}, AMOUNT_ERROR),
    ({"category": ""}, CATEGORY_ERROR),
    ({"category": "Crypto"}, CATEGORY_ERROR),
    ({"date": ""}, DATE_ERROR),
    ({"date": "2026-02-30"}, DATE_ERROR),
    ({"date": "not-a-date"}, DATE_ERROR),
    ({"date": TOMORROW_ISO}, DATE_ERROR),
    ({"description": "a" * 201}, DESCRIPTION_ERROR),
]


class TestValidation:
    @pytest.mark.parametrize("overrides,message", INVALID_CASES)
    def test_invalid_input_rerenders_and_changes_nothing(
        self, client, overrides, message
    ):
        login(client)
        eid = groceries_id()
        before = snapshot(eid)
        response = post_edit(client, eid, **overrides)
        assert response.status_code == 200
        html = response.get_data(as_text=True)
        assert message in html
        assert f'max="{TODAY_ISO}"' in html
        assert snapshot(eid) == before

    def test_submitted_values_are_kept(self, client):
        login(client)
        eid = groceries_id()
        html = post_edit(client, eid, amount="abc", description="Typo here").get_data(
            as_text=True
        )
        assert 'value="abc"' in html
        assert 'value="Typo here"' in html


# ---------- ownership ----------


class TestOwnership:
    def test_missing_id_is_404(self, client):
        login(client)
        assert client.get(edit_url(99999)).status_code == 404
        response = client.post(
            edit_url(99999),
            data={"amount": "1", "category": "Food", "date": TODAY_ISO},
        )
        assert response.status_code == 404

    def test_other_users_expense_is_404(self, client, new_user):
        eid = groceries_id()
        before = snapshot(eid)
        new_user(client)
        assert client.get(edit_url(eid)).status_code == 404
        assert (
            client.post(edit_url(eid), data=valid_form(eid, amount="1")).status_code
            == 404
        )
        # An invalid POST must not reveal the expense exists either.
        assert (
            client.post(edit_url(eid), data=valid_form(eid, amount="abc")).status_code
            == 404
        )
        assert snapshot(eid) == before

    def test_user_id_in_form_is_ignored(self, client):
        other_id = db.create_user("Other Person", "other@example.com", "pw123456")
        login(client)
        eid = groceries_id()
        post_edit(client, eid, amount="510", user_id=str(other_id))
        row = fetch(eid)
        assert row["user_id"] == demo_id()
        assert row["amount"] == 510


# ---------- integrity ----------


class TestIntegrity:
    def test_edit_keeps_created_at_owner_and_row_count(self, client):
        login(client)
        eid = groceries_id()
        before = snapshot(eid)
        count = expense_count()
        post_edit(client, eid, amount="777", description="Changed")
        after = snapshot(eid)
        assert after["created_at"] == before["created_at"]
        assert after["user_id"] == before["user_id"]
        assert expense_count() == count

    def test_row_vanishing_before_update_is_404(self, client, monkeypatch):
        login(client)
        monkeypatch.setattr(app_module, "update_expense", lambda *a, **k: 0)
        assert post_edit(client, groceries_id()).status_code == 404


# ---------- db helpers ----------


class TestDbHelpers:
    def test_get_expense_by_id_scopes_to_owner(self, app):
        eid = groceries_id()
        owner = demo_id()
        other = db.create_user("Other Person", "other@example.com", "pw123456")
        assert db.get_expense_by_id(eid, owner)["description"] == "Weekly groceries"
        assert db.get_expense_by_id(eid, other) is None
        assert db.get_expense_by_id(99999, owner) is None

    def test_update_expense_returns_rowcount(self, app):
        eid = groceries_id()
        owner = demo_id()
        other = db.create_user("Other Person", "other@example.com", "pw123456")
        assert db.update_expense(eid, other, 1, "Food", TODAY_ISO, None) == 0
        assert db.update_expense(99999, owner, 1, "Food", TODAY_ISO, None) == 0
        assert db.update_expense(eid, owner, 12.5, "Health", TODAY_ISO, "New") == 1
        row = fetch(eid)
        assert (row["amount"], row["category"], row["description"]) == (
            12.5,
            "Health",
            "New",
        )


# ---------- static checks and stubs ----------


class TestStatic:
    def test_edit_template_rules(self):
        html = read_file("templates", "edit_expense.html")
        assert html.lstrip().startswith('{% extends "base.html" %}')
        assert not HEX_COLOUR.search(html)
        for banned in ('href="/', 'action="/', "style=", "<style", "$"):
            assert banned not in html, f"{banned!r} found in edit_expense.html"

    def test_css_has_no_hex(self):
        assert not HEX_COLOUR.search(read_file("static", "css", "profile.css"))

    def test_delete_stub_unchanged(self, client):
        login(client)
        response = client.get("/expenses/1/delete")
        assert "coming in Step 9" in response.get_data(as_text=True)
