import json
import logging
import os
import secrets
import sqlite3
from functools import cache
from datetime import date, datetime, timezone
from urllib.parse import parse_qsl, urlencode

from dotenv import load_dotenv
from itsdangerous import TimestampSigner
from fastapi import Depends, FastAPI, Request
from fastapi.routing import APIRoute
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.convertors import Convertor, register_url_convertor
from starlette.datastructures import FormData
from starlette.exceptions import HTTPException
from starlette.middleware.sessions import SessionMiddleware
from starlette.responses import JSONResponse, Response
from starlette.routing import Match
from werkzeug.exceptions import default_exceptions
from werkzeug.security import check_password_hash
from werkzeug.utils import redirect as werkzeug_redirect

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

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Set SPENDLY_SECRET_KEY in production; the fallback is for local dev only.
# With SPENDLY_ENV=production the app refuses to start without a real key,
# because anyone who knows the fallback could forge a login session.
_secret_key = os.environ.get("SPENDLY_SECRET_KEY", "").strip()
if not _secret_key and is_production():
    raise RuntimeError("SPENDLY_SECRET_KEY must be set when SPENDLY_ENV=production.")
SECRET_KEY = _secret_key or "dev-only-insecure-key"
SESSION_COOKIE = "session"
# Requests are small forms and short chat messages; reading a body larger
# than 16 KB gives 413 before it is parsed.
MAX_CONTENT_LENGTH = 16 * 1024

# Same name as Flask's app.logger, so log output and caplog tests match.
logger = logging.getLogger("app")
if not logger.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(
        logging.Formatter("[%(asctime)s] %(levelname)s in %(module)s: %(message)s")
    )
    logger.addHandler(_handler)

# Importing app.py creates (or migrates) and seeds the database, as the Flask
# app did; `uvicorn --reload` imports it twice, which is harmless.
init_db()
seed_db()


# ------------------------------------------------------------------ #
# Framework layer                                                     #
# ------------------------------------------------------------------ #
# Spendly moved from Flask to FastAPI without changing behaviour. The
# pieces below keep every URL, status code, header, body and check order
# the Flask app had (see .claude/specs/17-flask-to-fastapi.md).

# SQLite's largest INTEGER. A bigger id can't match a row, and passing one to
# sqlite3 raises OverflowError, so ids are checked against it first (404/400).
MAX_DB_ID = 2**63 - 1


class IdOutOfRange(ValueError):
    """A URL id outside 1..MAX_DB_ID."""


class DbIdConvertor(Convertor):
    """Row ids in URLs (expenses, chat threads, chat actions): 1..MAX_DB_ID;
    anything else is not a match (404)."""

    regex = "[0-9]+"

    def convert(self, value):
        number = int(value)
        if not 1 <= number <= MAX_DB_ID:
            raise IdOutOfRange(value)
        return number

    def to_string(self, value):
        return str(int(value))


register_url_convertor("db_id", DbIdConvertor())
DB_ID = "db_id"


class SpendlyRoute(APIRoute):
    """A route whose out-of-range ids behave like Flask's converters: the
    wrong method is still a 405, the right method a 404."""

    def matches(self, scope):
        try:
            return super().matches(scope)
        except IdOutOfRange:
            if self.methods and scope["method"] not in self.methods:
                return Match.PARTIAL, {"endpoint": self.endpoint, "path_params": {}}
            return Match.NONE, {}


# A signed session older than this is refused (Flask's 31-day
# PERMANENT_SESSION_LIFETIME), even though the cookie itself lasts only for
# the browser session. Without it a copied cookie would be valid forever.
SESSION_LIFETIME = 31 * 24 * 60 * 60


class _LifetimeSigner(TimestampSigner):
    def unsign(self, value, max_age=None, return_timestamp=False):
        return super().unsign(
            value, max_age=SESSION_LIFETIME, return_timestamp=return_timestamp
        )


class SpendlySessionMiddleware(SessionMiddleware):
    """Starlette's session cookie, with signatures that expire after
    SESSION_LIFETIME (an expired one reads as an empty session)."""

    def __init__(self, app, secret_key, **kwargs):
        super().__init__(app, secret_key, **kwargs)
        self.signer = _LifetimeSigner(str(secret_key))


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)
app.router.route_class = SpendlyRoute
app.add_middleware(
    SpendlySessionMiddleware,
    secret_key=SECRET_KEY,
    session_cookie=SESSION_COOKIE,
    max_age=None,  # no Max-Age: the cookie ends with the browser session
    same_site="lax",
    https_only=is_production(),  # Secure on the HTTPS hosts
)
app.mount(
    "/static", StaticFiles(directory=os.path.join(BASE_DIR, "static")), name="static"
)
templates = Jinja2Templates(directory=os.path.join(BASE_DIR, "templates"))

