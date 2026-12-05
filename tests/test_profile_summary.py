import pytest

import database.db as db
from database.db import get_expense_summary


def login_demo(client):
    client.post("/login", data={"email": "demo@spendly.com", "password": "demo123"})


def test_get_expense_summary_for_demo_user(app):
    summary = get_expense_summary(1)
    assert summary["total_spent"] == pytest.approx(6800.50)
    assert summary["transaction_count"] == 8
    assert summary["top_category"] == "Shopping"


def test_profile_shows_demo_summary(client):
    login_demo(client)
    html = client.get("/profile").get_data(as_text=True)
    assert '<span class="stat-value">₹6,800.50</span>' in html
    assert '<span class="stat-value">8</span>' in html
    assert '<span class="stat-value">Shopping</span>' in html


def test_profile_shows_empty_summary_for_new_user(client, new_user):
    new_user(client)
    html = client.get("/profile").get_data(as_text=True)
    assert '<span class="stat-value">₹0.00</span>' in html
    assert '<span class="stat-value">0</span>' in html
    assert '<span class="stat-value">—</span>' in html


def test_other_users_expenses_do_not_affect_demo_summary(client, add_expense):
    other_id = db.create_user("Other User", "other@example.com", "password123")
    add_expense(other_id, 99999.00, "Travel", "2026-05-01")

    summary = get_expense_summary(1)
    assert summary["total_spent"] == pytest.approx(6800.50)
    assert summary["transaction_count"] == 8
    assert summary["top_category"] == "Shopping"

    login_demo(client)
    html = client.get("/profile").get_data(as_text=True)
    assert '<span class="stat-value">₹6,800.50</span>' in html
    assert '<span class="stat-value">8</span>' in html
    assert '<span class="stat-value">Shopping</span>' in html
