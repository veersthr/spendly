# Spec: Flask to FastAPI Migration

## Overview
Steps 1–16 built Spendly on Flask. This step swaps the **web framework only**, from Flask to FastAPI (served by Uvicorn). It is a pure port: every URL, method, status code, redirect, JSON body, template, inline error, limit, session rule and CSRF check stays exactly as it is today. `database/db.py`, `validation.py`, `chatbot/`, `templates/`, `static/` and the database schema are **not changed**. The goal is that a user, the browser JS and the 886 existing tests cannot tell the difference. Because of that, this spec puts the safeguards (baseline, gates, rollback) first and the code second.

Out of scope: async database access, an `APIRouter` split, Pydantic request models that change error shapes, the OpenAPI docs UI (turned off), new features, any change to the chatbot, the schema or the templates' HTML.

### Changes after planning and implementation
- **Test count:** the suite is 1214 tests (886 `def test_` lines, plus parametrised cases). The gate was 1214 passed.
- **The 16 KB limit is not a middleware.** Flask raises 413 only when the body is read, so a 17 KB logged-out or bad-CSRF POST stays a 302/401/403. `read_body` reads at most 16 KB, and `body.form()` / `body.json()` raise 413 only when called.
- **Chat ids:** a `chat_id` convertor plus `SpendlyRoute`. Out of range with the right method → 404; with the wrong method → 405 (`GET /chat/threads/0/delete` is a 405 in Flask too).
- **The edit/delete path parameter stays `id`,** because the templates call `url_for(..., id=...)`.
- **Byte-identical responses:** Flask's `jsonify` bytes (sorted keys, ASCII escapes, trailing newline), Werkzeug's HTML for redirects and 404/405/413/500 (405 keeps `Allow` with OPTIONS), and first-value `.get()` for form and query.
- **pytest-flask** was removed in Phase 1, not Phase 4, once the adapter replaced it.
- **jinja2==3.1.6** is pinned in `requirements.txt`. It used to come with Flask; the fresh-venv gate caught it.
- **Known differences:**
  - `OPTIONS` requests answer 405 (Flask: 200). There is no CORS and nothing sends them.
  - Session cookies have a new format, so everyone is logged out once on deploy.
- **The "no flask" grep** is narrowed to imports: `app.py` mentions Flask only in comments and in the `FlaskJSONResponse` name, and two existing test assertions contain the word "flask".
- **Snapshot result:** 130 requests (every route, logged out and in, errors, limits, chat flows) are byte-identical between Flask and FastAPI.
- **After code review:**
  - **Session age (fixed regression).** Flask refused signed sessions older than 31 days. Starlette with `max_age=None` accepted them forever. `SpendlySessionMiddleware` now refuses them after `SESSION_LIFETIME` (31 days), and the cookie still ends with the browser session.
  - **Secure cookie.** The session cookie is now `Secure` in production (`https_only=is_production()`). This is a deliberate change from Flask.
  - **Expense ids out of range.** `/expenses/{id}/edit` and `/delete` use the `db_id` convertor, so an id above 2⁶³−1 is a 404 instead of a 500. This is a deliberate change; it is the only snapshot difference.
  - **Deep JSON.** `RecursionError` is treated as bad JSON. Under the 16 KB limit it cannot happen on CPython 3.12, so this is only a safeguard.
- **Pre-existing, not fixed:** `test_15::TestFallback::test_embedder_error_falls_back_to_like` fails in a venv without numpy (it does not skip), (the old 500 for `/expenses/<id over 2^63>/edit` is fixed above).

## Depends on
- Steps 1–16 complete and merged. `main` at `9c299a1` is the baseline.
- `CLAUDE.md` "Flask → FastAPI migration (in progress)" section and the approved packages in "Tech constraints"

## Safeguards (the app must never be broken)
1. **Branch only.** All work is on `feature/flask-to-fastapi`. `main` is not touched until the PR is merged. Render deploys are **manual**, so production keeps running Flask until someone deploys by hand after merging.
2. **Baseline first (Phase 0).** Before any change:
   - run the full `pytest` on Flask and record the result (886 tests, all must pass)
   - tag the starting point: `git tag pre-fastapi main`
   - save an **HTML snapshot** of every page (logged out and logged in, with seed data), plus the status code, `Location` and JSON body of every route in the routes table, including the error cases, to a scratch folder. Use the Flask test client. Normalise the CSRF token and today's date.
