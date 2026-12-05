import database.db as db


def login_demo(client):
    client.post("/login", data={"email": "demo@spendly.com", "password": "demo123"})


def get_profile_html(client):
    response = client.get("/profile")
    assert response.status_code == 200
    return response.get_data(as_text=True)


def test_demo_user_sees_all_seeded_transactions_newest_first(client):
    login_demo(client)
    html = get_profile_html(client)

    assert html.count('class="txn-row"') == 8
    expected_order = [
        "Gift wrapping and cards",
        "Dinner with friends",
        "New shoes",
        "Movie night",
        "Pharmacy",
        "Electricity bill",
        "Metro card recharge",
        "Weekly groceries",
    ]
    positions = [html.index(desc) for desc in expected_order]
    assert positions == sorted(positions)


def test_transaction_date_is_formatted(client, add_expense):
    add_expense(1, 99, "Food", "2026-03-07", "Fixed date")
    login_demo(client)
    html = get_profile_html(client)

    assert "Fixed date" in html
    assert "07 Mar 2026" in html


def test_same_date_higher_id_appears_first(client, add_expense):
    first_id = add_expense(1, 10, "Food", "2030-01-01", "Earlier insert")
    second_id = add_expense(1, 20, "Food", "2030-01-01", "Later insert")
    assert second_id > first_id

    login_demo(client)
    html = get_profile_html(client)

    assert html.index("Later insert") < html.index("Earlier insert")


def test_new_user_sees_empty_state(client, new_user):
    new_user(client)
    html = get_profile_html(client)

    assert "No expenses yet." in html
    assert html.count('class="txn-row"') == 0


def test_other_users_expenses_not_shown(client, add_expense):
    other_id = db.create_user("Ravi Kumar", "ravi@example.com", "password123")
    add_expense(other_id, 500, "Shopping", "2030-02-02", "Ravi private purchase")

    login_demo(client)
    html = get_profile_html(client)

    assert "Ravi private purchase" not in html
    assert html.count('class="txn-row"') == 8
