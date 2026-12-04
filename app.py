import os
import sqlite3

from flask import Flask, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash

from database.db import (
    create_user,
    get_db,
    get_user_by_email,
    init_db,
    seed_db,
)

app = Flask(__name__)
# Set SPENDLY_SECRET_KEY in production; the fallback is for local dev only.
app.secret_key = os.environ.get("SPENDLY_SECRET_KEY", "dev-only-insecure-key")
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

with app.app_context():
    init_db()
    seed_db()


# ------------------------------------------------------------------ #
# Routes                                                              #
# ------------------------------------------------------------------ #

@app.route("/")
def landing():
    return render_template("landing.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if session.get("user_id"):
        return redirect(url_for("profile"))
    if request.method == "GET":
        return render_template("register.html")

    name = request.form.get("name", "").strip()
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")

    error = None
    if not name:
        error = "Please enter your full name."
    elif "@" not in email or "." not in email.split("@", 1)[1]:
        error = "Please enter a valid email address."
    elif len(password) < 8:
        error = "Password must be at least 8 characters."
    elif get_user_by_email(email):
        error = "An account with this email already exists."

    if error is None:
        try:
            create_user(name, email, password)
        except sqlite3.IntegrityError:
            error = "An account with this email already exists."

    if error:
        return render_template(
            "register.html", error=error, name=name, email=email
        )
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("user_id"):
        return redirect(url_for("profile"))
    if request.method == "GET":
        return render_template("login.html")

    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")

    user = None
    if not email or not password:
        error = "Please enter your email and password."
    else:
        user = get_user_by_email(email)
        if user and check_password_hash(user["password_hash"], password):
            error = None
        else:
            error = "Invalid email or password."

    if error:
        return render_template("login.html", error=error, email=email)

    session.clear()
    session["user_id"] = user["id"]
    session["user_name"] = user["name"]
    return redirect(url_for("profile"))


@app.route("/terms")
def terms():
    return render_template("terms.html")


@app.route("/privacy")
def privacy():
    return render_template("privacy.html")


# Step 4: static profile data. Step 5 replaces these with DB queries.
# Figures mirror the seeded demo user (amounts in INR).
PROFILE_USER = {
    "name": "Demo User",
    "email": "demo@spendly.com",
    "initials": "DU",
    "member_since": "Nov 2026",
}

PROFILE_TRANSACTIONS = [
    {"date": "16 Nov 2026", "description": "Gift wrapping and cards",
     "category": "Other", "amount": 250.00},
    {"date": "14 Nov 2026", "description": "Dinner with friends",
     "category": "Food", "amount": 320.50},
    {"date": "12 Nov 2026", "description": "New shoes",
     "category": "Shopping", "amount": 2400.00},
    {"date": "10 Nov 2026", "description": "Movie night",
     "category": "Entertainment", "amount": 750.00},
    {"date": "08 Nov 2026", "description": "Pharmacy",
     "category": "Health", "amount": 600.00},
    {"date": "05 Nov 2026", "description": "Electricity bill",
     "category": "Bills", "amount": 1850.00},
    {"date": "03 Nov 2026", "description": "Metro card recharge",
     "category": "Transport", "amount": 180.00},
    {"date": "01 Nov 2026", "description": "Weekly groceries",
     "category": "Food", "amount": 450.00},
]

PROFILE_CATEGORIES = [
    {"name": "Shopping", "total": 2400.00, "percent": 35},
    {"name": "Bills", "total": 1850.00, "percent": 27},
    {"name": "Food", "total": 770.50, "percent": 11},
    {"name": "Entertainment", "total": 750.00, "percent": 11},
    {"name": "Health", "total": 600.00, "percent": 9},
    {"name": "Other", "total": 250.00, "percent": 4},
    {"name": "Transport", "total": 180.00, "percent": 3},
]

PROFILE_SUMMARY = {
    "total_spent": 6800.50,
    "transaction_count": len(PROFILE_TRANSACTIONS),
    "top_category": "Shopping",
}


@app.route("/profile")
def profile():
    if not session.get("user_id"):
        return redirect(url_for("login"))
    return render_template(
        "profile.html",
        user=PROFILE_USER,
        summary=PROFILE_SUMMARY,
        transactions=PROFILE_TRANSACTIONS,
        categories=PROFILE_CATEGORIES,
    )


# ------------------------------------------------------------------ #
# Placeholder routes — students will implement these                  #
# ------------------------------------------------------------------ #

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("landing"))


@app.route("/expenses/add")
def add_expense():
    return "Add expense — coming in Step 7"


@app.route("/expenses/<int:id>/edit")
def edit_expense(id):
    return "Edit expense — coming in Step 8"


@app.route("/expenses/<int:id>/delete")
def delete_expense(id):
    return "Delete expense — coming in Step 9"


if __name__ == "__main__":
    app.run(debug=True, port=5001)
