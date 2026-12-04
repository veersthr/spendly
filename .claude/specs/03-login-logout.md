# Spec: Login and Logout

## Overview
Make sign-in and sign-out work. Step 2 lets visitors create an account, but `/login` only renders a form whose `POST` returns 405, and `/logout` is a raw-string stub. This step checks submitted credentials against the stored werkzeug hash, starts a Flask session for the user, shows the logged-in state in the navbar, and clears the session on logout. It is the foundation for every logged-in feature that follows (profile in Step 4, expenses in Steps 7–9).

## Depends on
- Step 1 — Database setup (`users` table, `get_db()`).
- Step 2 — Registration (`get_user_by_email()`, `create_user()`, users with werkzeug password hashes).

## Routes
- `GET /login` — render the sign-in form (already implemented, keep); if already logged in, redirect to `/` — public
- `POST /login` — validate credentials, start the session, redirect to `/`; on failure re-render the form with an error — public
- `GET /logout` — replace the stub: clear the session and redirect to `/` — public (safe to hit when logged out)

Extend the existing `login()` with `methods=["GET", "POST"]`. Also: `GET /register` and `POST /register` redirect to `/` if the user is already logged in.

No other new routes. `/profile` and `/expenses/*` stay as stubs.

## Database changes
No database changes. The `users` table already stores `password_hash`, and `get_user_by_email()` (case-insensitive) already exists in `database/db.py`.

No new db helpers are needed: the route looks the user up with `get_user_by_email()` and verifies with `werkzeug.security.check_password_hash`.

## Templates
- **Create:** none
- **Modify:**
  - `templates/login.html`
    - Replace the hardcoded `action="/login"` with `action="{{ url_for('login') }}"`.
    - Re-populate `email` from the submitted value on error (never the password).
    - Keep the existing `{% if error %}` block.
  - `templates/base.html`
    - Navbar: when `session.user_id` is set, show the user's name and a "Sign out" link to `url_for('logout')` instead of "Sign in" / "Get started".
    - Footer: replace the hardcoded `/terms` and `/privacy` links with `url_for('terms')` and `url_for('privacy')` (existing CLAUDE.md violation, fixed while editing this file).

## Files to change
- `app.py`
  - Set `app.secret_key` from the `SPENDLY_SECRET_KEY` environment variable, with a clearly-labelled development fallback. Set `SESSION_COOKIE_SAMESITE="Lax"`.
  - Import `session` from flask and `check_password_hash` from `werkzeug.security`.
  - Extend `login()` to handle `POST`; replace the `logout()` stub; add the already-logged-in redirect to `login()` and `register()`.
- `templates/login.html` — as above.
- `templates/base.html` — as above.
- `CLAUDE.md` — update the routes table: `POST /login` and `GET /logout` implemented (Step 3).

## Files to create
- `tests/test_login_logout.py` — pytest tests for login and logout, using the existing `tests/conftest.py` temp-database fixture.

## New dependencies
No new dependencies. Sessions use Flask's built-in signed-cookie session; hashing uses werkzeug, both already in `requirements.txt`.

## Rules for implementation
- No SQLAlchemy or ORMs
- Parameterised queries only
- Passwords hashed with werkzeug — verify with `check_password_hash`; never compare or log plaintext
- Use CSS variables — never hardcode hex values
- All templates extend `base.html`
- Never hardcode URLs in templates or redirects — use `url_for()`
- No SQL in `app.py`; DB access only through helpers in `database/db.py`
- Route functions stay thin: read form, call helpers, set session, render or redirect
- Normalise the submitted email (trim + lower-case) before lookup, matching registration
- Use one generic error for both unknown email and wrong password: "Invalid email or password." Do not reveal which one failed
- Empty email or password re-renders the form with an error, HTTP 200 — no 500s, no `abort()` for user-input errors
- On successful login call `session.clear()` before setting `session["user_id"]` and `session["user_name"]` (prevents session fixation)
- Logout uses `session.clear()` and works even when nobody is logged in
- Do not hardcode the real secret key in the repo; read it from the environment, fallback only for local development
- Do not implement `/profile`, a `login_required` decorator, or any expense routes — those belong to later steps
- The app stays on port 5001

## Definition of done
- [ ] `GET /login` renders the sign-in form with no error
- [ ] Logging in as `demo@spendly.com` / `demo123` redirects to `/` and the navbar shows "Demo User" and "Sign out"
- [ ] Logging in with an upper-case email (`Demo@Spendly.com`) also works
- [ ] A wrong password re-renders the form with "Invalid email or password." and no session is set
- [ ] An unknown email shows the same "Invalid email or password." message
- [ ] Empty email or password re-renders the form with an error (HTTP 200)
- [ ] On error the email field keeps its value and the password field is empty
- [ ] A user registered through `/register` can then log in with their new password
- [ ] `GET /logout` clears the session, redirects to `/`, and the navbar shows "Sign in" / "Get started" again
- [ ] `GET /logout` while logged out redirects to `/` without error
- [ ] While logged in, visiting `/login` or `/register` redirects to `/`
- [ ] `login.html` form action and `base.html` footer links use `url_for()`; no hardcoded URLs or hex colours added
- [ ] `pytest` passes (registration tests and new login/logout tests)
- [ ] The app starts on port 5001 without errors
