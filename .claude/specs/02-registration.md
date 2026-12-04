# Spec: Registration

## Overview
Make the existing registration page functional. Today `GET /register` only renders a form whose `POST` has nowhere to go. This step adds form handling so a visitor can create a Spendly account: input is validated, the password is hashed, the user is stored in SQLite, and the visitor is redirected to the login page. It builds on the data layer from Step 1 and is the prerequisite for login (Step 3).

## Depends on
- Step 1 — Database setup (`users` table, `get_db()`, `init_db()`).

## Routes
- `GET /register` — render the registration form (already implemented, keep) — public
- `POST /register` — validate the form, create the user, redirect to `/login` on success; re-render the form with an error on failure — public

Same URL as the existing route: extend `register()` with `methods=["GET", "POST"]`. No other routes change. `/login` and `/logout` stay as they are.

## Database changes
No database changes. The `users` table in `database/db.py` already has `id`, `name`, `email UNIQUE NOT NULL`, `password_hash`, `created_at`.

New helper functions in `database/db.py` (DB logic must not live in routes):
- `get_user_by_email(email)` — returns a `sqlite3.Row` or `None`.
- `create_user(name, email, password)` — hashes the password with `generate_password_hash`, inserts the row, returns the new user id. Lets `sqlite3.IntegrityError` propagate on a duplicate email so the route can handle the race between check and insert.

## Templates
- **Create:** none
- **Modify:** `templates/register.html`
  - Replace the hardcoded `action="/register"` with `action="{{ url_for('register') }}"`.
  - Re-populate `name` and `email` from the submitted values on error (never the password).
  - Keep the existing `{% if error %}` block for showing errors.

## Files to change
- `app.py` — extend `register()` to handle `POST`; import `request`, `redirect`, `url_for`, `abort` as needed, plus the new db helpers.
- `database/db.py` — add `get_user_by_email()` and `create_user()`.
- `templates/register.html` — `url_for` action and value re-population.

## Files to create
- `tests/test_registration.py` — pytest tests for the registration flow (uses a temporary database, not the real `expense_tracker.db`).

## New dependencies
No new dependencies. (`pytest` and `pytest-flask` are already in `requirements.txt`.)

## Rules for implementation
- No SQLAlchemy or ORMs
- Parameterised queries only
- Passwords hashed with werkzeug (`generate_password_hash`); never store or log plaintext
- Use CSS variables — never hardcode hex values
- All templates extend `base.html`
- Never hardcode URLs in templates or redirects — use `url_for()`
- Route function stays thin: read form, call db helpers, render or redirect. No SQL in `app.py`
- Server-side validation (do not rely on the HTML `required` attribute):
  - `name`: required, trimmed, non-empty
  - `email`: required, trimmed, lower-cased, must contain `@` and a `.` after it
  - `password`: required, minimum 8 characters (matches the placeholder in the form)
- Duplicate email shows a form error ("An account with this email already exists") and returns the form with HTTP 200, not a 500
- Do not implement sessions or auto-login here — that belongs to Step 3. On success just `redirect(url_for("login"))`
- Do not touch the other stub routes (`/logout`, `/profile`, `/expenses/*`)
- The app stays on port 5001

## Definition of done
- [ ] `GET /register` still renders the form with no errors
- [ ] Submitting valid name, email and an 8+ character password creates a row in `users` and redirects to `/login`
- [ ] The stored `password_hash` is a werkzeug hash, not the plaintext password
- [ ] Submitting an email already in `users` (e.g. `demo@spendly.com`) re-renders the form with an error and creates no new row
- [ ] Email uniqueness is case-insensitive (`Demo@Spendly.com` is rejected)
- [ ] Empty name, invalid email, or a password shorter than 8 characters each re-render the form with a specific error and create no row
- [ ] On any error, the name and email fields keep their submitted values and the password field is empty
- [ ] No hardcoded URLs or hex colours were added; `register.html` uses `url_for('register')` for the form action
- [ ] `pytest tests/test_registration.py` passes
- [ ] The app starts on port 5001 without errors
