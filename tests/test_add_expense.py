import os
import re
from datetime import date, timedelta

import pytest

import database.db as db
from app import EXPENSE_CATEGORIES, build_presets, validate_expense_form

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


def expense_count():
    conn = db.get_db()
    try:
        return conn.execute("SELECT COUNT(*) FROM expenses").fetchone()[0]
    finally:
        conn.close()


def latest_expense():
    conn = db.get_db()
    try:
        return conn.execute(
            "SELECT * FROM expenses ORDER BY id DESC LIMIT 1"
        ).fetchone()
    finally:
        conn.close()


def valid_form(**overrides):
    data = {
        "amount": "499.99",
        "category": "Food",
        "date": TODAY_ISO,
        "description": "Lunch",
    }
    data.update(overrides)
    return data


def add_url():
    return "/expenses/add"


def post_expense(client, **overrides):
    return client.post(add_url(), data=valid_form(**overrides))


def preset(name):
    for p in build_presets(date.today()):
        if p["label"] == name:
            return p
    raise AssertionError(f"preset {name!r} not found")


def stat_value(html, label):
    match = re.search(
        r'<span class="stat-label">\s*' + re.escape(label)
        + r'\s*</span>\s*<span class="stat-value">\s*([^<]*?)\s*</span>',
        html,
    )
    assert match, f"stat {label!r} not found on profile"
    return match.group(1)


# ---------- auth guard ----------

class TestAuthGuard:
    def test_get_logged_out_redirects_to_login(self, client):
        response = client.get(add_url())
        assert response.status_code == 302
        assert response.headers["Location"].endswith("/login")

    def test_post_logged_out_redirects_and_inserts_nothing(self, client):
        before = expense_count()
        response = post_expense(client)
        assert response.status_code == 302
        assert response.headers["Location"].endswith("/login")
        assert expense_count() == before, "logged-out POST must not insert"

    @pytest.mark.parametrize("method", ["get", "post"])
    def test_stale_session_clears_and_redirects(self, client, method):
        with client.session_transaction() as sess:
            sess["user_id"] = 9999
            sess["user_name"] = "Ghost"
        before = expense_count()
        if method == "get":
            response = client.get(add_url())
        else:
            response = post_expense(client)
        assert response.status_code == 302
        assert response.headers["Location"].endswith("/login")
        with client.session_transaction() as sess:
            assert "user_id" not in sess, "stale session should be cleared"
        assert expense_count() == before


# ---------- form rendering ----------

class TestFormRendering:
    def test_get_returns_200_with_fields(self, client):
        login(client)
        response = client.get(add_url())
        assert response.status_code == 200
        html = response.get_data(as_text=True)
        assert "Add an expense" in html
        for name in ("amount", "category", "date", "description"):
            assert f'name="{name}"' in html, f"missing field {name}"
            assert f'for="{name}"' in html, f"missing label for {name}"

    def test_form_posts_to_add_expense(self, client):
        login(client)
        html = client.get(add_url()).get_data(as_text=True)
        assert re.search(r'<form[^>]*method="post"', html)
        assert re.search(r'<form[^>]*action="[^"]*/expenses/add"', html)

    def test_save_button_and_cancel_link(self, client):
        login(client)
        html = client.get(add_url()).get_data(as_text=True)
        assert "Save expense" in html
        assert "Cancel" in html
        assert re.search(r'<a[^>]*href="[^"]*/profile"[^>]*>\s*Cancel', html)

    def test_category_dropdown_lists_exactly_the_seven_categories(self, client):
        login(client)
        html = client.get(add_url()).get_data(as_text=True)
        select = re.search(
            r'<select[^>]*name="category"[^>]*>(.*?)</select>', html, re.S
        )
        assert select, "category select not found"
        options = re.findall(
            r'<option\s+value="([^"]*)"', select.group(1)
        )
        assert [o for o in options if o] == [
            "Food", "Transport", "Bills", "Health",
            "Entertainment", "Shopping", "Other",
        ]
        assert "Choose a category" in select.group(1)

    def test_exported_categories_constant(self):
        assert EXPENSE_CATEGORIES == [
            "Food", "Transport", "Bills", "Health",
            "Entertainment", "Shopping", "Other",
        ]

    def test_date_defaults_to_today_with_max(self, client):
        login(client)
        html = client.get(add_url()).get_data(as_text=True)
        date_input = re.search(r'<input[^>]*name="date"[^>]*>', html, re.S)
        assert date_input, "date input not found"
        tag = date_input.group(0)
        assert f'value="{TODAY_ISO}"' in tag
        assert f'max="{TODAY_ISO}"' in tag

    def test_amount_field_has_rupee_prefix(self, client):
        login(client)
        html = client.get(add_url()).get_data(as_text=True)
        assert "₹" in html
        assert "$" not in html

    def test_css_is_linked(self, client):
        login(client)
        html = client.get(add_url()).get_data(as_text=True)
        assert "css/add_expense.css" in html


