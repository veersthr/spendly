# Spec: Edit Expense

## Overview
Step 7 let a logged-in user record new expenses, but a mistake (a wrong amount, category or date) can't be fixed yet. This step lets a user correct one of their own expenses. Each row of the transaction history on `/profile` gets an "Edit" link to `GET /expenses/<id>/edit`, which shows the add-expense form pre-filled with the stored values. `POST /expenses/<id>/edit` validates the input with the same rules as Step 7, updates the row and redirects to `/profile`, where the totals, transaction history and category breakdown show the new values. A user can only see and change their own expenses: an id that doesn't exist or belongs to someone else returns 404. This replaces the Step 8 stub that returns a raw string and prepares the per-row actions that delete (Step 9) will reuse.

## Depends on
- Step 1: Database setup (`expenses` table with `id`, `user_id`, `amount`, `category`, `date`, `description`)
- Step 3: Login + Logout (`session["user_id"]`)
- Step 4: Profile page (`templates/profile.html`, transaction history table)
- Step 5: Backend connection (`get_user_expenses()` already returns `id`)
- Step 6: Date filter (an edited date must move the row between date ranges)
- Step 7: Add expense (`EXPENSE_CATEGORIES`, `validate_expense_form()`, `add_expense.html`, `add_expense.css`)

## Routes
- `GET /expenses/<int:id>/edit`: renders the edit form pre-filled with the expense's stored values. Logged-in only.
- `POST /expenses/<int:id>/edit`: validates the form, updates the expense and redirects to `/profile`. Logged-in only. If validation fails, it re-renders the form with HTTP 200, an inline error and the submitted values kept (same as Step 7).

Both methods:
- Redirect to `/login` when logged out. Clear the session and redirect to `/login` if the session user no longer exists (same as `/expenses/add`).
- Call `abort(404)` when no expense with that `id` belongs to `session["user_id"]`. That covers both "doesn't exist" and "belongs to another user", so the response never shows whether another user's expense exists.

The existing stub becomes `@app.route("/expenses/<int:id>/edit", methods=["GET", "POST"])`. The function keeps the name `edit_expense`, so `url_for('edit_expense', id=…)` works.

### Validation
Reuse `validate_expense_form(request.form, today)` from Step 7 unchanged. The rules, order and error messages are identical: amount > 0, ≤ 10,000,000, at most 2 decimals; category in `EXPENSE_CATEGORIES`; valid ISO date, not in the future; description ≤ 200 chars, blank stored as `NULL`.

- On GET, the form values are the stored row: amount as a plain number string (e.g. `450.00` or `450`, never `₹` or thousands separators), category, ISO date, and description (`''` when `NULL`).
- Neither `user_id` nor the expense `id` is read from the form. The id comes from the URL and the owner from the session.

## Database changes
No database changes. The existing `expenses` table already has every column needed.

Add two helpers to `database/db.py`:

| Helper | Signature | Behaviour |
|---|---|---|
| `get_expense_by_id` | `get_expense_by_id(expense_id, user_id)` | Returns the row (`id, amount, category, date, description`) where `id = ? AND user_id = ?`, or `None` |
| `update_expense` | `update_expense(expense_id, user_id, amount, category, date, description=None)` | Parameterised `UPDATE expenses SET amount = ?, category = ?, date = ?, description = ? WHERE id = ? AND user_id = ?`, commits, closes in `finally`, and returns `cursor.rowcount` (1 if updated, 0 if not found or not owned) |

- Both helpers filter on `user_id`, so ownership is enforced in SQL and not only in the route.
- `created_at` and `user_id` are never changed by an edit.

## Templates
- **Create:** `templates/edit_expense.html`
  - Extends `base.html` and links the existing `static/css/add_expense.css` (same form layout, no new CSS file needed)
  - Heading "Edit expense" and `<form method="post" action="{{ url_for('edit_expense', id=expense_id) }}">` with the same four fields, labels, attributes and `₹` prefix as `add_expense.html`, pre-filled from `form`
  - Error banner above the form when `error` is set (same markup as `add_expense.html`)
  - A "Save changes" submit button and a "Cancel" link to `url_for('profile')`
- **Modify:** `templates/profile.html`
  - Add an actions column to the transaction history table (header with a visually hidden "Actions" label) holding an "Edit" link to `url_for('edit_expense', id=txn.id)` per row
  - Give the link an accessible name that identifies the row, e.g. `aria-label="Edit {{ txn.description or txn.category }} on {{ txn.date }}"`
  - Update the empty-state `colspan` from 4 to 5

