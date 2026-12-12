# CLAUDE.md

## Project overview

Spendly is a lightweight personal expense tracker built with Flask and SQLite.

**Currency:** all amounts are in Indian Rupees (INR, ₹), never USD/$. Use the `₹` symbol in templates, seed data, and examples.

---

## Architecture
```
spendly/
├── app.py              # All routes — single file, no blueprints
├── validation.py       # Shared expense validation rules (forms + chatbot):
│                       #   validate_expense_form(), EXPENSE_CATEGORIES —
│                       #   pure functions, no Flask, no DB
├── chatbot/            # Chat assistant (Step 11: read-only). No SQL here:
│   ├── __init__.py     #   answer(message, user_id), is_available()
│   ├── periods.py      #   period names -> ISO dates (shared with Profile
│   │                   #   presets), format_inr(); pure functions
│   ├── tools.py        #   read-only LangChain tools; user id comes from the
│   │                   #   graph config, never from the LLM
│   └── graph.py        #   LangGraph: orchestrator -> RAG agent <-> tools
├── database/
│   └── db.py           # SQLite helpers: get_db(), init_db(), seed_db(),
│                       #   get_user_by_email(), create_user(),
│                       #   get_user_by_id(), create_expense(),
│                       #   get_expense_by_id(), update_expense(),
│                       #   delete_expense(),
│                       #   get_user_expenses(),
│                       #   get_expense_summary(), get_category_totals()
│                       #   (last three take optional start_date/end_date)
├── docs/               # chatbot_reference.md (chatbot roadmap), PROJECT_DIAGRAM.md
├── templates/
│   ├── base.html       # Shared layout — all templates must extend this
│   └── *.html          # One template per page
├── static/
│   ├── css/
│   │   ├── style.css       # Global styles
│   │   ├── landing.css     # Landing-page-only styles
│   │   ├── add_expense.css # Add-expense-page-only styles
│   │   ├── chat.css        # Chat-page-only styles
│   │   └── profile.css     # Profile-page-only styles
│   └── js/
│       └── main.js         # Vanilla JS only (chat code runs only on /chat)
├── .env.example        # Every environment variable, no real values
├── tests/
│   ├── conftest.py     # `app` fixture — points DB_PATH at a temp database
│   └── test_*.py       # One test file per feature
└── requirements.txt
```

**Where things belong:**
- New routes → `app.py` only, no blueprints
- DB logic → `database/db.py` only, never inline in routes
- New pages → new `.html` file extending `base.html`
- Page-specific styles → new `.css` file, not inline `<style>` tags

---

## Code style

- Python: PEP 8, snake_case for all variables and functions
- Templates: Jinja2 with `url_for()` for every internal link — never hardcode URLs
- Route functions: one responsibility only — fetch data, render template, done
- DB queries: always use parameterized queries (`?` placeholders) — never f-strings in SQL
- Error handling: use `abort()` for HTTP errors, not bare `return "error string"`

---

## Tech constraints

- **Flask only** — no FastAPI, no Django, no other web frameworks
- **SQLite only** — no PostgreSQL, no SQLAlchemy ORM, no external DB
- **Vanilla JS only** — no React, no jQuery, no npm packages
- **No new pip packages** — work within `requirements.txt` as-is unless explicitly told otherwise. Approved for the chatbot (Step 10): `langgraph`, `langchain-groq`, `langsmith`, `python-dotenv`. Hugging Face / embedding packages are approved only for Step 15, for local development only
- Python 3.10+ assumed — f-strings and `match` statements are fine

---

## Subagent Policy
- Always use a builtin explore subagent for codebase exploration 
  before implementing any new feature
- Always use a subagent to verify test results 
  after any implementation
- When asked to plan, delegate codebase research 
  to a subagent before presenting the plan
- always use a builtin plan subagent in plan mode

---

## Commands
```bash
# Setup
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt

# Run dev server (port 5001)
python app.py

# Run all tests
pytest

# Run a specific test file
pytest tests/test_foo.py

# Run a specific test by name
pytest -k "test_name"

# Run tests with output visible
pytest -s
```

---

## Implemented vs stub routes