GET = ["GET", "HEAD"]
GET_POST = ["GET", "HEAD", "POST"]
POST = ["POST"]


def abort(code):
    """Stop the request with an HTTP error (Flask's abort())."""
    raise HTTPException(status_code=code)


class JSONAbort(Exception):
    def __init__(self, code, body):
        self.code, self.body = code, body


def abort_json(code, **body):
    """abort() with a small JSON body (for the chat's fetch() calls)."""
    raise JSONAbort(code, body)


class SortedJSONResponse(JSONResponse):
    """Compact JSON with sorted keys, ASCII escapes and a trailing newline:
    byte for byte what Flask's jsonify() sent."""

    def render(self, content):
        return (
            json.dumps(
                content, ensure_ascii=True, sort_keys=True, separators=(",", ":")
            )
            + "\n"
        ).encode("utf-8")


def jsonify(**body):
    return SortedJSONResponse(body)


def redirect(location):
    """302 with Flask's small HTML body."""
    return Response(
        werkzeug_redirect(location, 302).get_data(),
        status_code=302,
        headers={"Location": location},
        media_type="text/html",
    )


def error_response(code, headers=None):
    """Flask's (Werkzeug's) HTML error page for code."""
    headers = dict(headers or {})
    if code == 405 and "Allow" in headers:
        methods = {m.strip() for m in headers["Allow"].split(",")} | {"OPTIONS"}
        headers["Allow"] = ", ".join(sorted(methods))
    if code in default_exceptions:
        body = default_exceptions[code]().get_body()
    else:  # not reached today: every code the app uses has a Werkzeug page
        body = f"{code}"
    return Response(body, status_code=code, headers=headers, media_type="text/html")


@app.exception_handler(HTTPException)
def http_error(request, exc):
    return error_response(exc.status_code, exc.headers)


@app.exception_handler(JSONAbort)
def json_error(request, exc):
    return SortedJSONResponse(exc.body, status_code=exc.code)


@app.exception_handler(Exception)
def server_error(request, exc):
    logger.error("Exception on %s [%s]", request.url.path, request.method, exc_info=exc)
    return error_response(500)


class FirstValues:
    """A multi-dict view whose get() returns the first value, like Flask's
    request.form / request.args (Starlette's get() returns the last)."""

    def __init__(self, multi):
        self._multi = multi

    def get(self, key, default=None):
        values = self._multi.getlist(key)
        return values[0] if values else default

    def getlist(self, key):
        return self._multi.getlist(key)

    def __contains__(self, key):
        return key in self._multi


def query_args(request):
    """request.args: the query string, first value wins."""
    return FirstValues(request.query_params)


class RequestBody:
    """The request body, read once (Flask's request.form / get_json()).

    Like Flask, a body over MAX_CONTENT_LENGTH is a 413 only when a route
    asks for its form or JSON, so earlier checks (login, CSRF) answer first.
    """

    def __init__(self, mimetype, data, form, too_large):
        self.mimetype = mimetype
        self.data = data
        self._form = form
        self.too_large = too_large

    def form(self):
        if self.too_large:
            abort(413)
        return FirstValues(self._form)

    def is_json(self):
        mt = self.mimetype
        return mt == "application/json" or (
            mt.startswith("application/") and mt.endswith("+json")
        )

    def json(self):
        """get_json(silent=True): None unless a JSON content type, or on bad JSON."""
        if not self.is_json():
            return None
        if self.too_large:
            abort(413)
        try:
            return json.loads(self.data)
        except (ValueError, UnicodeDecodeError, RecursionError):
            # RecursionError: very deeply nested JSON. Bad JSON either way.
            return None


URLENCODED = "application/x-www-form-urlencoded"
MULTIPART = "multipart/form-data"


async def read_body(request: Request):
    """Dependency: the body, at most MAX_CONTENT_LENGTH bytes ever read."""
    mimetype = request.headers.get("content-type", "").split(";")[0].strip().lower()
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_CONTENT_LENGTH:
        return RequestBody(mimetype, b"", FormData(), too_large=True)

    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_CONTENT_LENGTH:
            return RequestBody(mimetype, b"", FormData(), too_large=True)
        chunks.append(chunk)
    data = b"".join(chunks)

    form = FormData()
    if mimetype == URLENCODED:
        form = FormData(
            parse_qsl(data.decode("utf-8", "replace"), keep_blank_values=True)
        )
    elif mimetype == MULTIPART:

        async def replay():
            return {"type": "http.request", "body": data, "more_body": False}

        form = await Request(request.scope, replay).form()
    return RequestBody(mimetype, data, form, too_large=False)


