import json
import os
import secrets
import sqlite3
from datetime import date, datetime, timezone

from dotenv import load_dotenv
from flask import (
    Flask,
    abort,
    jsonify,
    make_response,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash

# Load a local .env before importing database.db, which reads SPENDLY_DB_PATH
# at import time. A missing file is fine, and real env vars are never overridden.
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))


def is_production():
    """True when SPENDLY_ENV is production (any case, spaces ignored)."""
    return os.environ.get("SPENDLY_ENV", "").strip().lower() == "production"


# LangSmith settings that keep chat text and run metadata (which includes the
# numeric user id) out of traces. LangSmith accepts only the exact value "true".
TRACE_HIDE_VARS = (
    "LANGSMITH_HIDE_INPUTS",
    "LANGSMITH_HIDE_OUTPUTS",
    "LANGSMITH_HIDE_METADATA",
)


def hide_trace_data():
    """In production, hide trace inputs, outputs and metadata by default.

    A non-blank value set in the environment or .env wins; a blank one (as
    copied from .env.example) counts as unset.
    """
    if is_production():
        for name in TRACE_HIDE_VARS:
            if not os.environ.get(name, "").strip():
                os.environ[name] = "true"


# Run before any project import: LangSmith reads these settings once per
# process, so nothing may load it before they are set.
hide_trace_data()

import database.db as db  # noqa: E402  (confirm outcome constants)
from database.db import (  # noqa: E402
    add_chat_exchange,
    cancel_pending_action,
    claim_chat_message,
    confirm_pending_action,
    create_chat_thread,
    create_expense,
    create_user,
    delete_chat_thread as db_delete_chat_thread,
    delete_expense as db_delete_expense,
    get_category_totals,
    get_chat_messages,
    get_chat_summary,
    get_chat_thread,
    get_chat_threads,
    get_chat_usage,
    get_db,
    get_expense_by_id,
    get_expense_summary,
    get_messages_to_summarise,
    get_pending_action,
    get_user_by_email,
    get_user_by_id,
    get_user_expenses,
    init_db,
    release_chat_message,
    save_chat_summary,
    seed_db,
    update_expense,
)
from validation import (  # noqa: E402
    EXPENSE_CATEGORIES,
    parse_iso,
    validate_expense_form,
)

# Call chatbot.answer / chatbot.is_available through the module so tests can
# monkeypatch them.
import chatbot  # noqa: E402
from chatbot.periods import (  # noqa: E402
    EXPENSE_FIELDS,
    display_date,
    format_inr,
    format_field,
    resolve_period,
)

app = Flask(__name__)
# Set SPENDLY_SECRET_KEY in production; the fallback is for local dev only.
# With SPENDLY_ENV=production the app refuses to start without a real key,
# because anyone who knows the fallback could forge a login session.
_secret_key = os.environ.get("SPENDLY_SECRET_KEY", "").strip()
if not _secret_key and is_production():
    raise RuntimeError("SPENDLY_SECRET_KEY must be set when SPENDLY_ENV=production.")
app.secret_key = _secret_key or "dev-only-insecure-key"
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
# Requests are small forms and short chat messages; reject anything larger
# than 16 KB with 413 before it is parsed.
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024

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


def csrf_token():
    """The session's CSRF token, created on first use.

    Login clears the session, so every login gets a new token.
    """
    token = session.get("csrf_token")
    if not token:
        token = session["csrf_token"] = secrets.token_urlsafe(32)
    return token


@app.context_processor
def inject_csrf_token():
    return {"csrf_token": csrf_token}


def check_csrf():
    """abort(403) unless the X-CSRF-Token header matches the session token."""
    expected = session.get("csrf_token") or ""
    sent = request.headers.get("X-CSRF-Token") or ""
    # Compare bytes: compare_digest() raises on non-ASCII str input.
    if not expected or not secrets.compare_digest(
        expected.encode(), sent.encode("utf-8", "surrogateescape")
    ):
        abort(403)


def require_chat_user():
    """The session user for a chat POST: 401 if logged out, 403 on bad CSRF."""
    user = current_user()
    if user is None:
        abort(401)
    check_csrf()
    return user


def abort_json(code, **body):
    """abort() with a small JSON body (for the chat's fetch() calls)."""
    abort(make_response(jsonify(**body), code))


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
        return render_template("register.html", error=error, name=name, email=email)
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
        if created_at
        else ""
    )
    return {
        "name": row["name"],
        "email": row["email"],
        "initials": initials,
        "member_since": member_since,
    }


# Profile: date filter
DATE_RANGE_ERROR = "Please enter a valid date range."


