# Spec: Add Expense

## Overview
Steps 5 and 6 let a logged-in user read their expenses on `/profile`, but the only data in the app so far comes from `seed_db()`. This step lets a user record a new expense. `GET /expenses/add` shows a form with amount, category, date and description fields, and `POST /expenses/add` checks the input on the server, inserts the row for the session user and redirects to `/profile`, where the new expense appears in the totals, transaction history and category breakdown. It is the first write path for expenses and the base for edit (Step 8) and delete (Step 9). It replaces the Step 7 stub that currently returns a raw string.

## Depends on
- Step 1: Database setup (`expenses` table: `user_id`, `amount REAL`, `category TEXT`, `date TEXT` ISO `YYYY-MM-DD`, `description TEXT` nullable)
- Step 3: Login + Logout (`session["user_id"]`)
- Step 4: Profile page (`templates/profile.html`, `static/css/profile.css`)
- Step 5: Backend connection (profile reads real data through `get_user_expenses` and friends)
- Step 6: Date filter (the new expense must respect the profile date filter like any other row)

## Routes
- `GET /expenses/add`: renders the add-expense form. Logged-in only. Redirects to `/login` when logged out, and clears the session and redirects to `/login` if the session user no longer exists (same pattern as `/profile`).
- `POST /expenses/add`: validates the form, inserts the expense for `session["user_id"]` and redirects to `/profile`. Logged-in only, with the same redirects as the GET. If validation fails, it re-renders the form with an inline error and the submitted values kept, with HTTP 200 (the same pattern as `/register`).

The existing stub `@app.route("/expenses/add")` becomes `methods=["GET", "POST"]`, and the function keeps the name `add_expense` so `url_for('add_expense')` keeps working.

### Validation (server-side; never trust the browser)
| Field | Form name | Rule | Error message |
|---|---|---|---|
| Amount | `amount` | Required. Parses as a number, finite, greater than 0, at most `10,000,000`, with no more than 2 decimal places | "Please enter an amount greater than ₹0." |
| Category | `category` | Required. Must be one of the fixed `EXPENSE_CATEGORIES` list | "Please choose a category." |
| Date | `date` | Required. Valid `YYYY-MM-DD` (`datetime.strptime`) and not in the future | "Please enter a valid date (not in the future)." |
| Description | `description` | Optional. Stripped. Max 200 characters. Blank is stored as `NULL` | "Description must be 200 characters or fewer." |

- Check the fields in table order and show the first error only, matching the style of `register()`.
- `EXPENSE_CATEGORIES = ["Food", "Transport", "Bills", "Health", "Entertainment", "Shopping", "Other"]` (the categories the seed data already uses), defined once in `app.py` and passed to the template so the `<select>` and the validation stay in sync.
- The `user_id` always comes from the session and is never read from the form.

## Database changes
No database changes. The existing `expenses` table already has every column needed.

Add one new helper to `database/db.py`:

| Helper | Signature | Behaviour |
|---|---|---|
| `create_expense` | `create_expense(user_id, amount, category, date, description=None)` | Inserts one row with a parameterised `INSERT`, commits, closes the connection in `finally`, and returns `cursor.lastrowid` |

- With `PRAGMA foreign_keys = ON` (already set in `get_db()`), an unknown `user_id` raises `sqlite3.IntegrityError`. The helper does not swallow it.

## Templates
- **Create:** `templates/add_expense.html`
  - Extends `base.html`, links `static/css/add_expense.css` in the head block the same way `profile.html` links `profile.css`
  - Heading "Add an expense" and a `<form method="post" action="{{ url_for('add_expense') }}">` with:
    - Amount: `<input type="number" name="amount" step="0.01" min="0.01" required>` with a visible `₹` prefix
    - Category: `<select name="category" required>` built from `categories`, with a placeholder option "Choose a category"
    - Date: `<input type="date" name="date" max="{{ today }}" required>`, defaulting to today
    - Description: `<input type="text" name="description" maxlength="200">`, optional
    - Every field has a `<label for=…>`
    - A "Save expense" submit button and a "Cancel" link to `url_for('profile')`
  - When there is an error, show the message above the form (same look as the auth error banner) and re-fill every field with the submitted values, keeping the selected category
- **Modify:** `templates/profile.html`
  - Add an "Add expense" button/link to `url_for('add_expense')` near the transaction history heading
  - The Step 5/6 empty-state messages can invite the user to add their first expense with a link to `url_for('add_expense')`

