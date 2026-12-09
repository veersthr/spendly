import os
import re
import sqlite3
from datetime import date, datetime, timedelta

from flask import (
    Flask, abort, redirect, render_template, request, session, url_for,
)
from werkzeug.security import check_password_hash

from database.db import (
    create_expense,
    create_user,
    delete_expense as db_delete_expense,
    get_category_totals,
    get_db,
    get_expense_by_id,
    get_expense_summary,
    get_user_by_email,
    get_user_by_id,
    get_user_expenses,
    init_db,
    seed_db,
    update_expense,
)

app = Flask(__name__)
# Set SPENDLY_SECRET_KEY in production; the fallback is for local dev only.
app.secret_key = os.environ.get("SPENDLY_SECRET_KEY", "dev-only-insecure-key")
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

with app.app_context():
    init_db()
    seed_db()


# ------------------------------------------------------------------ #
# Helpers                                                             #
# ------------------------------------------------------------------ #

def current_user():
    """The logged-in user's row, or None.

    Clears the session when it points at a user that no longer exists, so
    callers only need to redirect to /login on None.
    """
    user_id = session.get("user_id")
    if not user_id:
        return None
    row = get_user_by_id(user_id)
    if row is None:
        session.clear()
    return row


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


# Profile: date filter
DATE_RANGE_ERROR = "Please enter a valid date range."


def _parse_iso(value):
    """Return a date for 'YYYY-MM-DD', None if blank; raise ValueError if invalid."""
    value = (value or "").strip()
    if not value:
        return None
    return datetime.strptime(value, "%Y-%m-%d").date()


def parse_date_range(args):
    """(start_iso | None, end_iso | None, error | None) from request args.

    Blank values mean "no bound". An invalid date, or start after end,
    returns (None, None, DATE_RANGE_ERROR) so the page falls back to all time.
    """
    try:
        start = _parse_iso(args.get("start"))
        end = _parse_iso(args.get("end"))
    except ValueError:
        return None, None, DATE_RANGE_ERROR
    if start and end and start > end:
        return None, None, DATE_RANGE_ERROR
    return (
        start.isoformat() if start else None,
        end.isoformat() if end else None,
        None,
    )


def build_presets(today):
    """[{"label", "start", "end"}] with ISO strings; All time has None bounds."""
    first_this = today.replace(day=1)
    last_prev = first_this - timedelta(days=1)
    first_prev = last_prev.replace(day=1)
    first_two_back = (first_prev - timedelta(days=1)).replace(day=1)
    return [
        {"label": "This month", "start": first_this.isoformat(),
         "end": today.isoformat()},
        {"label": "Last month", "start": first_prev.isoformat(),
         "end": last_prev.isoformat()},
        {"label": "Last 3 months", "start": first_two_back.isoformat(),
         "end": today.isoformat()},
        {"label": "All time", "start": None, "end": None},
    ]


def _display_date(iso):
    """'YYYY-MM-DD' -> 'DD Mon YYYY'."""
    return datetime.strptime(iso, "%Y-%m-%d").strftime("%d %b %Y")


def format_range_caption(start, end):
    """Human caption for the active range, or None when unfiltered."""
    if start and end:
        return f"Showing {_display_date(start)} – {_display_date(end)}"
    if start:
        return f"From {_display_date(start)}"
    if end:
        return f"Up to {_display_date(end)}"
    return None


# Profile: transactions
def build_transactions(user_id, start_date=None, end_date=None):
    """[{"id", "date": "DD Mon YYYY", "description", "category", "amount"}].

    Newest first.
    """
    return [
        {
            "id": r["id"],
            "date": _display_date(r["date"]),
            "description": r["description"] or "",
            "category": r["category"],
            "amount": float(r["amount"]),
        }
        for r in get_user_expenses(user_id, start_date, end_date)
    ]


# Profile: summary
def build_summary(user_id, start_date=None, end_date=None):
    """{"total_spent": float, "transaction_count": int, "top_category": str}."""
    summary = get_expense_summary(user_id, start_date, end_date)
    return {
        "total_spent": summary["total_spent"],
        "transaction_count": summary["transaction_count"],
        "top_category": summary["top_category"] or "—",
    }


# Profile: categories
def build_categories(user_id, start_date=None, end_date=None):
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
        for r in get_category_totals(user_id, start_date, end_date)
    ]


@app.route("/profile")
def profile():
    row = current_user()
    if row is None:
        return redirect(url_for("login"))
    user_id = row["id"]
    start_date, end_date, date_error = parse_date_range(request.args)
    return render_template(
        "profile.html",
        user=build_user(row),
        summary=build_summary(user_id, start_date, end_date),
        transactions=build_transactions(user_id, start_date, end_date),
        categories=build_categories(user_id, start_date, end_date),
        start_date=start_date,
        end_date=end_date,
        filter_active=bool(start_date or end_date),
        range_caption=format_range_caption(start_date, end_date),
        presets=build_presets(date.today()),
        date_error=date_error,
    )


# Add expense
EXPENSE_CATEGORIES = [
    "Food", "Transport", "Bills", "Health",
    "Entertainment", "Shopping", "Other",
]
MAX_AMOUNT = 10_000_000
MAX_DESCRIPTION = 200
AMOUNT_ERROR = "Please enter an amount greater than ₹0."
CATEGORY_ERROR = "Please choose a category."
DATE_ERROR = "Please enter a valid date (not in the future)."
DESCRIPTION_ERROR = "Description must be 200 characters or fewer."


