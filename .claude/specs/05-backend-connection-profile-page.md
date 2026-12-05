# Spec: Backend Connection with Profile Page

## Overview
Step 4 built the `/profile` page against hardcoded Python dicts in `app.py` (`PROFILE_USER`, `PROFILE_TRANSACTIONS`, `PROFILE_CATEGORIES`, `PROFILE_SUMMARY`). This step replaces that static data with real queries against the `users` and `expenses` tables, scoped to the logged-in user (`session["user_id"]`). After this step every user sees their own name, email, join date, summary stats, transaction history and category breakdown, and a brand-new user with no expenses sees a sensible empty state instead of the demo figures. The template layout from Step 4 stays as it is; only the data source changes.

## Depends on
- Step 1: Database setup (`users` and `expenses` tables, `get_db()`, `seed_db()`)
- Step 2: Registration (users can be created)
- Step 3: Login + Logout (`session["user_id"]` is set on login)
- Step 4: Profile page (`templates/profile.html`, `static/css/profile.css`, guarded `/profile` route)

## Routes
No new routes.

- `GET /profile` (existing) — now renders data from the DB for `session["user_id"]` — logged-in only
  - If the session's `user_id` no longer matches a row in `users`, clear the session and redirect to `/login`

## Database changes
No database changes. The existing schema (verified in `database/db.py`) already holds everything needed:
- `users`: `id`, `name`, `email`, `created_at`
- `expenses`: `id`, `user_id`, `amount`, `category`, `date` (ISO `YYYY-MM-DD`), `description`

New **query helpers** go in `database/db.py` (no schema change):

| Helper | Returns |
|---|---|
| `get_user_by_id(user_id)` | user row, or `None` |
| `get_user_expenses(user_id)` | list of the user's expenses, newest first (`ORDER BY date DESC, id DESC`) |
| `get_category_totals(user_id)` | list of `(category, total)` for the user, largest total first (`GROUP BY category ORDER BY total DESC`) |
| `get_expense_summary(user_id)` | total spent (`COALESCE(SUM(amount), 0)`) and transaction count (`COUNT(*)`) |

Each helper opens its own connection with `get_db()` and closes it in `finally`, the same pattern as `get_user_by_email()`. Totals and counts are computed in SQL, not by summing in Python.

## Templates
- **Create:** none
- **Modify:** `templates/profile.html`
  - Add an empty state to the transaction table when `transactions` is empty (e.g. "No expenses yet")
  - Add an empty state to the category list when `categories` is empty
  - Keep the existing structure, class names and `₹` formatting; the context variable names (`user`, `summary`, `transactions`, `categories`) and their keys stay the same

## Files to change
- `database/db.py` — add `get_user_by_id`, `get_user_expenses`, `get_category_totals`, `get_expense_summary`
- `app.py`
  - Delete `PROFILE_USER`, `PROFILE_TRANSACTIONS`, `PROFILE_CATEGORIES`, `PROFILE_SUMMARY`
  - `profile()` calls the new helpers and passes the results to `profile.html`
  - Shape the data for display, through small pure helper functions next to the route rather than inside it:
    - `user.initials` — first letter of the first and last word of the name, uppercased (one letter for single-word names)
    - `user.member_since` — `users.created_at` formatted as `Mon YYYY` (e.g. `Dec 2026`)
    - `txn.date` — ISO date formatted as `DD Mon YYYY` (e.g. `05 Dec 2026`)
    - `category.percent` — whole-number share of total spent; `0` when the total is `0` (no division by zero)
    - `summary.top_category` — the category with the largest total, or `—` when the user has no expenses
- `templates/profile.html` — empty states (see above)
- `tests/test_profile.py` — update for real data (see Definition of done)
- `CLAUDE.md` — mark `GET /profile` as using real data (Step 5) and add the new helpers to the list of `database/db.py` helpers that exist

## Files to create
None.

## New dependencies
No new dependencies.

## Rules for implementation
- No SQLAlchemy or ORMs — raw `sqlite3` via `get_db()` only
- Parameterised queries only (`?` placeholders) — never f-strings or `%` formatting in SQL
- Passwords hashed with werkzeug (no auth changes in this step)
- Use CSS variables — never hardcode hex values
- All templates extend `base.html`
- No DB logic in `app.py` — every query lives in `database/db.py`
- Every query that reads expenses must filter on `user_id = ?` — one user must never see another user's data
- All amounts are INR and shown with `₹`, never `$`
- No inline `<style>` tags or inline styles; any new styles for the empty states go in `static/css/profile.css`
- Use `url_for()` for every internal link
- Do not implement the Step 7–9 expense stub routes

## Definition of done
- [ ] Visiting `/profile` without being logged in redirects to `/login`
- [ ] Logged in as `demo@spendly.com` / `demo123`, `/profile` returns HTTP 200 and shows "Demo User" and `demo@spendly.com`
- [ ] The demo user's total spent is `₹6,800.50`, the transaction count is `8` and the top category is `Shopping`, all read from the DB
- [ ] The transaction table lists the demo user's 8 seeded expenses, newest first, with dates in `DD Mon YYYY` format
- [ ] The category breakdown lists one row per category, largest total first, and the percentages are whole numbers
- [ ] "Member since" shows the month and year from the user's `created_at`
- [ ] A newly registered user who logs in sees their own name, email and initials, `₹0.00` total, `0` transactions, `—` as top category, and the empty-state messages, with no error
- [ ] Inserting an expense for another user does not change the demo user's profile figures
- [ ] If `session["user_id"]` points to a user that doesn't exist, `/profile` clears the session and redirects to `/login`
- [ ] The `PROFILE_*` hardcoded constants are gone from `app.py`
- [ ] `profile.html` contains no hex colour values
- [ ] `pytest` passes, including updated tests in `tests/test_profile.py` that cover the demo user's figures, the empty state and the data isolation between users