## Files to change
- `app.py`
  - Import `create_expense`
  - Add `EXPENSE_CATEGORIES` and a small pure helper, e.g. `validate_expense_form(form, today)`, that returns `(values, error)`, where `values` is `{"amount": float, "category": str, "date": "YYYY-MM-DD", "description": str | None}`. The route stays thin.
  - Replace the `add_expense` stub with the GET/POST route described above
- `database/db.py`: add `create_expense()`
- `templates/profile.html`: "Add expense" entry point
- `static/css/profile.css`: style for the "Add expense" button, only if existing button classes don't already cover it
- `CLAUDE.md`: mark `GET /expenses/add` (and `POST`) as implemented (Step 7), and add `create_expense()` to the architecture comment and the "helpers that exist" list

## Files to create
- `templates/add_expense.html`: add-expense form page
- `static/css/add_expense.css`: page-specific styles for the form
- `tests/test_add_expense.py`: tests for the feature (see Definition of done)

## New dependencies
No new dependencies. Use only `datetime` and `math` from the standard library.

## Rules for implementation
- No SQLAlchemy or ORMs, only raw `sqlite3` via `get_db()`
- Parameterised queries only (`?` placeholders), never f-strings or `%` formatting in SQL
- Passwords hashed with werkzeug (no auth changes in this step)
- Use CSS variables and never hardcode hex values
- All templates extend `base.html`
- No DB logic in `app.py`; the insert lives in `create_expense()` in `database/db.py`
- `user_id` comes only from `session["user_id"]`, never from the form or query string
- Validate every field on the server. HTML attributes (`required`, `min`, `max`, `maxlength`) are a convenience, not a safeguard
- Store `amount` as a number and `date` as ISO `YYYY-MM-DD` text, so the Step 6 date filter and the sums keep working
- Reject `nan`, `inf`, negative, zero and over-limit amounts
- Redirect after a successful POST (Post/Redirect/Get), so refreshing `/profile` does not re-submit
- All amounts are INR and shown with `₹`, never `$`
- No inline `<style>` tags or inline styles; no JavaScript is required for the form to work
- Use `url_for()` for every internal link and the form `action`
- Do not implement the Step 8 (edit) or Step 9 (delete) stub routes

## Definition of done
- [ ] Visiting `/expenses/add` while logged out redirects to `/login`; a `POST` while logged out also redirects to `/login` and inserts nothing
- [ ] Logged in as `demo@spendly.com` / `demo123`, `/expenses/add` returns HTTP 200 and shows amount, category, date and description fields, a "Save expense" button and a "Cancel" link to `/profile`
- [ ] The category dropdown lists exactly Food, Transport, Bills, Health, Entertainment, Shopping, Other
- [ ] The date field defaults to today, and the amount field shows a `₹` prefix
- [ ] Submitting amount `499.99`, category `Food`, today's date and description "Lunch" redirects to `/profile`, and the new row appears at the top of the transaction history as `₹499.99`
- [ ] After that submission, the demo user's total rises from `₹6,800.50` to `₹7,300.49` and the transaction count from `8` to `9`
- [ ] The new expense is stored with the session user's `user_id`. A `user_id` field added to the POST body is ignored, and the other user's totals do not change
- [ ] Leaving the description blank stores `NULL` and the row still appears on `/profile`
- [ ] Each of these re-renders the form with HTTP 200, the matching error message, the submitted values kept, and no row inserted: a blank amount, `0`, `-5`, `abc`, `nan`, `inf`, `12.345`, `10000001`; a blank or unknown category (e.g. `Crypto`); a blank date, `2026-02-30`, `not-a-date` or a future date; and a description over 200 characters
- [ ] An expense added with a date in last month shows up under the "Last month" preset on `/profile` and not under "This month"
- [ ] `/profile` has an "Add expense" link that goes to `/expenses/add`
- [ ] If the session user has been deleted, `/expenses/add` clears the session and redirects to `/login`
- [ ] `add_expense.html`, `add_expense.css` and any `profile.css` changes contain no hardcoded hex colour values, and the templates contain no hardcoded internal URLs
- [ ] `/expenses/<id>/edit` and `/expenses/<id>/delete` are still the Step 8/9 stubs
- [ ] `pytest` passes, including the new `tests/test_add_expense.py` and all existing tests unchanged
