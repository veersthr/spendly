# Spec: Chatbot Foundation

## Overview
Steps 1–9 finished create/read/update/delete for expenses. The next part of the Spendly roadmap is an agentic RAG chatbot (see `docs/chatbot_reference.md`). A user will be able to ask questions about their own spending, and add, edit or delete expenses by chat, each change waiting for a Confirm button (human-in-the-loop). This step builds the foundation only, following "Step 0: Foundation" of the reference. No chatbot code, chat page or LLM call is written yet. It adds the database tables the chatbot needs (chat threads, chat messages, pending actions, audit log). It changes delete from a hard delete to a soft delete, so a deleted expense can be restored later. It adds an index on `expenses(user_id, date)` so a user's rows are found quickly. It moves the expense form validation out of `app.py` into `validation.py`, so the forms and the future chatbot share exactly the same rules. It approves the four Python packages and adds the environment variables the chatbot steps will use. It also updates `CLAUDE.md` and the Privacy page. For a user, the app behaves the same after this step, except that a deleted expense is now hidden instead of erased.

Out of scope for this step (later specs): the chat page and routes (11), the RAG agent and its tools (11), the Expense agent, Confirm cards and restore (12), the Orchestrator and the thread list (13), message caps, daily limits and CSRF (14), vector search and Hugging Face packages (15).

## Depends on
- Step 1: Database setup (`users`, `expenses`, `init_db()`, `seed_db()`)
- Step 3: Login + Logout (`session["user_id"]`)
- Step 5–6: Profile summary, transactions, categories and date filter (`_EXPENSE_SCOPE`)
- Step 7: Add expense (`validate_expense_form()` and its constants, which move in this step)
- Step 8: Edit expense (`get_expense_by_id()`, `update_expense()`)
- Step 9: Delete expense (`delete_expense()`, which becomes a soft delete)
- `docs/chatbot_reference.md`: the chatbot plan this step prepares for

## Routes
No new routes.

The existing routes keep their URLs, status codes and redirects. `POST /expenses/<id>/delete` still returns 404 for a missing, foreign or already-deleted expense and redirects to `/profile` on success; only the storage changes (soft delete, see below).

## Database changes
All changes go in `init_db()` in `database/db.py`. They must be safe to run on a brand-new database and on an existing one (the local `expense_tracker.db` and a production database at `SPENDLY_DB_PATH`), and safe to run on every app start.

### 1. Soft delete on `expenses`
- Add a column `deleted_at TEXT` (NULL = active, otherwise the time it was deleted, `datetime('now')` format).
- New databases: include `deleted_at TEXT` in the `CREATE TABLE IF NOT EXISTS expenses` statement.
- Existing databases: in `init_db()`, read `PRAGMA table_info(expenses)`; if there is no `deleted_at` column, run `ALTER TABLE expenses ADD COLUMN deleted_at TEXT`. This is fixed DDL with no user values, so no placeholders are needed. Existing rows stay active (NULL).
- `_EXPENSE_SCOPE` gains `AND deleted_at IS NULL`, so `get_user_expenses()`, `get_expense_summary()` and `get_category_totals()` (including its `grand_total` subquery) all ignore deleted rows. `_scope_params()` does not change.
- `get_expense_by_id()` and `update_expense()` add `AND deleted_at IS NULL`, so a deleted expense can't be opened, edited or deleted again (all return 404 through the existing routes).
- `delete_expense(expense_id, user_id)` becomes `UPDATE expenses SET deleted_at = datetime('now') WHERE id = ? AND user_id = ? AND deleted_at IS NULL` and still returns `cursor.rowcount` (1 if deleted, 0 if missing, foreign or already deleted). The row stays in the table.
- No restore helper yet (spec 12 adds restore with its Confirm card).

### 2. Index
- `CREATE INDEX IF NOT EXISTS idx_expenses_user_date ON expenses (user_id, date)`.

### 3. New tables
Every table that holds user data has `user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE`, so deleting a user (no route for this yet) removes their chats, pending actions and audit rows. `PRAGMA foreign_keys = ON` in `get_db()` already makes this work.

`chat_threads`: one saved conversation.

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER PRIMARY KEY AUTOINCREMENT | |
| `user_id` | INTEGER NOT NULL | FK `users(id)` ON DELETE CASCADE |
| `title` | TEXT NOT NULL | e.g. the first message, cut to a short length by the later step |
| `created_at` | TEXT | DEFAULT `(datetime('now'))` |
| `updated_at` | TEXT | DEFAULT `(datetime('now'))` |

`chat_messages`: messages in a thread.

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER PRIMARY KEY AUTOINCREMENT | |
| `thread_id` | INTEGER NOT NULL | FK `chat_threads(id)` ON DELETE CASCADE |
| `role` | TEXT NOT NULL | CHECK `role IN ('user', 'assistant')` |
| `content` | TEXT NOT NULL | |
| `created_at` | TEXT | DEFAULT `(datetime('now'))` |

Index: `CREATE INDEX IF NOT EXISTS idx_chat_messages_thread ON chat_messages (thread_id, id)`.