def parse_date_range(args):
    """(start_iso | None, end_iso | None, error | None) from request args.

    Blank values mean "no bound". An invalid date, or start after end,
    returns (None, None, DATE_RANGE_ERROR) so the page falls back to all time.
    """
    try:
        start = parse_iso(args.get("start"))
        end = parse_iso(args.get("end"))
    except ValueError:
        return None, None, DATE_RANGE_ERROR
    if start and end and start > end:
        return None, None, DATE_RANGE_ERROR
    return (
        start.isoformat() if start else None,
        end.isoformat() if end else None,
        None,
    )


# Profile presets: (label, period name in chatbot/periods.py). The chat uses
# the same period definitions, so its totals cover the same dates.
_PRESETS = [
    ("This month", "this_month"),
    ("Last month", "last_month"),
    ("Last 3 months", "last_3_months"),
    ("All time", "all_time"),
]


def build_presets(today):
    """[{"label", "start", "end"}] with ISO strings; All time has None bounds."""
    presets = []
    for label, period in _PRESETS:
        start, end = resolve_period(period, today)
        presets.append({"label": label, "start": start, "end": end})
    return presets


def _display_date(iso):
    """'YYYY-MM-DD' -> 'DD Mon YYYY' (shared with the chat's date text)."""
    return display_date(iso)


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
                if r["grand_total"]
                else 0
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
                    user_id,
                    values["amount"],
                    values["category"],
                    values["date"],
                    values["description"],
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
                id,
                user_id,
                values["amount"],
                values["category"],
                values["date"],
                values["description"],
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

    return render_template("delete_expense.html", expense=expense_to_summary(expense))


# Chat (Step 11: questions; Step 12: changes behind a Confirm card)
_ACTION_TITLES = {
    "add": "Add expense",
    "edit": "Edit expense",
    "delete": "Delete expense",
    "restore": "Restore expense",
}
_ACTION_DONE = {
    "add": "Added",
    "edit": "Updated",
    "delete": "Deleted",
    "restore": "Restored",
}


def build_action_card(row):
    """Shape a pending_actions row as the JSON Confirm card."""
    payload = json.loads(row["payload"])
    new, old = payload.get("new"), payload.get("old")
    shown = new if new is not None else old
    fields = []
    for key, label in EXPENSE_FIELDS:
        field = {"label": label, "old": None, "new": format_field(key, shown[key])}
        if row["action"] == "edit" and old[key] != new[key]:
            field["old"] = format_field(key, old[key])
        fields.append(field)
    return {
        "id": row["id"],
        "kind": row["action"],
        "title": _ACTION_TITLES[row["action"]],
        "fields": fields,
        "expires_at": row["expires_at"],
        "confirm_url": url_for("confirm_chat_action", action_id=row["id"]),
        "cancel_url": url_for("cancel_chat_action", action_id=row["id"]),
    }


def describe_saved_action(action, values):
    """'Added ₹250.00 · Food · 12 Dec 2026.' for a confirmed change."""
    return (
        f"{_ACTION_DONE[action]} {format_inr(values['amount'])} · "
        f"{values['category']} · {display_date(values['date'])}."
    )


# Saved chats (Step 13): the last chatbot.HISTORY_LIMIT messages of a thread
# go to the model; the sidebar lists up to THREAD_LIST_LIMIT threads.
THREAD_LIST_LIMIT = 50
THREAD_TITLE_MAX = 60
# SQLite's largest INTEGER. A bigger id can't match a row, and passing one to
# sqlite3 raises OverflowError, so ids are checked against it first (404/400).
MAX_DB_ID = 2**63 - 1
# Flask converter for chat ids in URLs: out-of-range ids get a 404 at routing.
CHAT_ID = f"int(min=1, max={MAX_DB_ID})"


def make_thread_title(message):
    """A thread title from its first message: whitespace collapsed, at most
    THREAD_TITLE_MAX characters, ending in an ellipsis when cut."""
    title = " ".join(message.split())
    if len(title) > THREAD_TITLE_MAX:
        title = title[: THREAD_TITLE_MAX - 1].rstrip() + "…"
    return title


def local_date_iso(utc_stamp):
    """SQLite's UTC 'YYYY-MM-DD HH:MM:SS' -> the server's local 'YYYY-MM-DD',
    so the sidebar date agrees with date.today() used everywhere else."""
    try:
        moment = datetime.strptime(utc_stamp, "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return (utc_stamp or "")[:10]
    return moment.replace(tzinfo=timezone.utc).astimezone().date().isoformat()


def build_thread_list(rows, active_id):
    """Sidebar entries for the user's threads."""
    return [
        {
            "id": row["id"],
            "title": row["title"],
            "date": _display_date(local_date_iso(row["updated_at"])),
            "url": url_for("chat", thread=row["id"]),
            "delete_url": url_for("delete_chat_thread", thread_id=row["id"]),
            "active": row["id"] == active_id,
        }
        for row in rows
    ]


def is_db_id(value):
    """True for an int (not bool) in SQLite's id range 1..MAX_DB_ID."""
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and 1 <= value <= MAX_DB_ID
    )