# ---------- happy path ----------

class TestCreateExpense:
    def test_valid_post_redirects_to_profile(self, client):
        login(client)
        response = post_expense(client)
        assert response.status_code == 302
        assert response.headers["Location"].endswith("/profile")

    def test_new_expense_appears_first_on_profile(self, client):
        login(client)
        post_expense(client)
        html = client.get("/profile").get_data(as_text=True)
        first_row = html.split('class="txn-row"', 2)[1]
        assert "₹499.99" in first_row, "new expense should be the top row"

    def test_totals_and_count_update(self, client):
        login(client)
        before = client.get("/profile").get_data(as_text=True)
        assert stat_value(before, "Total spent") == "₹6,800.50"
        assert stat_value(before, "Transactions") == "8"
        post_expense(client)
        after = client.get("/profile").get_data(as_text=True)
        assert stat_value(after, "Total spent") == "₹7,300.49"
        assert stat_value(after, "Transactions") == "9"

    def test_row_stored_for_session_user(self, client):
        login(client)
        before = expense_count()
        post_expense(client)
        assert expense_count() == before + 1
        row = latest_expense()
        assert row["user_id"] == 1
        assert row["amount"] == pytest.approx(499.99)
        assert row["category"] == "Food"
        assert row["date"] == TODAY_ISO
        assert row["description"] == "Lunch"

    def test_blank_description_stored_as_null(self, client):
        login(client)
        response = post_expense(client, description="")
        assert response.status_code == 302
        assert latest_expense()["description"] is None
        html = client.get("/profile").get_data(as_text=True)
        assert "₹499.99" in html

    def test_whitespace_description_stored_as_null(self, client):
        login(client)
        post_expense(client, description="    ")
        assert latest_expense()["description"] is None

    def test_description_is_stripped(self, client):
        login(client)
        post_expense(client, description="  Dinner  ")
        assert latest_expense()["description"] == "Dinner"

    def test_description_of_exactly_200_chars_is_accepted(self, client):
        login(client)
        response = post_expense(client, description="a" * 200)
        assert response.status_code == 302
        assert len(latest_expense()["description"]) == 200


# ---------- ownership ----------