`pending_actions`: a change the Expense agent prepared, waiting for Confirm or Cancel (human-in-the-loop).

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER PRIMARY KEY AUTOINCREMENT | |
| `user_id` | INTEGER NOT NULL | FK `users(id)` ON DELETE CASCADE; the owner, checked on Confirm |
| `thread_id` | INTEGER | FK `chat_threads(id)` ON DELETE CASCADE; NULL allowed |
| `action` | TEXT NOT NULL | CHECK `action IN ('add', 'edit', 'delete', 'restore')` |
| `expense_id` | INTEGER | FK `expenses(id)`; NULL for `add` |
| `payload` | TEXT NOT NULL | JSON with the checked new values (and old values for edit/delete) |
| `status` | TEXT NOT NULL | DEFAULT `'pending'`, CHECK `status IN ('pending', 'confirmed', 'cancelled', 'expired')` |
| `created_at` | TEXT | DEFAULT `(datetime('now'))` |
| `expires_at` | TEXT NOT NULL | set by the later step to about 10 minutes after creation |

`audit_log`: one row for every confirmed change.

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER PRIMARY KEY AUTOINCREMENT | |
| `user_id` | INTEGER NOT NULL | FK `users(id)` ON DELETE CASCADE |
| `expense_id` | INTEGER | FK `expenses(id)`; the expense that changed |
| `action` | TEXT NOT NULL | CHECK `action IN ('add', 'edit', 'delete', 'restore')` |
| `source` | TEXT NOT NULL | CHECK `source IN ('form', 'chat')` |
| `old_values` | TEXT | JSON, NULL for `add` |
| `new_values` | TEXT | JSON, NULL for `delete` |
| `created_at` | TEXT | DEFAULT `(datetime('now'))` |

This step only creates `chat_threads`, `chat_messages`, `pending_actions` and `audit_log`. No helpers read or write them yet, and the existing forms don't write to `audit_log` yet. Their helpers are added by the specs that use them.

## Templates
- **Create:** none
- **Modify:** `templates/privacy.html`
  - In "4. Third Party Services", add a paragraph saying that the upcoming chat assistant sends the user's chat messages, and the expense data needed to answer them, to Groq (the AI model provider) to generate replies, and that LangSmith may be used to monitor the assistant, with message contents hidden in production.
  - In "3. Data Storage", add that deleted expenses are kept hidden, so they can be restored, and that chat history is kept until the user deletes it.
  - No other wording changes. No hardcoded URLs or inline styles.

## Files to change
- `database/db.py`
  - `init_db()`: `deleted_at` column (create and migrate), the expenses index, the four new tables and the messages index
  - `_EXPENSE_SCOPE`, `get_expense_by_id()`, `update_expense()`: hide deleted rows
  - `delete_expense()`: soft delete, docstring updated
- `app.py`
  - Remove `EXPENSE_CATEGORIES`, `MAX_AMOUNT`, `MAX_DESCRIPTION`, the four error messages, `_AMOUNT_PATTERN`, `_parse_amount()`, `_parse_iso()` and `validate_expense_form()`; import them from `validation`
  - Keep these names importable from `app` (tests use `from app import EXPENSE_CATEGORIES, validate_expense_form`)
  - `parse_date_range()` keeps working, using `_parse_iso` from `validation`
  - Call `load_dotenv()` from `python-dotenv` once at startup, before `from database.db import …` (which reads `SPENDLY_DB_PATH` at import time) and so also before `app.secret_key` is read, so a local `.env` file works; a missing `.env` is not an error
- `requirements.txt`: the four approved packages (see New dependencies)
- `tests/test_delete_expense.py`: change the raw-SQL checks that expect the row to be gone. A deleted expense must now still be in the table with `deleted_at` set, and must be missing from `/profile`, every total, and `get_expense_by_id()`. Every other assertion stays the same.
- `templates/privacy.html`: see Templates
- `render.yaml`: add `GROQ_API_KEY`, `LANGSMITH_API_KEY` with `sync: false`, and `LANGSMITH_TRACING` with value `"false"`, `LANGSMITH_HIDE_INPUTS` and `LANGSMITH_HIDE_OUTPUTS` with value `"true"`
- `CLAUDE.md`
  - Architecture: add `validation.py` (shared form and chat validation rules) and `docs/`
  - "No new pip packages": list the four approved packages, and say Hugging Face embedding packages are approved only in Step 15
  - Routes table: `POST /expenses/<id>/delete` soft-deletes (sets `deleted_at`) instead of hard-deleting
  - "Helpers that exist": every expense read and write filters `deleted_at IS NULL`; `delete_expense()` is a soft delete
  - Add the new tables and the environment variables (`GROQ_API_KEY`, `LANGSMITH_*`)