def parse_thread_arg(raw):
    """?thread= as a thread id; None when absent; 404 when malformed.

    Not request.args.get(type=int): that turns "abc" into None, which would
    show an empty new chat instead of the 404 the spec asks for.
    """
    if raw is None:
        return None
    if not (raw.isascii() and raw.isdigit()) or not is_db_id(int(raw)):
        abort(404)
    return int(raw)


def parse_thread_id(data):
    """The JSON body's thread_id: None for a new chat; 400 when not an id."""
    thread_id = data.get("thread_id")
    if thread_id is not None and not is_db_id(thread_id):
        abort(400)
    return thread_id


def load_history(thread_id, user_id):
    """The thread's last chatbot.HISTORY_LIMIT messages as role/content dicts."""
    rows = get_chat_messages(thread_id, user_id, limit=chatbot.HISTORY_LIMIT)
    return [{"role": row["role"], "content": row["content"]} for row in rows]


def refresh_summary(thread_id, user_id):
    """The thread's summary of older messages (Step 16), or None.

    Once chatbot.SUMMARY_BATCH messages older than the history window are not
    yet in the summary, at most chatbot.SUMMARY_BATCH_MAX of them (oldest
    first) are folded into it with one model call.
    """
    row = get_chat_summary(thread_id, user_id)
    if row is None:
        return None
    rows = get_messages_to_summarise(thread_id, user_id, keep_last=chatbot.HISTORY_LIMIT)
    if len(rows) < chatbot.SUMMARY_BATCH:
        return row["summary"]
    batch = rows[: chatbot.SUMMARY_BATCH_MAX]
    new_summary = fold_into_summary(thread_id, row["summary"], batch)
    if new_summary and save_chat_summary(
        thread_id, user_id, new_summary, batch[-1]["id"]
    ):
        return new_summary
    return row["summary"]


def fold_into_summary(thread_id, summary, rows):
    """The model's new summary, or None if the call fails or is paused.

    Summaries are optional: a failure (a Groq rate limit too) is logged
    without text and the reply goes ahead with the old summary, or none.
    """
    try:
        return chatbot.summarise(
            summary, [{"role": r["role"], "content": r["content"]} for r in rows]
        )
    except chatbot.SummaryPaused:
        return None
    except Exception as exc:
        app.logger.warning(
            "Chat summary for thread %s failed (%s)", thread_id, type(exc).__name__
        )
        return None


def thread_payload(thread_id, title):
    """The thread keys of the POST /chat/message reply."""
    return {
        "thread_id": thread_id,
        "thread_url": url_for("chat", thread=thread_id),
        "thread_title": title,
        "thread_delete_url": url_for("delete_chat_thread", thread_id=thread_id),
    }


def prepared_card(action_id, user_id):
    """The Confirm card for a prepared action, or None."""
    if not action_id:
        return None
    row = get_pending_action(action_id, user_id)
    if row is None:
        app.logger.warning("Prepared action %s not found", action_id)
        return None
    return build_action_card(row)


def messages_left(user_id, limit, today):
    """Chat messages user_id may still send on today (ISO date), never below 0."""
    return max(0, limit - get_chat_usage(user_id, today))


@app.route("/chat")
def chat():
    user = current_user()
    if user is None:
        return redirect(url_for("login"))
    thread_id = parse_thread_arg(request.args.get("thread"))
    thread, messages = None, []
    if thread_id is not None:
        thread = get_chat_thread(thread_id, user["id"])
        if thread is None:
            abort(404)
        messages = get_chat_messages(thread_id, user["id"])
    threads = build_thread_list(
        get_chat_threads(user["id"], THREAD_LIST_LIMIT), thread_id
    )
    limit = chatbot.daily_limit()
    return render_template(
        "chat.html",
        available=chatbot.is_available(),
        threads=threads,
        thread=thread,
        messages=messages,
        message_max=chatbot.MESSAGE_MAX,
        daily_limit=limit,
        messages_left=messages_left(user["id"], limit, date.today().isoformat()),
    )


