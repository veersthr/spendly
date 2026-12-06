"""Tests for Step 06: date-range filter on /profile.

Spec: .claude/specs/06-date-filter-profile-page.md
"""
import os
import re
from datetime import date

import pytest

import database.db as db
from app import (
    DATE_RANGE_ERROR, build_categories, build_presets, format_range_caption,
    parse_date_range,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ERROR_TEXT = DATE_RANGE_ERROR
DEMO = {"email": "demo@spendly.com", "password": "demo123"}


# --------------------------------------------------------------------------
# Helpers / fixtures
# --------------------------------------------------------------------------
def _text(response):
    return response.get_data(as_text=True)


def _login_demo(client):
    client.post("/login", data=DEMO)


@pytest.fixture
def filter_user(client, new_user, add_expense):
    """Logged-in user with expenses on 2026-10-15, 2026-11-05, 2026-11-20."""
    uid = new_user(client)
    add_expense(uid, 1111.00, "Bills", "2026-10-15", "oct-item")
    add_expense(uid, 300.00, "Shopping", "2026-11-05", "nov5-item")
    add_expense(uid, 100.00, "Food", "2026-11-20", "nov20-item")
    return uid


# --------------------------------------------------------------------------
# Auth guard
# --------------------------------------------------------------------------
class TestAuthGuard:
    @pytest.mark.parametrize("query", [
        "",
        "?start=2026-11-01&end=2026-11-30",
        "?start=garbage",
        "?start=&end=",
    ])
    def test_profile_logged_out_with_or_without_params_redirects_to_login(
            self, client, query):
        response = client.get("/profile" + query)
        assert response.status_code == 302, "Expected redirect when logged out"
        assert response.headers["Location"].endswith("/login"), (
            "Expected redirect to /login")


# --------------------------------------------------------------------------
# No filter: Step 5 behaviour unchanged
# --------------------------------------------------------------------------
class TestUnfiltered:
    def test_demo_profile_no_params_shows_step5_figures(self, client):
        _login_demo(client)
        response = client.get("/profile")
        body = _text(response)
        assert response.status_code == 200
        assert "₹6,800.50" in body, "Expected demo all-time total"
        assert "Shopping" in body, "Expected top category Shopping"
        assert ERROR_TEXT not in body
        assert ">Clear<" not in body, "Clear link only when a filter is active"

    def test_empty_start_and_end_behave_like_no_filter(self, client):
        _login_demo(client)
        plain = _text(client.get("/profile"))
        blank = client.get("/profile?start=&end=")
        body = _text(blank)
        assert blank.status_code == 200
        assert ERROR_TEXT not in body, "Blank params must not be an error"
        assert "₹6,800.50" in body
        assert "Showing" not in body and "From 0" not in body, (
            "No range caption expected for blank params")
        assert ("Showing" in plain) == ("Showing" in body)
        assert re.search(r'<a[^>]*aria-current="true"[^>]*>All time</a>', body)


# --------------------------------------------------------------------------
# Filter bar markup
# --------------------------------------------------------------------------
class TestFilterBar:
    def test_filter_bar_has_get_form_date_inputs_apply_and_presets(
            self, client):
        _login_demo(client)
        body = _text(client.get("/profile"))
        assert re.search(r'<form[^>]*method="get"', body, re.I), (
            "Expected a GET filter form")
        assert re.search(r'<input[^>]*type="date"[^>]*name="start"|'
                         r'<input[^>]*name="start"[^>]*type="date"', body)
        assert re.search(r'<input[^>]*type="date"[^>]*name="end"|'
                         r'<input[^>]*name="end"[^>]*type="date"', body)
        assert "<label" in body, "Expected labels for date inputs"
        assert "Apply" in body
        for label in ("This month", "Last month", "Last 3 months",
                      "All time"):
            assert label in body, f"Missing preset link: {label}"

    def test_filter_bar_sits_between_profile_card_and_stats(self, client):
        _login_demo(client)
        body = _text(client.get("/profile"))
        form_pos = body.find('name="start"')
        assert form_pos != -1
        assert body.find("demo@spendly.com") < form_pos, (
            "Profile card should come before the filter bar")


# --------------------------------------------------------------------------
# Range filtering through the page
# --------------------------------------------------------------------------
class TestRangeFiltering:
    def test_november_range_shows_only_november_expenses(
            self, client, filter_user):
        response = client.get("/profile?start=2026-11-01&end=2026-11-30")
        body = _text(response)
        assert response.status_code == 200
        assert "nov5-item" in body and "nov20-item" in body
        assert "oct-item" not in body, "October expense must be excluded"

    def test_november_range_summary_reflects_only_filtered_rows(
            self, client, filter_user):
        body = _text(client.get("/profile?start=2026-11-01&end=2026-11-30"))
        assert "₹400.00" in body, "Expected filtered total"
        assert "₹1,511.00" not in body, "All-time total must not appear"
        assert "Shopping" in body, "Expected Shopping as top category"
        assert "Bills" not in body, (
            "Category breakdown must exclude out-of-range categories")

    def test_both_bounds_are_inclusive(self, client, filter_user):
        body = _text(client.get("/profile?start=2026-11-05&end=2026-11-20"))
        assert "nov5-item" in body, "Expense on start date must be included"
        assert "nov20-item" in body, "Expense on end date must be included"
        assert "oct-item" not in body

    def test_single_day_range_returns_only_that_day(
            self, client, filter_user):
        body = _text(client.get("/profile?start=2026-11-05&end=2026-11-05"))
        assert "nov5-item" in body
        assert "nov20-item" not in body and "oct-item" not in body

    def test_start_only_is_open_ended_upwards(self, client, filter_user):
        body = _text(client.get("/profile?start=2026-11-01"))
        assert "nov5-item" in body and "nov20-item" in body
        assert "oct-item" not in body

    def test_end_only_is_open_ended_downwards(self, client, filter_user):
        body = _text(client.get("/profile?end=2026-10-31"))
        assert "oct-item" in body
        assert "nov5-item" not in body and "nov20-item" not in body
        assert "₹1,111.00" in body

    def test_no_match_range_shows_zero_totals_and_empty_states(
            self, client, filter_user):
        response = client.get("/profile?start=2020-01-01&end=2020-01-31")
        body = _text(response)
        assert response.status_code == 200
        assert "₹0.00" in body, "Expected zero total"
        assert "—" in body, "Expected dash for no top category"
        assert "No expenses in this date range." in body
        assert "No spending in this date range." in body

    def test_category_percent_uses_filtered_total(self, filter_user):
        cats = build_categories(filter_user, "2026-11-01", "2026-11-30")
        assert [(c["name"], c["percent"]) for c in cats] == [
            ("Shopping", 75), ("Food", 25)]

    def test_unfiltered_empty_state_not_used_for_filtered_empty_range(
            self, client, filter_user):
        body = _text(client.get("/profile?start=2020-01-01&end=2020-01-31"))
        assert ERROR_TEXT not in body

    def test_caption_shown_for_full_range(self, client, filter_user):
        body = _text(client.get("/profile?start=2026-11-01&end=2026-11-30"))
        assert "Showing 01 Nov 2026 – 30 Nov 2026" in body

    def test_caption_for_start_only(self, client, filter_user):
        body = _text(client.get("/profile?start=2026-11-01"))
        assert "From 01 Nov 2026" in body

    def test_caption_for_end_only(self, client, filter_user):
        body = _text(client.get("/profile?end=2026-10-31"))
        assert "Up to 31 Oct 2026" in body

    def test_date_inputs_prefilled_with_active_range(
            self, client, filter_user):
        body = _text(client.get("/profile?start=2026-11-01&end=2026-11-30"))
        assert 'value="2026-11-01"' in body
        assert 'value="2026-11-30"' in body

    def test_clear_link_present_when_filter_active_and_returns_all_time(
            self, client, filter_user):
        body = _text(client.get("/profile?start=2026-11-01&end=2026-11-30"))
        assert "Clear" in body, "Expected Clear link when filter active"
        assert 'href="/profile"' in body, "Clear must link to bare /profile"
        cleared = _text(client.get("/profile"))
        assert "oct-item" in cleared and "₹1,511.00" in cleared
        assert "Showing" not in cleared


# --------------------------------------------------------------------------
# Validation errors
# --------------------------------------------------------------------------
class TestInvalidRange:
    @pytest.mark.parametrize("query", [
        "?start=not-a-date",
        "?end=not-a-date",
        "?start=2026-02-30",
        "?start=2026-13-01",
        "?start=11/01/2026",
        "?start=2026-12-01&end=2026-11-01",
        "?start=2026-11-01&end=bad",
        "?start=%27%3B+DROP+TABLE+expenses%3B--",
    ])
    def test_invalid_range_returns_200_with_error_and_all_time_view(
            self, client, filter_user, query):
        response = client.get("/profile" + query)
        body = _text(response)
        assert response.status_code == 200, "Invalid range must not 400/500"
        assert ERROR_TEXT in body
        for desc in ("oct-item", "nov5-item", "nov20-item"):
            assert desc in body, "Expected fallback to all-time view"
        assert "₹1,511.00" in body

    def test_invalid_range_demo_falls_back_to_all_time_total(self, client):
        _login_demo(client)
        body = _text(client.get("/profile?start=2026-12-01&end=2026-11-01"))
        assert ERROR_TEXT in body
        assert "₹6,800.50" in body

    def test_valid_range_shows_no_error_message(self, client, filter_user):
        body = _text(client.get("/profile?start=2026-11-01&end=2026-11-30"))
        assert ERROR_TEXT not in body

    def test_injection_attempt_leaves_expenses_table_intact(
            self, client, filter_user):
        client.get("/profile?start=2026-11-01%27%3B+DROP+TABLE+expenses%3B--")
        assert len(db.get_user_expenses(filter_user)) == 3, (
            "Expenses must survive SQL injection attempts")


# --------------------------------------------------------------------------
# Presets
# --------------------------------------------------------------------------
class TestPresetsPage:
    def test_this_month_preset_links_first_of_month_to_today(self, client):
        _login_demo(client)
        today = date.today()
        start = today.replace(day=1).isoformat()
        end = today.isoformat()
        body = _text(client.get("/profile"))
        assert f'href="/profile?start={start}&amp;end={end}"' in body, (
            "This month preset link missing")

    def test_this_month_preset_marked_active_when_applied(self, client):
        _login_demo(client)
        today = date.today()
        url = (f"/profile?start={today.replace(day=1).isoformat()}"
               f"&end={today.isoformat()}")
        body = _text(client.get(url))
        assert re.search(
            r'<a[^>]*aria-current="true"[^>]*>This month</a>', body), (
            "This month preset must carry aria-current")
        assert not re.search(
            r'<a[^>]*aria-current="true"[^>]*>All time</a>', body)

    def test_no_preset_active_for_custom_range(self, client, filter_user):
        body = _text(client.get("/profile?start=2020-01-01&end=2020-01-02"))
        assert 'aria-current="true"' not in body


class TestBuildPresets:
    @staticmethod
    def _by_label(presets):
        return {p["label"]: p for p in presets}

    def test_returns_four_presets_with_expected_labels(self):
        presets = build_presets(date(2026, 11, 15))
        assert [p["label"] for p in presets] == [
            "This month", "Last month", "Last 3 months", "All time"]

    def test_this_month_is_first_of_month_to_today(self):
        p = self._by_label(build_presets(date(2026, 11, 15)))["This month"]
        assert (p["start"], p["end"]) == ("2026-11-01", "2026-11-15")

    def test_last_month_mid_year(self):
        p = self._by_label(build_presets(date(2026, 11, 15)))["Last month"]
        assert (p["start"], p["end"]) == ("2026-10-01", "2026-10-31")

    def test_last_month_across_year_boundary_from_january(self):
        p = self._by_label(build_presets(date(2026, 1, 15)))["Last month"]
        assert (p["start"], p["end"]) == ("2025-12-01", "2025-12-31")

    def test_last_month_handles_short_february(self):
        p = self._by_label(build_presets(date(2026, 3, 31)))["Last month"]
        assert (p["start"], p["end"]) == ("2026-02-01", "2026-02-28")

    def test_last_month_handles_leap_february(self):
        p = self._by_label(build_presets(date(2024, 3, 10)))["Last month"]
        assert (p["start"], p["end"]) == ("2024-02-01", "2024-02-29")

    def test_last_3_months_starts_two_months_before_current(self):
        p = self._by_label(build_presets(date(2026, 11, 15)))["Last 3 months"]
        assert (p["start"], p["end"]) == ("2026-09-01", "2026-11-15")

    @pytest.mark.parametrize("today,expected_start", [
        (date(2026, 1, 15), "2025-11-01"),
        (date(2026, 2, 28), "2025-12-01"),
        (date(2026, 3, 1), "2026-01-01"),
    ])
    def test_last_3_months_across_year_boundary(self, today, expected_start):
        p = self._by_label(build_presets(today))["Last 3 months"]
        assert p["start"] == expected_start
        assert p["end"] == today.isoformat()

    def test_all_time_has_no_bounds(self):
        p = self._by_label(build_presets(date(2026, 11, 15)))["All time"]
        assert p["start"] is None and p["end"] is None


class TestParseDateRange:
    def test_no_args_returns_no_bounds_no_error(self):
        assert parse_date_range({}) == (None, None, None)

    def test_blank_values_are_not_errors(self):
        assert parse_date_range({"start": "", "end": ""}) == (
            None, None, None)

    def test_valid_range_returned(self):
        start, end, error = parse_date_range(
            {"start": "2026-11-01", "end": "2026-11-30"})
        assert (str(start), str(end), error) == (
            "2026-11-01", "2026-11-30", None)

    def test_start_only(self):
        start, end, error = parse_date_range({"start": "2026-11-01"})
        assert str(start) == "2026-11-01" and end is None and error is None

    def test_equal_start_and_end_is_valid(self):
        _, _, error = parse_date_range(
            {"start": "2026-11-01", "end": "2026-11-01"})
        assert error is None

    def test_whitespace_is_trimmed(self):
        assert parse_date_range({"start": " 2026-11-01 "}) == (
            "2026-11-01", None, None)

    def test_unpadded_date_is_normalised(self):
        assert parse_date_range({"start": "2026-1-5"}) == (
            "2026-01-05", None, None)

    @pytest.mark.parametrize("args", [
        {"start": "nope"},
        {"end": "2026-02-30"},
        {"start": "2026-12-01", "end": "2026-11-01"},
    ])
    def test_invalid_returns_error_and_no_bounds(self, args):
        start, end, error = parse_date_range(args)
        assert error, "Expected an error message"
        assert start is None and end is None, "Must fall back to all time"


class TestFormatRangeCaption:
    @pytest.mark.parametrize("start,end,expected", [
        ("2026-11-01", "2026-11-30", "Showing 01 Nov 2026 – 30 Nov 2026"),
        ("2026-11-01", None, "From 01 Nov 2026"),
        (None, "2026-10-31", "Up to 31 Oct 2026"),
        (None, None, None),
    ])
    def test_caption(self, start, end, expected):
        assert format_range_caption(start, end) == expected


# --------------------------------------------------------------------------
# Query helpers (DB level)
# --------------------------------------------------------------------------
class TestQueryHelperBounds:
    def test_positional_user_id_only_still_works(self, app):
        assert db.get_expense_summary(1)["transaction_count"] == 8
        assert len(db.get_user_expenses(1)) == 8

    def test_get_user_expenses_no_bounds_returns_all(self, filter_user):
        assert len(db.get_user_expenses(filter_user)) == 3

    def test_get_user_expenses_both_bounds_inclusive(self, filter_user):
        rows = db.get_user_expenses(filter_user, "2026-11-05", "2026-11-20")
        assert [r["description"] for r in rows] == ["nov20-item", "nov5-item"]

    def test_get_user_expenses_start_only(self, filter_user):
        rows = db.get_user_expenses(filter_user, start_date="2026-11-06")
        assert [r["description"] for r in rows] == ["nov20-item"]

    def test_get_user_expenses_end_only(self, filter_user):
        rows = db.get_user_expenses(filter_user, end_date="2026-11-04")
        assert [r["description"] for r in rows] == ["oct-item"]

    def test_get_user_expenses_empty_range_returns_empty(self, filter_user):
        assert len(db.get_user_expenses(
            filter_user, "2030-01-01", "2030-12-31")) == 0

    def test_get_expense_summary_respects_range(self, filter_user):
        s = db.get_expense_summary(filter_user, "2026-11-01", "2026-11-30")
        assert s["total_spent"] == pytest.approx(400.00)
        assert s["transaction_count"] == 2
        assert s["top_category"] == "Shopping"

    def test_get_expense_summary_top_category_respects_range(
            self, filter_user):
        all_time = db.get_expense_summary(filter_user)
        assert all_time["top_category"] == "Bills"
        ranged = db.get_expense_summary(filter_user, "2026-11-01", None)
        assert ranged["top_category"] == "Shopping"

    def test_get_expense_summary_empty_range(self, filter_user):
        s = db.get_expense_summary(filter_user, "2030-01-01", "2030-01-31")
        assert s["total_spent"] == 0
        assert s["transaction_count"] == 0
        assert s["top_category"] is None

    def test_get_category_totals_respects_range(self, filter_user):
        rows = db.get_category_totals(filter_user, "2026-11-01", "2026-11-30")
        assert [r["category"] for r in rows] == ["Shopping", "Food"]

    def test_category_grand_total_uses_filtered_bounds(self, filter_user):
        rows = db.get_category_totals(filter_user, "2026-11-01", "2026-11-30")
        assert all(r["grand_total"] == pytest.approx(400.00) for r in rows), (
            "grand_total must be the filtered total")
        shares = {r["category"]: r["total"] / r["grand_total"] * 100
                  for r in rows}
        assert shares["Shopping"] == pytest.approx(75.0)
        assert sum(shares.values()) == pytest.approx(100.0)

    def test_category_grand_total_unfiltered_is_all_time(self, filter_user):
        rows = db.get_category_totals(filter_user)
        assert all(r["grand_total"] == pytest.approx(1511.00) for r in rows)

    def test_helpers_treat_date_value_as_data_not_sql(self, filter_user):
        payload = "2026-11-01'; DROP TABLE expenses;--"
        db.get_user_expenses(filter_user, payload, None)
        db.get_expense_summary(filter_user, None, payload)
        db.get_category_totals(filter_user, payload, payload)
        assert len(db.get_user_expenses(filter_user)) == 3, (
            "Expenses table must be intact")


# --------------------------------------------------------------------------
# User isolation
# --------------------------------------------------------------------------
class TestUserIsolation:
    def test_other_users_expenses_in_range_not_shown_to_demo(
            self, client, add_expense, new_user):
        other = db.create_user("Other Person", "other@example.com", "pw12345")
        add_expense(other, 9999.99, "Travel", "2026-11-05", "other-secret")
        _login_demo(client)
        body = _text(client.get("/profile?start=2026-11-01&end=2026-11-30"))
        assert "other-secret" not in body
        assert "9,999.99" not in body

    def test_helpers_never_widen_scope_to_other_users(
            self, filter_user, add_expense):
        other = db.create_user("Other Person", "other@example.com", "pw12345")
        add_expense(other, 9999.99, "Travel", "2026-11-05", "other-secret")
        rows = db.get_user_expenses(filter_user, "2026-11-01", "2026-11-30")
        assert "other-secret" not in [r["description"] for r in rows]
        summary = db.get_expense_summary(
            filter_user, "2026-11-01", "2026-11-30")
        assert summary["total_spent"] == pytest.approx(400.00)
        cats = db.get_category_totals(filter_user, "2026-11-01", "2026-11-30")
        assert "Travel" not in [r["category"] for r in cats]
        assert all(r["grand_total"] == pytest.approx(400.00) for r in cats)


# --------------------------------------------------------------------------
# Profile card unaffected
# --------------------------------------------------------------------------
class TestProfileCardUnaffected:
    @pytest.mark.parametrize("query", [
        "?start=2026-11-01&end=2026-11-30",
        "?start=2020-01-01&end=2020-01-02",
        "?start=bad",
    ])
    def test_profile_card_identity_same_when_filtered(
            self, client, filter_user, query):
        body = _text(client.get("/profile" + query))
        assert "Asha Rao" in body
        assert "asha@example.com" in body
        assert "AR" in body, "Expected initials"
        assert "Member since" in body

    def test_profile_card_markup_identical_filtered_or_not(
            self, client, filter_user):
        def card(html):
            match = re.search(
                r'<div class="profile-card">.*?</div>\s*</div>', html, re.S)
            assert match
            return match.group(0)
        plain = _text(client.get("/profile"))
        filtered = _text(client.get("/profile?start=2020-01-01&end=2020-01-02"))
        assert card(plain) == card(filtered)


# --------------------------------------------------------------------------
# Static asset hygiene
# --------------------------------------------------------------------------
class TestAssetHygiene:
    HEX = re.compile(r"#[0-9a-fA-F]{3}\b|#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{8}\b")

    def _read(self, *parts):
        with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
            return fh.read()

    def test_profile_css_has_no_hardcoded_hex_colours(self):
        css = self._read("static", "css", "profile.css")
        assert not self.HEX.findall(css), "Use CSS variables, not hex"

    def test_profile_template_has_no_hardcoded_hex_colours(self):
        html = self._read("templates", "profile.html")
        assert not self.HEX.findall(html), "No hex colours in template"

    def test_profile_template_has_no_hardcoded_internal_urls(self):
        html = self._read("templates", "profile.html")
        assert not re.search(r'(href|action)\s*=\s*"/', html), (
            "Use url_for() for internal links")

    def test_profile_template_has_no_inline_style_tags(self):
        html = self._read("templates", "profile.html")
        assert "<style" not in html.lower()
        assert "style=" not in html, "No inline styles"

    def test_profile_template_uses_rupees_only(self):
        assert "$" not in self._read("templates", "profile.html")