class TestOwnership:
    def test_form_user_id_is_ignored(self, client, new_user):
        other_id = db.create_user("Other Person", "other@example.com", "pw123456")
        other_before = db.get_expense_summary(other_id)
        demo_id = new_user(client, name="Asha Rao", email="asha@example.com",
                           password="password123")
        response = client.post(
            add_url(), data=valid_form(user_id=str(other_id))
        )
        assert response.status_code == 302
        assert latest_expense()["user_id"] == demo_id
        assert db.get_expense_summary(other_id) == other_before, (
            "other user's totals must not change"
        )

    def test_new_expense_not_visible_to_other_user(self, client, new_user):
        new_user(client)
        post_expense(client, description="Private")
        client.get("/logout")
        login(client)
        html = client.get("/profile").get_data(as_text=True)
        assert "₹6,800.50" in html
        assert "Private" not in html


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
    def test_invalid_input_rerenders_with_error_and_no_insert(
        self, client, overrides, message
    ):
        login(client)
        before = expense_count()
        response = post_expense(client, **overrides)
        assert response.status_code == 200, "invalid input should re-render"
        html = response.get_data(as_text=True)
        assert message in html, f"expected error {message!r}"
        assert expense_count() == before, "invalid input must not insert"

    @pytest.mark.parametrize("overrides,message", INVALID_CASES)
    def test_invalid_input_shows_only_one_error(self, client, overrides, message):
        login(client)
        html = post_expense(client, **overrides).get_data(as_text=True)
        others = [
            m for m in (AMOUNT_ERROR, CATEGORY_ERROR, DATE_ERROR,
                        DESCRIPTION_ERROR) if m != message
        ]
        for other in others:
            assert other not in html, f"unexpected extra error {other!r}"

    @pytest.mark.parametrize("overrides", [
        {"amount": "12.345"},
        {"amount": "abc"},
        {"category": "Crypto", "description": "Keep me"},
        {"date": "not-a-date"},
        {"description": "a" * 201},
    ])
    def test_submitted_values_are_kept(self, client, overrides):
        login(client)
        data = valid_form(**overrides)
        html = client.post(add_url(), data=data).get_data(as_text=True)
        for key, value in data.items():
            if key == "category" and value not in EXPENSE_CATEGORIES:
                continue
            assert f'value="{value}"' in html, f"{key} not kept in form"

    def test_selected_category_is_kept(self, client):
        login(client)
        html = post_expense(
            client, category="Health", amount="0"
        ).get_data(as_text=True)
        assert re.search(r'<option[^>]*value="Health"[^>]*selected', html), (
            "selected category should be preserved"
        )

    def test_first_error_follows_field_order(self, client):
        login(client)
        response = client.post(add_url(), data={
            "amount": "0", "category": "", "date": "bad", "description": "a" * 300,
        })
        html = response.get_data(as_text=True)
        assert AMOUNT_ERROR in html
        assert CATEGORY_ERROR not in html
        assert DATE_ERROR not in html

    def test_sql_injection_in_description_is_stored_literally(self, client):
        login(client)
        payload = "x'); DROP TABLE expenses;--"
        response = post_expense(client, description=payload)
        assert response.status_code == 302
        assert latest_expense()["description"] == payload
        assert expense_count() == 9

    def test_sql_injection_in_category_is_rejected(self, client):
        login(client)
        before = expense_count()
        response = post_expense(client, category="Food'; DROP TABLE expenses;--")
        assert response.status_code == 200
        assert CATEGORY_ERROR in response.get_data(as_text=True)
        assert expense_count() == before

    def test_today_is_accepted(self, client):
        login(client)
        assert post_expense(client, date=TODAY_ISO).status_code == 302

    @pytest.mark.parametrize("amount", ["0.01", "10000000", "5", "12.5", "12.34"])
    def test_boundary_amounts_accepted(self, client, amount):
        login(client)
        response = post_expense(client, amount=amount)
        assert response.status_code == 302, f"{amount} should be accepted"


# ---------- date filter integration ----------

class TestDateFilterIntegration:
    def test_last_month_expense_only_in_last_month_preset(self, client):
        login(client)
        last = preset("Last month")
        this = preset("This month")
        response = post_expense(
            client, date=last["end"], amount="123.00", description="Old one"
        )
        assert response.status_code == 302

        last_html = client.get(
            "/profile", query_string={"start": last["start"], "end": last["end"]}
        ).get_data(as_text=True)
        assert "Old one" in last_html
        assert "₹123.00" in last_html

        this_html = client.get(
            "/profile", query_string={"start": this["start"], "end": this["end"]}
        ).get_data(as_text=True)
        assert "Old one" not in this_html
        assert stat_value(this_html, "Total spent") == "₹6,800.50"
        assert stat_value(this_html, "Transactions") == "8"


# ---------- profile entry point and stubs ----------

class TestProfileAndStubs:
    def test_profile_links_to_add_expense(self, client):
        login(client)
        html = client.get("/profile").get_data(as_text=True)
        assert re.search(r'href="[^"]*/expenses/add"', html)
        assert "Add expense" in html

    def test_empty_profile_invites_first_expense(self, client, new_user):
        new_user(client)
        html = client.get("/profile").get_data(as_text=True)
        assert "No expenses yet." in html
        assert re.search(r'href="[^"]*/expenses/add"', html)

    def test_edit_stub_unchanged(self, client):
        login(client)
        response = client.get("/expenses/1/edit")
        assert "coming in Step 8" in response.get_data(as_text=True)

    def test_delete_stub_unchanged(self, client):
        login(client)
        response = client.get("/expenses/1/delete")
        assert "coming in Step 9" in response.get_data(as_text=True)


# ---------- static checks ----------

class TestStaticChecks:
    @pytest.mark.parametrize("parts", [
        ("templates", "add_expense.html"),
        ("static", "css", "add_expense.css"),
        ("static", "css", "profile.css"),
    ])
    def test_no_hex_colours(self, parts):
        assert not HEX_COLOUR.search(read_file(*parts)), (
            f"hex colour found in {'/'.join(parts)}"
        )

    @pytest.mark.parametrize("parts", [
        ("templates", "add_expense.html"),
        ("templates", "profile.html"),
    ])
    def test_templates_have_no_hardcoded_urls_or_inline_styles(self, parts):
        source = read_file(*parts)
        assert 'href="/' not in source
        assert 'action="/' not in source
        assert "style=" not in source
        assert "<style" not in source

    def test_add_expense_template_extends_base_and_uses_rupees(self):
        source = read_file("templates", "add_expense.html")
        assert "extends" in source and "base.html" in source
        assert "$" not in source