3. **One phase = one commit.** The full test suite must be green after every phase. A phase that cannot get to green is reverted with `git revert` (or `git reset --hard` to the previous phase commit), never patched forward with weakened tests.
4. **Tests are the contract.** Test **assertions are not changed.** Only these test-side changes are allowed, each listed in the plan:
   - `tests/conftest.py`: the app/client fixtures, `csrf_headers()` and the new test-client adapter (see Phase 1)
   - the `client` override in `tests/test_15-semantic-search.py:47`
   - `app.app_context()` blocks in `tests/test_profile_categories.py` (4, setup only, not assertions)
   - the config-file assertions that name the old stack: `tests/test_10-chatbot-foundation.py:852` (requirements must list `flask` / `gunicorn`, now `fastapi` / `uvicorn`) and `:914` (`render.yaml` contains `gunicorn app:app`, now `uvicorn app:app`)

   Any other test that fails is a bug in the port, not in the test.
5. **Snapshot diff (Phase 3 gate).** Re-run the Phase 0 snapshot script against FastAPI. HTML, status codes, `Location` paths and JSON bodies must match byte for byte, after the same normalisation.
6. **Manual smoke test** (Phase 5) on `python app.py` at `http://localhost:5001` before the PR: register, login, profile with date presets, add/edit/delete expense, chat (send, Confirm card, cancel, thread delete), logout.
7. **Rollback after merge:** `git revert` the merge commit on `main`, or check out the `pre-fastapi` tag and redeploy by hand on Render. The SQLite schema is unchanged, so rolling back needs no data migration. Sessions use a different cookie format, so users are logged out once in either direction. That is harmless.

## Phases
These replace the six route-group phases in `CLAUDE.md`. `app.py` is one module and the tests import it as a whole, so a half-Flask, half-FastAPI `app.py` cannot keep the suite green. The port of `app.py` is therefore one phase, and everything around it is split off so each step is small and green.

| Phase | What | Gate |
|---|---|---|
| 0 | Baseline: full pytest green on Flask, tag `pre-fastapi`, snapshot script and snapshots | 886 passed |
| 1 | **Test-client adapter on Flask.** Add `SpendlyClient` in `conftest.py` and a `client` fixture that uses it, and remove the reliance on pytest-flask. Still Flask underneath. This proves the adapter before the framework changes. | full pytest green, no assertion changes |
| 2 | Install `fastapi`, `uvicorn`, `python-multipart`, `itsdangerous`, `httpx`; add them to `requirements.txt` (Flask still installed) | full pytest green |
| 3 | **Port `app.py`** to FastAPI (rules below), switch the adapter's backend to Starlette `TestClient` | full pytest green + snapshot diff clean |
| 4 | Remove `flask`, `pytest-flask`, `gunicorn` from `requirements.txt`; start commands in `render.yaml`, `railway.json`, `README.md` → `uvicorn app:app --host 0.0.0.0 --port $PORT`; the two allowed config-test assertion updates | full pytest green in a **fresh venv** from `requirements.txt` |
| 5 | Docs: `CLAUDE.md` (overview, code style, routes table wording, Commands, remove the "in progress" section), manual smoke test | smoke test passes |

## Routes
No new routes, and no removed routes. All 16 routes keep their method(s), path, behaviour and check order:
`GET /`, `GET|POST /register`, `GET|POST /login`, `GET /terms`, `GET /privacy`, `GET /profile`, `GET|POST /expenses/add`, `GET|POST /expenses/<id>/edit`, `GET|POST /expenses/<id>/delete`, `GET /chat`, `POST /chat/message`, `POST /chat/threads/<id>/delete`, `POST /chat/actions/<id>/confirm`, `POST /chat/actions/<id>/cancel`, `GET /analytics`, `GET /logout`.

FastAPI's `/docs`, `/redoc` and `/openapi.json` are **disabled** (`FastAPI(docs_url=None, redoc_url=None, openapi_url=None)`) so no new public URLs appear.

## Database changes
No database changes. `database/db.py` is not edited. `werkzeug.security.generate_password_hash` stays there, and `check_password_hash` stays in `app.py`, so existing password hashes keep working.

