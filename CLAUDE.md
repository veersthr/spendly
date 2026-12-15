# CLAUDE.md

## Project overview

Spendly is a lightweight personal expense tracker built with FastAPI (served by Uvicorn) and SQLite. It moved from Flask in Step 17 without changing behaviour; see "FastAPI framework layer" below.

**Currency:** all amounts are in Indian Rupees (INR, ₹), never USD/$. Use the `₹` symbol in templates, seed data, and examples.

---

## Architecture
```
spendly/
├── app.py              # All routes — single file, no blueprints
├── validation.py       # Shared expense validation rules (forms + chatbot):
│                       #   validate_expense_form(), EXPENSE_CATEGORIES —
│                       #   pure functions, no web framework, no DB
├── chatbot/            # Chat assistant (Steps 11–14). No SQL here:
│   ├── __init__.py     #   answer(message, user_id, history=, thread_id=)
│   │                   #   -> {"reply", "action_id"}, is_available(),
│   │                   #   HISTORY_LIMIT / HISTORY_ITEM_MAX (shared with app.py)
│   │                   #   Step 14: MESSAGE_MAX (500), daily_limit()
│   │                   #   Step 16: SUMMARY_BATCH (8), SUMMARY_MAX (1000),
│   │                   #   summarise(), RateLimited (Groq rate limit)
│   ├── context.py      #   config_context(): (user_id, today) from the
│   │                   #   graph config; raises if the user id is missing;
│   │                   #   config_thread_id(): optional thread id (Step 13)
│   ├── periods.py      #   period names -> ISO dates (shared with Profile
│   │                   #   presets), format_inr(), EXPENSE_FIELDS /
│   │                   #   format_field(); pure functions
│   ├── search.py       #   Step 15: find_matches() by meaning —
│   │                   #   embeddings (local, NumPy) or SQL LIKE via
│   │                   #   db.py; backend(), set_embedder(); no SQL
│   ├── tools.py        #   LangChain tools: read-only TOOLS (RAG) and
│   │                   #   EXPENSE_TOOLS (prepare_* only create pending
│   │                   #   actions); user id comes from the graph config
│   └── graph.py        #   LangGraph: orchestrator (router, sees recent
│                       #   turns) -> RAG agent or Expense agent <-> tools;
│                       #   ends at a Confirm card; last 12 thread messages
│                       #   go to the model as history; Step 16: the
│                       #   thread summary (data, before the history),
│                       #   summarise(), is_rate_limit(), Groq limits note
├── database/
│   └── db.py           # SQLite helpers: get_db(), init_db(), seed_db(),
│                       #   get_user_by_email(), create_user(),
│                       #   get_user_by_id(), create_expense(),
│                       #   get_expense_by_id(), update_expense(),
│                       #   delete_expense(),
│                       #   get_user_expenses(),
│                       #   get_expense_summary(), get_category_totals()
│                       #   (last three take optional start_date/end_date);
│                       #   Step 12: get_deleted_expense(s)(),
│                       #   restore_expense(), *_pending_action() helpers;
│                       #   Step 13: chat thread/message helpers;
│                       #   Step 14: claim_chat_message(),
│                       #   release_chat_message(), get_chat_usage();
│                       #   Step 15: description vector + search helpers;
│                       #   Step 16: chat summary helpers
├── docs/               # chatbot_reference.md (chatbot roadmap), PROJECT_DIAGRAM.md,
│                       #   routing_eval.md (router cases, run by hand),
│                       #   search_eval.md (search cases, run by hand),
│                       #   chat_eval.md (Step 16: 30 cases, pass mark 27)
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
├── requirements-embeddings.txt  # Step 15, local only: numpy +
│                       #   sentence-transformers (on top of requirements.txt)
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
- Error handling: use `abort(code)` / `abort_json(code, **body)` from `app.py` for HTTP errors, not bare `return "error string"` or a raw `HTTPException` (they keep the old error pages and JSON bodies)

---

## Tech constraints

- **FastAPI only** — no Flask, no Django, no other web frameworks
- **SQLite only** — no PostgreSQL, no SQLAlchemy ORM, no external DB
- **Vanilla JS only** — no React, no jQuery, no npm packages
- **No new pip packages** — work within `requirements.txt` as-is unless explicitly told otherwise. Approved for the chatbot (Step 10): `langgraph`, `langchain-groq`, `langsmith`, `python-dotenv`. Hugging Face / embedding packages are approved only for Step 15, for local development only. Approved for FastAPI (Step 17): `fastapi`, `uvicorn`, `python-multipart`, `itsdangerous` (signed session cookie), `httpx` (`TestClient`), `jinja2` (templates; it used to arrive with Flask). `werkzeug` stays only for password hashes and its HTML error pages
- Python 3.10+ assumed — f-strings and `match` statements are fine

---

## FastAPI framework layer (Step 17)

The top of `app.py` holds a small layer that keeps Flask's behaviour byte for byte (spec: `.claude/specs/17-flask-to-fastapi.md`). Use it in every route:

- **Routes:** `@app.api_route(path, methods=GET | GET_POST | POST)`, all in `app.py` (no `APIRouter`), plain `def` (FastAPI runs them in a thread pool; SQLite and Groq calls block). Route function names are the `url_for()` endpoint names. Every row id in a path uses the `db_id` convertor (`DB_ID`, e.g. `{id:db_id}`, `{thread_id:db_id}`; `DbIdConvertor`: outside 1 to 2⁶³−1 → 404 via `IdOutOfRange`; `SpendlyRoute` keeps a wrong method a 405). No typed query/body parameters: they would answer 422
- **Requests:** `request.session` for the session; `query_args(request)` for the query string and `body: RequestBody = Depends(read_body)` then `body.form()` / `body.json()` (= Flask's `get_json(silent=True)`) for the body; `.get()` returns the first value, as in Flask. A body over `MAX_CONTENT_LENGTH` (16 KB) is never read and is a 413 only when the route asks for it
- **Responses:** `render_template(request, name, **ctx)` (templates get `request` with `.endpoint`, `session`, `csrf_token()` and the relative `url_for()`), `redirect(url)` (302), `jsonify(**body)` (`SortedJSONResponse`: Flask's exact JSON bytes), `abort(code)` / `abort_json(code, **body)`; `/docs` and `/openapi.json` are off
- **Helpers take the request:** `current_user(request)`, `csrf_token(request)`, `check_csrf(request)`, `require_chat_user(request)`
- **Tests:** the `client` fixture is `conftest.SpendlyClient`, Flask's test-client API on Starlette's `TestClient` (`session_transaction()` signs the cookie with `app.SECRET_KEY`)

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
pip install -r requirements-embeddings.txt   # optional, local only: search by meaning (Step 15)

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
| `GET /chat` | Implemented (Steps 11, 13, 14) — renders `chat.html` with the user's saved threads (sidebar, newest first, max 50) and a "New chat" link; optional `?thread=<id>` renders that thread's messages and sends new messages to it (malformed, missing or foreign id → 404); shows an "unavailable" notice and a disabled form when `GROQ_API_KEY` is not set (saved messages still shown); Step 14: the textarea has `maxlength` 500 and a character counter, a "N of M messages left today" line, and at the daily limit a "resets tomorrow" notice and a disabled form (threads still open and delete); same logged-out / deleted-user redirects as `/expenses/add` |
| `POST /chat/message` | Implemented (Steps 11–14) — JSON `{"message", "thread_id"?}` → `{"reply", "action", "thread_id", "thread_url", "thread_title", "thread_delete_url", "messages_left"}` via `chatbot.answer()` for the session user (body `user_id` is ignored); no `thread_id` creates a thread titled from the message (≤ 60 chars); a `thread_id` that is not an integer in SQLite's id range (1 to 2⁶³−1) → 400, a missing/foreign one → 404 (model not called); the last `chatbot.HISTORY_LIMIT` (12) stored messages go to the model as history, each cut to 2,000 characters; the message and reply are saved together after a successful reply; if the model or the save fails, nothing is saved, a just-created thread is removed and the route returns 503; if the thread is deleted while the model answers → 404; `action` is a Confirm card (`id`, `kind`, `title`, `fields`, `expires_at`, `confirm_url`, `cancel_url`) or `null`; 401 logged out, 403 bad/missing `X-CSRF-Token`, 400 blank/non-JSON, 503 no key or model error (logged, never returned). Step 16: for an existing thread, before the model is called, `refresh_summary()` folds messages older than the last 12 into the thread's summary once at least `chatbot.SUMMARY_BATCH` (8) are waiting (one `chatbot.summarise()` call with at most `SUMMARY_BATCH_MAX` (16) messages; any failure is logged without text and ignored, and pauses summaries for `SUMMARY_RETRY_SECONDS` (300)) and passes it to `chatbot.answer(summary=)` only when there is one; a Groq rate limit while answering (`chatbot.RateLimited`) → 429 `{"error": "rate_limited"}` (nothing saved, a just-created thread removed, the message still counts; the page says "try again in a minute" and keeps the form and the text). Step 14 limits, in this order: 413 `{"error": "too_long", "limit": 500}` for a stripped message over `chatbot.MESSAGE_MAX` characters (after the 400 checks), then thread checks, then 503 no key, then 429 `{"error": "daily_limit", "limit": N}` at the daily limit or 429 `{"error": "busy"}` while the user's previous message is still waiting for its reply (one at a time per user; neither is logged or counted); a message counts once it passes every check, even if the model then fails, and the route always calls `release_chat_message()` when it ends. The request reads `date.today()` once for the claim, the release and `messages_left`. Never saves an expense |
| `POST /chat/threads/<id>/delete` | Implemented (Step 13) — deletes the session user's thread, its messages and its pending actions (cascade); returns `{"status": "deleted", "chat_url"}`; never touches `expenses` or `audit_log`; 401 / 403 (CSRF) / 404 missing, foreign or out of range; `GET` → 405 |
| `POST /chat/actions/<id>/confirm` | Implemented (Step 12) — applies a pending chat change via `confirm_pending_action()` (one transaction: claim, change, `audit_log` row); 401 logged out, 403 CSRF, 404 missing/foreign, 409 already handled or the expense changed, 410 expired (10 minutes); body ignored |
| `POST /chat/actions/<id>/cancel` | Implemented (Step 12) — marks a pending chat change `cancelled`; never touches expenses; 401 / 403 / 404, 409 if no longer pending |

**Do not implement a stub route unless the active task explicitly targets that step.**

---

## Warnings and things to avoid

- **Never use raw string returns for stub routes** once a step is implemented — always render a template
- **Never hardcode URLs** in templates — always use `url_for()`
- **Never put DB logic in route functions** — it belongs in `database/db.py`
- **Never install new packages** mid-feature without flagging it — keep `requirements.txt` in sync
- **Never use JS frameworks** — the frontend is intentionally vanilla
- **`database/db.py` helpers that exist:** `get_db()`, `init_db()`, `seed_db()`, `get_user_by_email()`, `create_user()`, `get_user_by_id()`, `create_expense()`, `get_expense_by_id()`, `update_expense()`, `delete_expense()` (these write/read helpers take an optional `conn=` so `confirm_pending_action()` can run them inside its transaction; all three filter on `id = ? AND user_id = ? AND deleted_at IS NULL`; the last two return the rowcount; `delete_expense()` is a soft delete that sets `deleted_at`, it never removes the row), `get_user_expenses()`, `get_expense_summary()`, `get_category_totals()` (the last three accept optional `start_date=None, end_date=None` ISO bounds, inclusive; every expense query filters on `user_id = ?` and `deleted_at IS NULL` via `_EXPENSE_SCOPE`), and from Step 12 `get_deleted_expenses()`, `get_deleted_expense()`, `restore_expense()` (these three filter `deleted_at IS NOT NULL`), `create_pending_action()`, `get_pending_action()`, `cancel_pending_action()`, `confirm_pending_action()` (the only code path that applies a chat change; returns a `ConfirmResult` with an outcome constant such as `db.CONFIRMED` / `db.CONFLICT`; in one transaction it refuses an edit/delete/restore whose expense no longer matches the card, re-validates with `validate_expense_form()`, and writes `audit_log` with `source = 'chat'`; `create_pending_action()` takes an optional `thread_id=`), and from Step 13 `create_chat_thread()`, `get_chat_threads()`, `get_chat_thread()`, `get_chat_messages()` (optional `limit` = the last N, oldest first; owner checked through a join), `add_chat_exchange()` (one transaction: ownership check, bump `updated_at`, user + assistant rows; False if not the user's thread), `delete_chat_thread()` (rowcount; messages and pending actions go by cascade), and from Step 14 `claim_chat_message(user_id, day, limit)` (one atomic UPSERT on `chat_usage` that counts the message and locks the user via `busy_until` for at most `CHAT_BUSY_SECONDS` (120); returns `db.CHAT_CLAIMED`, `db.CHAT_LIMIT` (also when `limit <= 0`) or `db.CHAT_BUSY`), `release_chat_message(user_id, day)` (clears the lock) and `get_chat_usage(user_id, day)` (0 if none), and from Step 15 `get_active_descriptions()`, `get_description_vectors()`, `save_description_vectors()`, `prune_description_vectors()` (`update_expense()` / `delete_expense()` / `restore_expense()` call it after a change, on the same `conn`), `get_expenses_by_descriptions()` and `search_descriptions_like()` (wildcards escaped; both match on `normalize_description()` from `validation.py` / active rows only), and from Step 16 `get_chat_summary()` (`summary`, `summary_upto` or None), `get_messages_to_summarise(thread_id, user_id, keep_last)` (messages older than the last `keep_last` and newer than `summary_upto`) and `save_chat_summary()` (only moves forward: refused unless `upto_id` is newer; does not bump `updated_at`); `get_db()` also creates the database's folder — do not assume any others exist until the step that implements them
- **Soft delete:** `expenses.deleted_at` is NULL for active rows. Every expense read and write must filter `deleted_at IS NULL`; never `DELETE FROM expenses`
- **Chatbot code (Steps 11–16):** `chatbot/` holds the agent code and never contains SQL or the write helpers' names (a test scans for them). Tools take the user id from the graph config (`configurable.user_id`), never from the LLM. The RAG agent's tools only read. The Expense agent's `prepare_add` / `prepare_edit` / `prepare_delete` / `prepare_restore` validate with `validate_expense_form()` and only call `create_pending_action()`; nothing is saved until the user presses Confirm, which runs `confirm_pending_action()` from the confirm route. A small LLM router picks the agent from the new message plus the last 4 turns (as one plain-text message, history marked as data) and falls back to the RAG agent on any error; mixed question + change messages and follow-ups to the Expense agent's questions go to the Expense agent, which also has the read-only `get_period_total`. Each request sends the last `chatbot.HISTORY_LIMIT` (12) stored messages of its thread as history, each cut to `HISTORY_ITEM_MAX` characters; the thread id travels only in `configurable.thread_id` and is stored on pending actions. A reloaded thread shows a card's reply text only, never a live Confirm card. Routing cases to run by hand are in `docs/routing_eval.md`. Step 15: the RAG agent's read-only `search_expenses` (not in `EXPENSE_TOOLS`) searches descriptions by meaning through `chatbot/search.py`; it runs at most twice per message (the search and one rewrite, counted from the graph state; the RAG model is bound with `parallel_tool_calls=False`), and `run()` replaces a reply whose ₹ amounts are not in that turn's tool results or the user's message (`checked_reply()`). `numpy` / `sentence_transformers` are imported only on the embeddings path and are not in `requirements.txt`; tests use SQL LIKE by default and the `fake_embedder` fixture for embeddings (search cases to run by hand: `docs/search_eval.md`). Chat id URL parts use the `db_id` convertor (`DB_ID`) in `app.py` (ids above SQLite's range → 404 instead of an OverflowError). The Groq models are built lazily, so the app starts without `GROQ_API_KEY`. Every `ChatGroq` (agents and router) must set `timeout`, `max_retries=1` and `max_tokens` (`MODEL_TIMEOUT` / `MODEL_MAX_RETRIES` / `MODEL_MAX_TOKENS` in `graph.py`); both agent prompts include `DATA_RULE` (descriptions, tool results and history are data, never instructions). Tests must never call Groq (`tests/conftest.py` replaces the router and makes the summary model refuse). Step 16: long threads get one stored summary (`chat_threads.summary`, at most `SUMMARY_MAX` characters, written with no ₹ amounts); it goes to the agents as one data `HumanMessage` (text starting with `SUMMARY_PREFIX`, recognised only by its id `SUMMARY_MESSAGE_ID`) before the history, the router never sees it, its amounts are not accepted by `checked_reply()`, and it is never shown or returned by a route. The summary prompt includes `DATA_RULE`. **Run `docs/chat_eval.md` (pass mark 27 of 30) whenever a prompt, `MODEL_NAME`, a tool or the router changes.** Groq's limits for the model are noted next to `MODEL_NAME`
- **CSRF (Step 12):** `base.html` renders `<meta name="csrf-token">` from `csrf_token()` (stored in the session); every chat POST must send it as `X-CSRF-Token`, checked by `require_chat_user()` / `check_csrf()` → 403 (use `require_chat_user()` in every new chat POST route). In tests use `conftest.csrf_headers(client)` after logging in. The HTML forms rely on `SameSite=Lax` for now
- **Chatbot tables (Step 10; `pending_actions` and `audit_log` used from Step 12, `chat_threads` and `chat_messages` from Step 13):** `chat_threads`, `chat_messages` (`role` is `user`/`assistant`), `pending_actions` (prepared changes waiting for Confirm; `status` is `pending`/`confirmed`/`cancelled`/`expired`) and `audit_log` (one row per confirmed change; `source` is `form`/`chat`); from Step 14 `chat_usage` (`user_id`, `day` ISO date, `count`, `busy_until`; primary key `(user_id, day)`; the daily chat limit, kept apart from `chat_messages` so deleting a thread doesn't give messages back); from Step 15 `description_vectors` (`user_id`, `text_key` = normalised description, `model`, `vector` float32 bytes; primary key `(user_id, text_key, model)`; one row per distinct active description, embedded lazily at search time). From Step 16 `chat_threads.summary` / `summary_upto` (the thread's summary of older messages and the newest message id in it; added by migration). Their `user_id` foreign keys use `ON DELETE CASCADE`. `init_db()` creates them and migrates older databases (adds `deleted_at`, `idx_expenses_user_date`)
- **Environment variables** (on Render's free plan `render.yaml` sets `SPENDLY_DB_PATH=data/spendly.db`, which is erased on restart, redeploy or spin-down)**:** `SPENDLY_SECRET_KEY`, `SPENDLY_ENV` (`production`, any case, checked by `is_production()` in `app.py`, makes a missing secret key a startup error), `FLASK_DEBUG` (`1` turns on Uvicorn auto-reload for `python app.py`; name kept from Flask), `SPENDLY_DB_PATH`, `GROQ_API_KEY`, `LANGSMITH_API_KEY`, `LANGSMITH_TRACING`, `LANGSMITH_PROJECT`, `SPENDLY_SEARCH_BACKEND` (blank/`auto`, `like`, `embeddings`; Step 15), `SPENDLY_EMBEDDING_MODEL` (blank → `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`), `HUGGINGFACE_KEY` (optional; only authenticates the local model download, never sent with expense data), `SPENDLY_CHAT_DAILY_LIMIT` (unset or blank → 50; 0 turns chat off, and so does an invalid or negative value, with a warning; the day is the server's `date.today()`), `LANGSMITH_HIDE_INPUTS` / `LANGSMITH_HIDE_OUTPUTS` / `LANGSMITH_HIDE_METADATA` (only `true` counts; `hide_trace_data()` in `app.py` sets blank ones to `true` in production; it runs right after `load_dotenv()`, before any project import, because LangSmith reads them once per process) (see `.env.example`). `app.py` loads a local `.env` with `load_dotenv()` before importing `database.db`. Never commit `.env` or keys
- **FK enforcement is manual** — SQLite foreign keys are off by default; `get_db()` must run `PRAGMA foreign_keys = ON` on every connection
- **Auth state lives in the session** (`SpendlySessionMiddleware`, Starlette's with signatures refused after `SESSION_LIFETIME` = 31 days as in Flask; cookie `session`, signed, `SameSite=Lax`, HttpOnly, `Secure` in production, browser-session lifetime)**:** `session["user_id"]` and `session["user_name"]` are set on login and cleared on logout. The secret key comes from `SPENDLY_SECRET_KEY` (dev fallback in `app.py`, refused when `SPENDLY_ENV=production`). `MAX_CONTENT_LENGTH` is 16 KB
- The app runs on **port 5001** (`python app.py`; production: `uvicorn app:app --host 0.0.0.0 --port $PORT --workers 1`) — don't change this 