# Plain ASCII digits with at most 2 decimals ("499", "499.9", "499.99", ".5").
# Rejects what float() would otherwise accept: signs, exponents ("1e3"),
# "nan"/"inf", underscores ("1_0") and non-ASCII digits.
_AMOUNT_PATTERN = re.compile(r"(?:[0-9]+(?:\.[0-9]{0,2})?|\.[0-9]{1,2})")


def _parse_amount(raw):
    """Return a positive float with at most 2 decimals, or None if invalid."""
    text = (raw or "").strip()
    if not _AMOUNT_PATTERN.fullmatch(text):
        return None
    amount = float(text)
    if amount <= 0 or amount > MAX_AMOUNT:
        return None
    return amount


def validate_expense_form(form, today):
    """(values, error) for the add-expense form.

    On error, values holds the stripped submitted strings for re-filling the
    form. On success, values is {"amount": float, "category", "date": ISO,
    "description": str | None} and error is None.
    """
    raw = {
        key: (form.get(key) or "").strip()
        for key in ("amount", "category", "date", "description")
    }

    amount = _parse_amount(raw["amount"])
    if amount is None:
        return raw, AMOUNT_ERROR
    if raw["category"] not in EXPENSE_CATEGORIES:
        return raw, CATEGORY_ERROR
    try:
        spent_on = _parse_iso(raw["date"])
    except ValueError:
        spent_on = None
    if spent_on is None or spent_on > today:
        return raw, DATE_ERROR
    if len(raw["description"]) > MAX_DESCRIPTION:
        return raw, DESCRIPTION_ERROR

    return {
        "amount": amount,
        "category": raw["category"],
        "date": spent_on.isoformat(),
        "description": raw["description"] or None,
    }, None


@app.route("/expenses/add", methods=["GET", "POST"])
def add_expense():
    user = current_user()
    if user is None:
        return redirect(url_for("login"))
    user_id = user["id"]

    today = date.today()
    if request.method == "GET":
        values, error = {"date": today.isoformat()}, None
    else:
        values, error = validate_expense_form(request.form, today)
        if error is None:
            try:
                create_expense(
                    user_id, values["amount"], values["category"],
                    values["date"], values["description"],
                )
            except sqlite3.IntegrityError:
                # The user was deleted between the check above and the insert.
                session.clear()
                return redirect(url_for("login"))
            return redirect(url_for("profile"))

    return render_template(
        "add_expense.html",
        categories=EXPENSE_CATEGORIES,
        today=today.isoformat(),
        form=values,
        error=error,
    )


# Edit expense
def expense_to_form(row):
    """Shape a stored expense row as form values (plain strings, no ₹ or commas)."""
    return {
        "amount": f"{row['amount']:.2f}",
        "category": row["category"],
        "date": row["date"],
        "description": row["description"] or "",
    }


@app.route("/expenses/<int:id>/edit", methods=["GET", "POST"])
def edit_expense(id):
    user = current_user()
    if user is None:
        return redirect(url_for("login"))
    user_id = user["id"]
    # Ownership is checked before validation, so a foreign id is always 404.
    expense = get_expense_by_id(id, user_id)
    if expense is None:
        abort(404)

    today = date.today()
    if request.method == "GET":
        values, error = expense_to_form(expense), None
    else:
        values, error = validate_expense_form(request.form, today)
        if error is None:
            updated = update_expense(
                id, user_id, values["amount"], values["category"],
                values["date"], values["description"],
            )
            if not updated:
                abort(404)  # deleted between the lookup and the update
            return redirect(url_for("profile"))

    return render_template(
        "edit_expense.html",
        expense_id=id,
        categories=EXPENSE_CATEGORIES,
        today=today.isoformat(),
        form=values,
        error=error,
    )


# Delete expense
def expense_to_summary(row):
    """Shape a stored expense row for the delete confirmation page."""
    return {
        "id": row["id"],
        "amount": row["amount"],
        "category": row["category"],
        "date": _display_date(row["date"]),
        "description": row["description"],  # None -> "No description"
    }


@app.route("/expenses/<int:id>/delete", methods=["GET", "POST"])
def delete_expense(id):
    user = current_user()
    if user is None:
        return redirect(url_for("login"))
    user_id = user["id"]
    # Ownership is checked first, so a foreign id is always 404.
    expense = get_expense_by_id(id, user_id)
    if expense is None:
        abort(404)

    # Only POST deletes; GET just renders the confirmation page.
    if request.method == "POST":
        if not db_delete_expense(id, user_id):
            abort(404)  # deleted between the lookup and the delete
        return redirect(url_for("profile"))

    return render_template(
        "delete_expense.html", expense=expense_to_summary(expense)
    )


# ------------------------------------------------------------------ #
# Placeholder routes — students will implement these                  #
# ------------------------------------------------------------------ #

@app.route("/analytics")
def analytics():
    user = current_user()
    if user is None:
        return redirect(url_for("login"))
    return render_template("analytics.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("landing"))


if __name__ == "__main__":
    app.run(debug=True, port=5001)
