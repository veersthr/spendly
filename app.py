import os
import sqlite3
from datetime import datetime

from flask import Flask, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash

from database.db import (
    create_user,
    get_category_totals,
    get_db,
    get_expense_summary,
    get_user_by_email,
    get_user_by_id,
    get_user_expenses,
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


def build_user(row):
    """Shape a users row for the profile card."""
    words = (row["name"] or "").split()
    if not words:
        initials = "?"
    elif len(words) == 1:
        initials = words[0][0].upper()
    else:
        initials = (words[0][0] + words[-1][0]).upper()

    created_at = row["created_at"]
    member_since = (
        datetime.strptime(created_at[:10], "%Y-%m-%d").strftime("%b %Y")
        if created_at else ""
    )
    return {
        "name": row["name"],
        "email": row["email"],
        "initials": initials,
        "member_since": member_since,
    }


# Profile: transactions
def build_transactions(user_id):
    """[{"date": "DD Mon YYYY", "description", "category", "amount"}], newest first."""
    return [
        {
            "date": datetime.strptime(r["date"], "%Y-%m-%d").strftime("%d %b %Y"),
            "description": r["description"] or "",
            "category": r["category"],
            "amount": float(r["amount"]),
        }
        for r in get_user_expenses(user_id)
    ]


# Profile: summary
def build_summary(user_id):
    """{"total_spent": float, "transaction_count": int, "top_category": str}."""
    summary = get_expense_summary(user_id)
    return {
        "total_spent": summary["total_spent"],
        "transaction_count": summary["transaction_count"],
        "top_category": summary["top_category"] or "—",
    }


# Profile: categories
def build_categories(user_id):
    """[{"name": str, "total": float, "percent": int}], largest total first."""
    return [
        {
            "name": r["category"],
            "total": float(r["total"]),
            "percent": (
                int(round(r["total"] * 100 / r["grand_total"]))
                if r["grand_total"] else 0
            ),
        }
        for r in get_category_totals(user_id)
    ]


@app.route("/profile")
def profile():
    user_id = session.get("user_id")
    if not user_id:
        return redirect(url_for("login"))
    row = get_user_by_id(user_id)
    if row is None:
        session.clear()
        return redirect(url_for("login"))
    return render_template(
        "profile.html",
        user=build_user(row),
        summary=build_summary(user_id),
        transactions=build_transactions(user_id),
        categories=build_categories(user_id),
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