def url_for(endpoint, **values):
    """Flask-style relative URL: path params filled in, the rest (minus None)
    as the query string, e.g. url_for("chat", thread=5) -> /chat?thread=5."""
    values = {k: v for k, v in values.items() if v is not None}
    if endpoint == "static":
        values["path"] = values.pop("filename")
    path_names = _route_params().get(endpoint, ())
    path = app.url_path_for(
        endpoint, **{k: values.pop(k) for k in path_names if k in values}
    )
    query = urlencode([(k, str(v)) for k, v in values.items()], safe="!$'()*,/:;?@")
    return f"{path}?{query}" if query else str(path)


@cache
def _route_params():
    """{endpoint name: its path parameter names}, built on first use (all
    routes are registered at import). Route function names must be unique:
    they are the endpoint names url_for() uses, as in Flask."""
    return {
        route.name: frozenset(route.param_convertors)
        for route in app.routes
        if getattr(route, "name", None)
    }


class TemplateRequest(Request):
    """The request as templates see it: request.endpoint, as in Flask."""

    @property
    def endpoint(self):
        return getattr(self.scope.get("endpoint"), "__name__", None)


templates.env.globals["url_for"] = url_for


def render_template(request, template_name, /, **context):
    context.update(
        request=TemplateRequest(request.scope, request.receive),
        session=request.session,
        csrf_token=lambda: csrf_token(request),
    )
    return templates.TemplateResponse(request, template_name, context)


# ------------------------------------------------------------------ #
# Helpers                                                             #
# ------------------------------------------------------------------ #


def current_user(request):
    """The logged-in user's row, or None.

    Clears the session when it points at a user that no longer exists, so
    callers only need to redirect to /login on None.
    """
    session = request.session
    user_id = session.get("user_id")
    if not user_id:
        return None
    row = get_user_by_id(user_id)
    if row is None:
        session.clear()
    return row


def csrf_token(request):
    """The session's CSRF token, created on first use.

    Login clears the session, so every login gets a new token.
    """
    session = request.session
    token = session.get("csrf_token")
    if not token:
        token = session["csrf_token"] = secrets.token_urlsafe(32)
    return token


def check_csrf(request):
    """abort(403) unless the X-CSRF-Token header matches the session token."""
    expected = request.session.get("csrf_token") or ""
    sent = request.headers.get("X-CSRF-Token") or ""
    # Compare bytes: compare_digest() raises on non-ASCII str input.
    if not expected or not secrets.compare_digest(
        expected.encode(), sent.encode("utf-8", "surrogateescape")
    ):
        abort(403)


def require_chat_user(request):
    """The session user for a chat POST: 401 if logged out, 403 on bad CSRF."""
    user = current_user(request)
    if user is None:
        abort(401)
    check_csrf(request)
    return user


# ------------------------------------------------------------------ #
# Routes                                                              #
# ------------------------------------------------------------------ #


@app.api_route("/", methods=GET)
def landing(request: Request):
    return render_template(request, "landing.html")


@app.api_route("/register", methods=GET_POST)
def register(request: Request, body: RequestBody = Depends(read_body)):
    if request.session.get("user_id"):
        return redirect(url_for("profile"))
    if request.method == "GET":
        return render_template(request, "register.html")

    form = body.form()
    name = form.get("name", "").strip()
    email = form.get("email", "").strip().lower()
    password = form.get("password", "")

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
            request, "register.html", error=error, name=name, email=email
        )
    return redirect(url_for("login"))


@app.api_route("/login", methods=GET_POST)
def login(request: Request, body: RequestBody = Depends(read_body)):
    session = request.session
    if session.get("user_id"):
        return redirect(url_for("profile"))
    if request.method == "GET":
        return render_template(request, "login.html")

    form = body.form()
    email = form.get("email", "").strip().lower()
    password = form.get("password", "")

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
        return render_template(request, "login.html", error=error, email=email)

    session.clear()
    session["user_id"] = user["id"]
    session["user_name"] = user["name"]
    return redirect(url_for("profile"))


@app.api_route("/terms", methods=GET)
def terms(request: Request):
    return render_template(request, "terms.html")


@app.api_route("/privacy", methods=GET)
def privacy(request: Request):
    return render_template(request, "privacy.html")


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