## Files to change
- `app.py`
  - Import `get_expense_by_id` and `update_expense`, and `abort` from flask
  - `build_transactions()` also returns `"id": r["id"]` so the template can link each row
  - Replace the `edit_expense` stub with the GET/POST route above, reusing `validate_expense_form()` and `EXPENSE_CATEGORIES`
  - A small pure helper (e.g. `expense_to_form(row)`) turns a DB row into the form dict so the route stays thin
  - If `update_expense()` returns 0 (the row was deleted between the lookup and the update), `abort(404)`
- `database/db.py`: add `get_expense_by_id()` and `update_expense()`
- `templates/profile.html`: per-row "Edit" link and actions column
- `static/css/profile.css`: style for the actions column and edit link, using existing CSS variables
- `CLAUDE.md`: mark `GET`/`POST /expenses/<id>/edit` as implemented (Step 8) and add the two new helpers to the architecture comment and the "helpers that exist" list

## Files to create
- `templates/edit_expense.html`: the edit form page
- `tests/test_edit_expense.py`: tests for the feature (see Definition of done)

## New dependencies
No new dependencies.

## Rules for implementation
- No SQLAlchemy or ORMs, only raw `sqlite3` via `get_db()`
- Parameterised queries only (`?` placeholders), never f-strings or `%` formatting in SQL
- Passwords hashed with werkzeug (no auth changes in this step)
- Use CSS variables and never hardcode hex values
- All templates extend `base.html`
- No DB logic in `app.py`; reads and writes go through `get_expense_by_id()` / `update_expense()` in `database/db.py`
- Every query filters on both `id` and `user_id`, and `user_id` comes only from `session["user_id"]`
- Use `abort(404)` for missing or foreign expenses, never a raw string return
- Reuse `validate_expense_form()` and `EXPENSE_CATEGORIES`; do not duplicate validation rules
- Redirect after a successful POST (Post/Redirect/Get)
- All amounts are INR and shown with `₹`, never `$`
- No inline `<style>` tags or inline styles; no JavaScript is required for the form to work
- Use `url_for()` for every internal link and the form `action`
- Do not implement the Step 9 (delete) stub route

## Definition of done
- [ ] `GET` and `POST /expenses/<id>/edit` while logged out redirect to `/login`, and the POST changes nothing
- [ ] Logged in as `demo@spendly.com` / `demo123`, every row of the transaction history on `/profile` has an "Edit" link to `/expenses/<that row's id>/edit`
- [ ] Opening the edit page for the "Weekly groceries" expense returns HTTP 200 with amount `450`, category `Food`, the stored date and description "Weekly groceries" pre-filled, plus a "Save changes" button and a "Cancel" link to `/profile`
- [ ] Changing that expense's amount to `500` and submitting redirects to `/profile`. The row shows `₹500.00`, the total rises from `₹6,800.50` to `₹6,850.50`, and the transaction count stays at `8`
- [ ] Changing the category from `Food` to `Transport` moves its total in the category breakdown accordingly
- [ ] Changing the date to a day in last month moves the row from the "This month" preset to the "Last month" preset on `/profile`
- [ ] Clearing the description stores `NULL` and the row still appears on `/profile`
- [ ] Every invalid input from Step 7 (blank / `0` / `-5` / `abc` / `nan` / `inf` / `12.345` / `10000001` amount; blank or unknown category; blank / `2026-02-30` / `not-a-date` / future date; description over 200 chars) re-renders the edit form with HTTP 200, the matching error, the submitted values kept, and the stored row unchanged
- [ ] `GET` and `POST /expenses/<id>/edit` for an id that doesn't exist return 404
- [ ] Logged in as a second user, `GET` and `POST` on one of the demo user's expense ids return 404, and the demo user's expense is unchanged
- [ ] A `user_id` field added to the POST body is ignored: the expense stays with its owner
- [ ] Editing an expense doesn't change its `created_at` or add a new row
- [ ] If the session user has been deleted, the edit page clears the session and redirects to `/login`
- [ ] `edit_expense.html` and any `profile.css` changes contain no hardcoded hex colour values, and the templates contain no hardcoded internal URLs
- [ ] `/expenses/<id>/delete` is still the Step 9 stub
- [ ] `pytest` passes, including the new `tests/test_edit_expense.py` and all existing tests unchanged
