import database.db as db
from app import build_categories

DEMO_ID = 1


def login_demo(client):
    client.post("/login", data={"email": "demo@spendly.com", "password": "demo123"})


def test_demo_category_percents(app):
    with app.app_context():
        result = [(c["name"], c["percent"]) for c in build_categories(DEMO_ID)]
    assert result == [
        ("Shopping", 35),
        ("Bills", 27),
        ("Food", 11),
        ("Entertainment", 11),
        ("Health", 9),
        ("Other", 4),
        ("Transport", 3),
    ]


def test_demo_profile_html_shows_categories(client):
    login_demo(client)
    html = client.get("/profile").get_data(as_text=True)
    assert "₹770.50" in html
    assert html.count('class="category-bar"') == 7


def test_every_percent_is_int(app):
    with app.app_context():
        categories = build_categories(DEMO_ID)
    assert categories
    for c in categories:
        assert type(c["percent"]) is int


def test_new_user_sees_empty_state(client, new_user):
    new_user(client)
    html = client.get("/profile").get_data(as_text=True)
    assert "No spending to break down yet." in html
    assert 'class="category-bar"' not in html


def test_other_users_spending_is_isolated(app, add_expense):
    with app.app_context():
        before = build_categories(DEMO_ID)
        other_id = db.create_user("Ravi Kumar", "ravi@example.com", "password123")
        add_expense(other_id, 99999.0, "Travel", "2026-01-15")
        after = build_categories(DEMO_ID)
    assert "Travel" not in [c["name"] for c in after]
    assert [(c["name"], c["percent"]) for c in after] == [
        (c["name"], c["percent"]) for c in before
    ]


def test_zero_amount_expense_gives_zero_percent(app, add_expense):
    with app.app_context():
        user_id = db.create_user("Zero User", "zero@example.com", "password123")
        add_expense(user_id, 0, "Food", "2026-01-15")
        categories = build_categories(user_id)
    assert categories == [{"name": "Food", "total": 0.0, "percent": 0}]