@app.route("/chat/message", methods=["POST"])
def chat_message():
    user = require_chat_user()
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400)
    message = data.get("message")
    if not isinstance(message, str) or not message.strip():
        abort(400)
    message = message.strip()
    if len(message) > chatbot.MESSAGE_MAX:
        abort_json(413, error="too_long", limit=chatbot.MESSAGE_MAX)
    # The user id always comes from the session, never from the request body.
    uid = user["id"]
    thread_id = parse_thread_id(data)
    thread = None
    if thread_id is not None:
        thread = get_chat_thread(thread_id, uid)
        if thread is None:
            abort(404)
    if not chatbot.is_available():
        abort(503)
    # Counted only once every cheap check has passed, and before the model is
    # called: a reply that then fails still counts (it may have used quota).
    # The claim also locks the user until this request ends.
    today = date.today().isoformat()  # one date for the claim and the reply
    limit = claim_or_abort(uid, today)
    try:
        return answer_chat_message(uid, message, thread, thread_id, today, limit)
    finally:
        release_chat_message(uid, today)


def claim_or_abort(user_id, today):
    """Count one chat message for user_id today and return the daily limit.

    429 {"error": "daily_limit"} at the limit, 429 {"error": "busy"} while
    the user's previous message is still waiting for its reply.
    """
    limit = chatbot.daily_limit()
    outcome = claim_chat_message(user_id, today, limit)
    if outcome == db.CHAT_LIMIT:
        abort_json(429, error="daily_limit", limit=limit)
    if outcome == db.CHAT_BUSY:
        abort_json(429, error="busy")
    return limit


def answer_chat_message(uid, message, thread, thread_id, today, limit):
    """Ask the model, save the exchange and build the JSON reply.

    429 {"error": "rate_limited"} when Groq's rate limits are reached, 503
    for any other model or save failure; either way nothing is saved.
    """
    created = thread is None
    summary = None
    if created:
        title, history = make_thread_title(message), []
        thread_id = create_chat_thread(uid, title)
    else:
        title, history = thread["title"], load_history(thread_id, uid)
        summary = refresh_summary(thread_id, uid)
    # Passed only when there is one, so answer() stand-ins without the
    # keyword keep working.
    extra = {"summary": summary} if summary else {}

    try:
        result = chatbot.answer(
            message, uid, history=history, thread_id=thread_id, **extra
        )
        saved = add_chat_exchange(thread_id, uid, message, result["reply"])
    except chatbot.RateLimited:
        app.logger.warning("Chat rate limited for user %s", uid)
        drop_new_thread(created, thread_id, uid)
        abort_json(429, error="rate_limited")
    except Exception:
        app.logger.exception("Chat request failed")
        drop_new_thread(created, thread_id, uid)
        abort(503)
    if not saved:
        # The thread was deleted (in another tab) while the model answered.
        app.logger.warning("Chat thread %s deleted before saving", thread_id)
        abort(404)

    return jsonify(
        reply=result["reply"],
        action=prepared_card(result.get("action_id"), uid),
        messages_left=messages_left(uid, limit, today),
        **thread_payload(thread_id, title),
    )


def drop_new_thread(created, thread_id, user_id):
    """Leave no empty thread behind when the first reply or its save fails
    (its pending actions go with it by cascade)."""
    if created:
        db_delete_chat_thread(thread_id, user_id)


@app.route(f"/chat/threads/<{CHAT_ID}:thread_id>/delete", methods=["POST"])
def delete_chat_thread(thread_id):
    user = require_chat_user()
    if db_delete_chat_thread(thread_id, user["id"]) == 0:
        abort(404)
    return jsonify(status="deleted", chat_url=url_for("chat"))


@app.route(f"/chat/actions/<{CHAT_ID}:action_id>/confirm", methods=["POST"])
def confirm_chat_action(action_id):
    user = require_chat_user()
    try:
        result = confirm_pending_action(action_id, user["id"], date.today())
    except sqlite3.OperationalError:
        # e.g. "database is locked": nothing was saved, so a retry is safe.
        app.logger.exception("Confirming chat action %s failed", action_id)
        abort(503)
    if result.outcome == db.NOT_FOUND:
        abort(404)
    if result.outcome == db.NOT_PENDING:
        abort_json(409, status=result.detail)
    if result.outcome == db.EXPIRED:
        abort_json(410, status="expired")
    if result.outcome in (db.CONFLICT, db.INVALID):
        abort_json(409, status="conflict", message=result.detail)
    return jsonify(
        status="confirmed",
        message=describe_saved_action(result.action, result.values),
    )


@app.route(f"/chat/actions/<{CHAT_ID}:action_id>/cancel", methods=["POST"])
def cancel_chat_action(action_id):
    user = require_chat_user()
    if cancel_pending_action(action_id, user["id"]):
        return jsonify(status="cancelled")
    row = get_pending_action(action_id, user["id"])
    if row is None:
        abort(404)
    abort_json(409, status=row["status"])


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
    # Debug mode (reloader and in-browser debugger) only when asked for, so
    # `python app.py` never exposes the debugger by accident.
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1", port=5001)