## Porting rules for `app.py` (Phase 3)
**Module and startup**
- The module stays `app.py`, the object stays `app` (`from app import app`, `uvicorn app:app`).
- Keep the import order the source-scan tests check: `load_dotenv()` → `hide_trace_data()` → project imports.
- `init_db()` / `seed_db()` still run at import.
- `python app.py` runs `uvicorn.run(app, port=5001)`. When `FLASK_DEBUG=1` it runs `uvicorn.run("app:app", port=5001, reload=True)`. The variable keeps its name, so `.env` files keep working.
- Logging goes through `logging.getLogger("app")` (Flask's `app.logger` name), with the same levels and messages, so the `caplog` tests still match.

**Sessions**
- `SessionMiddleware(secret_key=<same SPENDLY_SECRET_KEY rule, same RuntimeError in production>, same_site="lax", https_only=False, max_age=None)`.
- `max_age=None` keeps Flask's browser-session cookie.
- `request.session` replaces `session`. Key names `user_id`, `user_name` and the CSRF token key are unchanged.
- `session.clear()` → `request.session.clear()`.

**Templates**
- `Jinja2Templates(directory="templates")`.
- Templates are **not edited**. To keep them working unchanged, every render gets the same names Flask provided:
  - `request`
  - `session` (= `request.session`)
  - `csrf_token` (the existing function, bound to the request)
  - `url_for` (the Flask-compatible helper below)
- `request.endpoint` (used in `base.html` for the active nav link) must keep working. Give the template a request-like object whose `.endpoint` is the matched route's `name`, for example a small wrapper. Route names equal the old Flask endpoint names (`landing`, `profile`, `chat`, `analytics`, ...).

**`url_for` helper (used by templates and by `thread_payload`)**
- Flask-compatible and **relative**, e.g. `/chat?thread=5`, not `http://testserver/chat?thread=5`. A test asserts the exact string.
- Path parameters are filled through `app.url_path_for(name, **path_params)`. Any remaining keyword arguments become the query string, in call order, encoded like Flask.
- `url_for('static', filename=...)` maps to the mounted `StaticFiles` (`app.mount("/static", StaticFiles(directory="static"), name="static")`).

**Path parameters**
- Use Starlette convertors in the path (`/expenses/{expense_id:int}/edit`), so a non-numeric id is a **404 at routing, never a 422**.
- `CHAT_ID` becomes a registered custom convertor (`register_url_convertor`) that only matches 1 to 2⁶³−1, so out-of-range ids are still a 404.
- Never use FastAPI's typed path or body parameters in a way that can return 422. Every validation error keeps its current status code and body.

**Requests**
- Forms: `await request.form()` gives a `FormData` with `.get()`, which is passed to `validate_expense_form()` unchanged.
- Because the routes are sync, read the form through a small `async` dependency, or make only the parsing step async. The DB and Groq calls stay in a plain `def` (thread pool).
- JSON: reproduce `get_json(silent=True)` exactly. Read the body; return None on wrong content type or bad JSON. That keeps the existing 400 behaviour, including the raw `"{not json"` test.

**Responses**
- Redirects: `RedirectResponse(url, status_code=302)`. Starlette's default is 307, which would break 47 tests.
- JSON: `JSONResponse` with the same body and `application/json`.
- `abort_json()` becomes a raised exception with a handler that returns that exact body. It must not use the FastAPI `{"detail": ...}` wrapper.
- `abort(404/401/403/...)` for non-JSON routes: `HTTPException` plus an exception handler that returns the same body Flask's default error page returned for the status codes the tests and snapshots check. Snapshot diff decides.

**Request size**
- `MAX_CONTENT_LENGTH` 16 KB becomes a pure ASGI middleware. It returns 413 when `Content-Length` > 16 384, or when a streamed body passes it.
- The chat's own 413 `{"error": "too_long", "limit": 500}` is unchanged.

**Errors and auth**
- 405 for wrong methods comes from Starlette routing. It is checked in the snapshot.
- CSRF: `csrf_token()`, `check_csrf()` (`compare_digest` on `X-CSRF-Token`) and `require_chat_user()` keep their names and order (401 before 403). They now take `request`.

## Test-client adapter (Phase 1)
`tests/conftest.py` gets a `SpendlyClient` that wraps the real client and gives tests the Flask test-client API they already use:
- `get` / `post` with `data=`, `json=`, `headers=`, `content_type=`, `follow_redirects=` (**default False**, as in Flask)
- the response wrapper exposes:
  - `status_code`
  - `headers` (including a relative-or-absolute `Location`; tests use `endswith` / `in`)
  - `data` (bytes)
  - `get_data(as_text=...)`
  - `get_json()`
  - `mimetype`
- `session_transaction()`: a context manager that decodes the current session cookie, yields a dict and writes it back, signed.
  - Flask backend (Phase 1): delegates to Flask.
  - FastAPI backend (Phase 3): uses `itsdangerous.TimestampSigner` with the app's secret key, in the same format as Starlette's `SessionMiddleware`.
- the `app` fixture keeps pointing `db.DB_PATH` at a temp database. The autouse stubs (`no_real_router`, `no_real_summariser`, `search_like_backend`, `fake_embedder`) are unchanged. **No test may ever call Groq.**

## Templates
- **Create:** none
- **Modify:** none. Rendered HTML must match the Phase 0 snapshots.

## Files to change
- `app.py`: the port
- `tests/conftest.py`: adapter and fixtures
- `tests/test_15-semantic-search.py`: `client` override only
- `tests/test_profile_categories.py`: `app_context()` setup only
- `tests/test_10-chatbot-foundation.py`: the two stack-name assertions only
- `requirements.txt`, `render.yaml`, `railway.json`, `README.md`
- `CLAUDE.md`

## Files to create
- `.claude/specs/17-flask-to-fastapi.md` (this file)
- `.claude/plans/17-flask-to-fastapi-plan.md` (next step)
- the snapshot script and snapshots live in the session scratchpad, not in the repo

## New dependencies
Approved in `CLAUDE.md`, versions pinned in `requirements.txt`:
- `fastapi`
- `uvicorn`
- `python-multipart` (form parsing)
- `itsdangerous` (session signing)
- `httpx` (Starlette `TestClient`)

Removed in Phase 4: `flask`, `pytest-flask`, `gunicorn`. **Kept:** `werkzeug` (password hashes), `pytest`, `langgraph`, `langchain-groq`, `langsmith`, `python-dotenv`.

## Rules for implementation
- No SQLAlchemy or ORMs
- Parameterised queries only. No SQL is added anywhere: `app.py` still calls only `database/db.py` helpers
- Passwords hashed with werkzeug (unchanged: `generate_password_hash` in `db.py`, `check_password_hash` in `app.py`)
- Use CSS variables — never hardcode hex values (no CSS changes in this step)
- All templates extend `base.html` (no template changes in this step)
- Do **not** edit `database/db.py`, `validation.py`, `chatbot/`, `templates/`, `static/`
- All routes stay in `app.py`; no `APIRouter` modules, no blueprints
- Route functions that touch SQLite or Groq are plain `def`, never `async def`
- No 422 responses anywhere; no `{"detail": ...}` bodies where the old app returned something else
- Never weaken, skip, `xfail` or delete a test to get to green
- Commit at the end of each phase with the gate passing; never commit a red suite
- Port 5001 stays

## Definition of done
- [ ] `pytest` passes: 886 tests, 0 skipped that were not skipped before. Only the allowed test-side changes (Safeguard 4) appear in `git diff main -- tests/`
- [ ] `grep -rn "flask" app.py tests/ requirements.txt` finds nothing (`werkzeug` remains)
- [ ] Phase 0 snapshot diff is clean: same HTML, status codes, `Location` paths and JSON bodies for every route and error case
- [ ] `git diff main -- database/ validation.py chatbot/ templates/ static/` is empty
- [ ] `python app.py` serves on port 5001; `FLASK_DEBUG=1 python app.py` reloads on change
- [ ] In a fresh venv, `pip install -r requirements.txt` then `pytest` passes
- [ ] `/docs`, `/redoc`, `/openapi.json` return 404
- [ ] `/expenses/abc/edit` → 404 (not 422); `/chat/threads/99999999999999999999/delete` → 404; `GET /chat/message` → 405
- [ ] A 17 KB POST → 413; a 501-character chat message → 413 `{"error": "too_long", "limit": 500}`
- [ ] Logged-out `/profile` → 302 to `/login`; chat POST without `X-CSRF-Token` → 403; logged out → 401
- [ ] `SPENDLY_ENV=production` with no `SPENDLY_SECRET_KEY` still refuses to start
- [ ] Manual smoke test (Safeguard 6) passes in the browser
- [ ] `render.yaml`, `railway.json`, `README.md` use `uvicorn app:app --host 0.0.0.0 --port $PORT`
- [ ] `CLAUDE.md` describes the FastAPI app and the "in progress" section is removed
- [ ] `pre-fastapi` tag exists for rollback