@app.api_route("/profile", methods=GET)
def profile(request: Request):
    row = current_user(request)
    if row is None:
        return redirect(url_for("login"))
    user_id = row["id"]
    start_date, end_date, date_error = parse_date_range(query_args(request))
    return render_template(
        request,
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
@app.api_route("/expenses/add", methods=GET_POST)
def add_expense(request: Request, body: RequestBody = Depends(read_body)):
    user = current_user(request)
    if user is None:
        return redirect(url_for("login"))
    user_id = user["id"]

    today = date.today()
    if request.method == "GET":
        values, error = {"date": today.isoformat()}, None
    else:
        values, error = validate_expense_form(body.form(), today)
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
                request.session.clear()
                return redirect(url_for("login"))
            return redirect(url_for("profile"))

    return render_template(
        request,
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


@app.api_route(f"/expenses/{{id:{DB_ID}}}/edit", methods=GET_POST)
def edit_expense(id: int, request: Request, body: RequestBody = Depends(read_body)):
    user = current_user(request)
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
        values, error = validate_expense_form(body.form(), today)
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
        request,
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


@app.api_route(f"/expenses/{{id:{DB_ID}}}/delete", methods=GET_POST)
def delete_expense(id: int, request: Request):
    user = current_user(request)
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
        request, "delete_expense.html", expense=expense_to_summary(expense)
    )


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

    Not a typed query parameter: that turns "abc" into an error or None,
    which would not give the 404 the spec asks for.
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
    rows = get_messages_to_summarise(
        thread_id, user_id, keep_last=chatbot.HISTORY_LIMIT
    )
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
        logger.warning(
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
        logger.warning("Prepared action %s not found", action_id)
        return None
    return build_action_card(row)


def messages_left(user_id, limit, today):
    """Chat messages user_id may still send on today (ISO date), never below 0."""
    return max(0, limit - get_chat_usage(user_id, today))


@app.api_route("/chat", methods=GET)
def chat(request: Request):
    user = current_user(request)
    if user is None:
        return redirect(url_for("login"))
    thread_id = parse_thread_arg(query_args(request).get("thread"))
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
        request,
        "chat.html",
        available=chatbot.is_available(),
        threads=threads,
        thread=thread,
        messages=messages,
        message_max=chatbot.MESSAGE_MAX,
        daily_limit=limit,
        messages_left=messages_left(user["id"], limit, date.today().isoformat()),
    )


@app.api_route("/chat/message", methods=POST)
def chat_message(request: Request, body: RequestBody = Depends(read_body)):
    user = require_chat_user(request)
    data = body.json()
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
        logger.warning("Chat rate limited for user %s", uid)
        drop_new_thread(created, thread_id, uid)
        abort_json(429, error="rate_limited")
    except Exception:
        logger.exception("Chat request failed")
        drop_new_thread(created, thread_id, uid)
        abort(503)
    if not saved:
        # The thread was deleted (in another tab) while the model answered.
        logger.warning("Chat thread %s deleted before saving", thread_id)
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


@app.api_route(f"/chat/threads/{{thread_id:{DB_ID}}}/delete", methods=POST)
def delete_chat_thread(thread_id: int, request: Request):
    user = require_chat_user(request)
    if db_delete_chat_thread(thread_id, user["id"]) == 0:
        abort(404)
    return jsonify(status="deleted", chat_url=url_for("chat"))


@app.api_route(f"/chat/actions/{{action_id:{DB_ID}}}/confirm", methods=POST)
def confirm_chat_action(action_id: int, request: Request):
    user = require_chat_user(request)
    try:
        result = confirm_pending_action(action_id, user["id"], date.today())
    except sqlite3.OperationalError:
        # e.g. "database is locked": nothing was saved, so a retry is safe.
        logger.exception("Confirming chat action %s failed", action_id)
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


@app.api_route(f"/chat/actions/{{action_id:{DB_ID}}}/cancel", methods=POST)
def cancel_chat_action(action_id: int, request: Request):
    user = require_chat_user(request)
    if cancel_pending_action(action_id, user["id"]):
        return jsonify(status="cancelled")
    row = get_pending_action(action_id, user["id"])
    if row is None:
        abort(404)
    abort_json(409, status=row["status"])


# ------------------------------------------------------------------ #
# Placeholder routes — students will implement these                  #
# ------------------------------------------------------------------ #


@app.api_route("/analytics", methods=GET)
def analytics(request: Request):
    user = current_user(request)
    if user is None:
        return redirect(url_for("login"))
    return render_template(request, "analytics.html")


@app.api_route("/logout", methods=GET)
def logout(request: Request):
    request.session.clear()
    return redirect(url_for("landing"))


if __name__ == "__main__":
    import uvicorn

    # Auto-reload only when asked for (FLASK_DEBUG=1, kept from the Flask
    # days so existing .env files still work).
    if os.environ.get("FLASK_DEBUG") == "1":
        uvicorn.run("app:app", port=5001, reload=True)
    else:
        uvicorn.run(app, port=5001)