## Files to create
- `validation.py` (project root, next to `app.py`): the moved constants, `_AMOUNT_PATTERN`, `_parse_amount()`, `_parse_iso()` and `validate_expense_form()`, unchanged in behaviour. Pure functions only: no Flask imports, no DB access, no `request`. `validate_expense_form(form, today)` keeps its signature and return shape, and keeps accepting any mapping with `.get()` (a Flask form or a plain `dict`), so the chatbot can pass a dict later.
- `.env.example`: every environment variable with an empty or example value and a one-line comment: `SPENDLY_SECRET_KEY`, `SPENDLY_DB_PATH`, `GROQ_API_KEY`, `LANGSMITH_API_KEY`, `LANGSMITH_TRACING=false`, `LANGSMITH_PROJECT=spendly`. No real keys. (`.env` itself is already in `.gitignore`.)
- `tests/test_chatbot_foundation.py`: tests for this step (see Definition of done)

## New dependencies
Approved by the user for the chatbot work. Pin each to the latest stable version available at implementation time (check with `pip index versions <name>` or by installing), then record the exact versions in `requirements.txt`:
- `langgraph`: agent graph; later steps use its interrupt to pause at the Confirm card
- `langchain-groq`: Groq chat models (`openai/gpt-oss-20b`, `openai/gpt-oss-120b`) for LangGraph
- `langsmith`: tracing and the evaluation set
- `python-dotenv`: loads a local `.env` file

These are installed and listed in this step, but only `python-dotenv` is imported. No Hugging Face or embedding packages (they are approved for Step 15 only, and are for local development only).

## Rules for implementation
- No SQLAlchemy or ORMs, only raw `sqlite3` via `get_db()`
- Parameterised queries only (`?` placeholders), never f-strings or `%` formatting in SQL. The `ALTER TABLE` and `CREATE` statements are fixed strings with no user values.
- Passwords hashed with werkzeug (no auth changes in this step)
- Use CSS variables and never hardcode hex values (no CSS changes are expected in this step)
- All templates extend `base.html`
- No DB logic in `app.py` or `validation.py`; all SQL stays in `database/db.py`
- Every expense read, update and delete filters on `user_id = ?` and `deleted_at IS NULL`
- `init_db()` must be idempotent: running it twice, or on a database from before this step, must not fail or lose data
- Moving the validation must not change behaviour: the same inputs give the same values and the same error messages
- No new routes, templates, pages or JavaScript; no LLM calls and no API keys in code
- Never commit a real `.env` or any key
- All amounts are INR and shown with `₹`, never `$`
- Use `url_for()` for every internal link
- Don't change routes, templates or helpers beyond what is listed here

## Definition of done
- [ ] On a fresh database (delete `expense_tracker.db`, run `python app.py`), the app starts on port 5001, and `sqlite3 expense_tracker.db ".tables"` lists `audit_log`, `chat_messages`, `chat_threads`, `expenses`, `pending_actions` and `users`
- [ ] On a database created before this step (no `deleted_at` column, with existing expenses), starting the app adds `deleted_at` and keeps every existing expense visible on `/profile` with the same totals
- [ ] Starting the app twice in a row raises no error and creates no duplicate tables, indexes or demo data
- [ ] `PRAGMA index_list(expenses)` shows `idx_expenses_user_date` on `(user_id, date)`
- [ ] `PRAGMA foreign_key_list` for `chat_threads`, `pending_actions` and `audit_log` shows `users(id)` with `ON DELETE CASCADE`; deleting a user row that has no expenses (the `expenses` foreign key has no cascade and is unchanged in this step) removes that user's threads, their messages, pending actions and audit rows
- [ ] Inserting a `chat_messages` row with `role = 'system'`, a `pending_actions` row with `status = 'done'`, or an `audit_log` row with `source = 'api'` fails with a CHECK constraint error
- [ ] Logged in as `demo@spendly.com` / `demo123`, deleting "Weekly groceries" through the existing Delete page redirects to `/profile`; the row is gone from the list, the total drops from `₹6,800.50` to `₹6,350.50`, and the count drops from `8` to `7`
- [ ] After that delete, the row is still in the `expenses` table with `deleted_at` set, and `GET` / `POST /expenses/<id>/delete` and `GET /expenses/<id>/edit` for it return 404
- [ ] A deleted expense is left out of every date-filter preset on `/profile`, and out of the category breakdown (including the percentages)
- [ ] Adding, editing and the edit/add form errors behave exactly as before: the same values are saved and the same error messages are shown
- [ ] `validation.py` exists, has no Flask or `database` imports, and `from app import EXPENSE_CATEGORIES, validate_expense_form` still works
- [ ] `validate_expense_form({"amount": "499.99", "category": "Food", "date": "<today>", "description": ""}, today)` returns the cleaned values with no error
- [ ] `requirements.txt` lists `langgraph`, `langchain-groq`, `langsmith` and `python-dotenv` with exact versions, and `pip install -r requirements.txt` succeeds in a fresh virtualenv
- [ ] `.env.example` lists every variable above with no real keys, and a `.env` file with `SPENDLY_SECRET_KEY` set is loaded when running `python app.py`; the app still starts with no `.env` file
- [ ] `/privacy` mentions Groq, LangSmith, hidden (restorable) deleted expenses and chat history, and still extends `base.html`
- [ ] `CLAUDE.md` lists `validation.py`, the four approved packages, the soft delete and the new tables
- [ ] `pytest` passes: the new `tests/test_chatbot_foundation.py`, the updated `tests/test_delete_expense.py`, and every other existing test unchanged