| Route | Status |
|---|---|
| `GET /` | Implemented — renders `landing.html` |
| `GET /register` | Implemented — renders `register.html` |
| `POST /register` | Implemented (Step 2) — validates, creates user, redirects to `/login` |
| `GET /login` | Implemented — renders `login.html` |
| `POST /login` | Implemented (Step 3) — checks credentials, sets session, redirects to `/profile` |
| `GET /terms` | Implemented — renders `terms.html` |
| `GET /privacy` | Implemented — renders `privacy.html` |
| `GET /logout` | Implemented (Step 3) — clears session, redirects to `/` |
| `GET /profile` | Implemented (Steps 5–6) — renders `profile.html` with real DB data for the session user; optional `?start=` / `?end=` (`YYYY-MM-DD`, inclusive) date filter with presets, invalid ranges show an inline error and fall back to all time; redirects to `/login` if logged out or if the session user no longer exists |
| `GET /expenses/add` | Implemented (Step 7) — renders `add_expense.html` (amount, category, date, description); redirects to `/login` if logged out or if the session user no longer exists |
| `POST /expenses/add` | Implemented (Step 7) — validates on the server, inserts for the session user via `create_expense()`, redirects to `/profile`; invalid input re-renders the form with an inline error and the submitted values |
| `GET /expenses/<id>/edit` | Implemented (Step 8) — renders `edit_expense.html` pre-filled with the stored expense; 404 if the id is missing or belongs to another user; same logged-out / deleted-user redirects as `/expenses/add` |
| `POST /expenses/<id>/edit` | Implemented (Step 8) — ownership checked first (404), then `validate_expense_form()`; updates via `update_expense()` and redirects to `/profile`; invalid input re-renders with an inline error and the submitted values |
| `GET /expenses/<id>/delete` | Implemented (Step 9) — renders the `delete_expense.html` confirmation page; never deletes; 404 if the id is missing or belongs to another user; same logged-out / deleted-user redirects as `/expenses/add` |
| `POST /expenses/<id>/delete` | Implemented (Step 9) — ownership checked first (404), then soft-deletes via `delete_expense()`, which sets `deleted_at` (rowcount 0 → 404) and redirects to `/profile`; the request body is ignored |
| `GET /chat` | Implemented (Step 11) — renders `chat.html`; shows an "unavailable" notice and a disabled form when `GROQ_API_KEY` is not set; same logged-out / deleted-user redirects as `/expenses/add` |
| `POST /chat/message` | Implemented (Step 11) — JSON `{"message"}` → `{"reply"}` via `chatbot.answer()` for the session user (body `user_id` is ignored); 401 logged out, 400 blank/non-JSON, 503 no key or model error (logged, never returned). Read-only: nothing is saved |

**Do not implement a stub route unless the active task explicitly targets that step.**

---

## Warnings and things to avoid

- **Never use raw string returns for stub routes** once a step is implemented — always render a template
- **Never hardcode URLs** in templates — always use `url_for()`
- **Never put DB logic in route functions** — it belongs in `database/db.py`
- **Never install new packages** mid-feature without flagging it — keep `requirements.txt` in sync
- **Never use JS frameworks** — the frontend is intentionally vanilla
- **`database/db.py` helpers that exist:** `get_db()`, `init_db()`, `seed_db()`, `get_user_by_email()`, `create_user()`, `get_user_by_id()`, `create_expense()`, `get_expense_by_id()`, `update_expense()`, `delete_expense()` (all three filter on `id = ? AND user_id = ? AND deleted_at IS NULL`; the last two return the rowcount; `delete_expense()` is a soft delete that sets `deleted_at`, it never removes the row), `get_user_expenses()`, `get_expense_summary()`, `get_category_totals()` (the last three accept optional `start_date=None, end_date=None` ISO bounds, inclusive; every expense query filters on `user_id = ?` and `deleted_at IS NULL` via `_EXPENSE_SCOPE`) — do not assume any others exist until the step that implements them
- **Soft delete:** `expenses.deleted_at` is NULL for active rows. Every expense read and write must filter `deleted_at IS NULL`; never `DELETE FROM expenses`
- **Chatbot code (Step 11):** `chatbot/` holds the agent code and never contains SQL; its tools read only through `get_expense_summary()`, `get_category_totals()` and `get_user_expenses()`, and take the user id from the graph config (`configurable.user_id`), never from the LLM. The Groq model is built lazily, so the app starts without `GROQ_API_KEY`. Tests must never call Groq
- **Chatbot tables (Step 10, no helpers yet):** `chat_threads`, `chat_messages` (`role` is `user`/`assistant`), `pending_actions` (prepared changes waiting for Confirm; `status` is `pending`/`confirmed`/`cancelled`/`expired`) and `audit_log` (one row per confirmed change; `source` is `form`/`chat`). Their `user_id` foreign keys use `ON DELETE CASCADE`. `init_db()` creates them and migrates older databases (adds `deleted_at`, `idx_expenses_user_date`)
- **Environment variables:** `SPENDLY_SECRET_KEY`, `SPENDLY_ENV` (`production` makes a missing secret key a startup error), `FLASK_DEBUG` (`1` enables debug mode for `python app.py`), `SPENDLY_DB_PATH`, `GROQ_API_KEY`, `LANGSMITH_API_KEY`, `LANGSMITH_TRACING`, `LANGSMITH_PROJECT` (see `.env.example`). `app.py` loads a local `.env` with `load_dotenv()` before importing `database.db`. Never commit `.env` or keys
- **FK enforcement is manual** — SQLite foreign keys are off by default; `get_db()` must run `PRAGMA foreign_keys = ON` on every connection
- **Auth state lives in the Flask session:** `session["user_id"]` and `session["user_name"]` are set on login and cleared on logout. The secret key comes from `SPENDLY_SECRET_KEY` (dev fallback in `app.py`, refused when `SPENDLY_ENV=production`). `MAX_CONTENT_LENGTH` is 16 KB
- The app runs on **port 5001**, not the Flask default 5000 — don't change this 