# ---------- db helper ----------

class TestCreateExpenseHelper:
    def test_returns_id_and_persists(self, app):
        expense_id = db.create_expense(1, 10.5, "Bills", TODAY_ISO, "Power")
        assert isinstance(expense_id, int)
        row = latest_expense()
        assert row["id"] == expense_id
        assert row["description"] == "Power"

    def test_description_defaults_to_null(self, app):
        db.create_expense(1, 10.5, "Bills", TODAY_ISO)
        assert latest_expense()["description"] is None

    def test_unknown_user_raises_integrity_error(self, app):
        import sqlite3
        with pytest.raises(sqlite3.IntegrityError):
            db.create_expense(9999, 10.5, "Bills", TODAY_ISO)


# ---------- pure validator ----------

class TestValidateExpenseForm:
    FIXED_TODAY = date(2026, 12, 8)

    def form(self, **overrides):
        data = {"amount": "10", "category": "Food",
                "date": "2026-12-08", "description": "ok"}
        data.update(overrides)
        return data

    def test_valid_form_returns_clean_values(self):
        values, error = validate_expense_form(self.form(amount="499.99"),
                                              self.FIXED_TODAY)
        assert error is None
        assert values["amount"] == pytest.approx(499.99)
        assert isinstance(values["amount"], float)
        assert values["category"] == "Food"
        assert values["date"] == "2026-12-08"
        assert values["description"] == "ok"

    def test_blank_description_becomes_none(self):
        values, error = validate_expense_form(self.form(description="  "),
                                              self.FIXED_TODAY)
        assert error is None
        assert values["description"] is None

    def test_today_accepted_and_tomorrow_rejected(self):
        _, ok = validate_expense_form(self.form(date="2026-12-08"),
                                      self.FIXED_TODAY)
        _, bad = validate_expense_form(self.form(date="2026-12-09"),
                                       self.FIXED_TODAY)
        assert ok is None
        assert bad == DATE_ERROR

    @pytest.mark.parametrize("overrides,message", INVALID_CASES[:4]
                             + INVALID_CASES[6:10] + [INVALID_CASES[-1]])
    def test_invalid_returns_expected_error(self, overrides, message):
        _, error = validate_expense_form(self.form(**overrides),
                                         self.FIXED_TODAY)
        assert error == message

    def test_missing_keys_do_not_crash(self):
        _, error = validate_expense_form({}, self.FIXED_TODAY)
        assert error == AMOUNT_ERROR


# ---------- review fixes ----------

class TestStrictAmountFormat:
    @pytest.mark.parametrize(
        "amount",
        ["1_0", "١٠", "+5", "1e3", "1E3", "5,00", "0x10", "--5"],
    )
    def test_odd_number_formats_rejected(self, client, amount):
        login(client)
        before = expense_count()
        response = post_expense(client, amount=amount)
        assert response.status_code == 200
        assert AMOUNT_ERROR in response.get_data(as_text=True)
        assert expense_count() == before

    @pytest.mark.parametrize(
        "amount,stored", [(".5", 0.5), ("5.", 5.0), (" 12.50 ", 12.5)]
    )
    def test_plain_decimal_forms_accepted(self, client, amount, stored):
        login(client)
        response = post_expense(client, amount=amount)
        assert response.status_code == 302
        assert latest_expense()["amount"] == stored


class TestUserDeletedDuringInsert:
    def test_integrity_error_clears_session_and_redirects(
        self, client, monkeypatch
    ):
        import sqlite3

        import app as app_module

        def fail(*args, **kwargs):
            raise sqlite3.IntegrityError("FOREIGN KEY constraint failed")

        login(client)
        monkeypatch.setattr(app_module, "create_expense", fail)
        response = post_expense(client)
        assert response.status_code == 302
        assert response.headers["Location"].endswith("/login")
        with client.session_transaction() as sess:
            assert "user_id" not in sess


class TestCategorySelectStyle:
    def test_select_has_themed_chevron(self):
        css = read_file("static", "css", "add_expense.css")
        rule = css[css.index("select.form-input"):]
        rule = rule[:rule.index("}")]
        assert "appearance: none" in rule
        assert "background-image" in rule
        assert "var(--ink-muted)" in rule
