# Spec: Delete Expense

## Overview
Steps 7 and 8 let a logged-in user add and correct expenses, but an expense recorded by mistake (a duplicate, or one that never happened) can't be removed yet. This step lets a user delete one of their own expenses. Each row of the transaction history on `/profile` gets a "Delete" link next to "Edit". The link goes to `GET /expenses/<id>/delete`, a confirmation page that shows the expense's amount, category, date and description. Submitting that page sends `POST /expenses/<id>/delete`, which deletes the row and redirects to `/profile`. The totals, transaction count, transaction history and category breakdown then no longer include it. The delete only runs on POST, because a GET that changes data can be triggered by link prefetching, crawlers or an `<img>` tag on another site. A user can only see and delete their own expenses: an id that doesn't exist or belongs to someone else returns 404. This replaces the Step 9 stub that returns a raw string and completes create/read/update/delete for expenses.

## Depends on
- Step 1: Database setup (`expenses` table)
- Step 3: Login + Logout (`session["user_id"]`)
- Step 4: Profile page (`templates/profile.html`, transaction history table)
- Step 5: Backend connection (`build_transactions()` returns `id`; summary and category helpers)
- Step 6: Date filter (a deleted row must disappear from every preset range)
- Step 7: Add expense (`add_expense.css` form/card layout)
- Step 8: Edit expense (`get_expense_by_id()`, the per-row actions column, the 404 ownership pattern)

## Routes
- `GET /expenses/<int:id>/delete`: renders a confirmation page for the expense. Logged-in only.
- `POST /expenses/<int:id>/delete`: deletes the expense and redirects to `/profile`. Logged-in only.

Both methods:
- Redirect to `/login` when logged out. Clear the session and redirect to `/login` if the session user no longer exists (use `current_user()`, same as `/expenses/add` and `/expenses/<id>/edit`).
- Call `abort(404)` when no expense with that `id` belongs to `session["user_id"]` (looked up with `get_expense_by_id(id, user_id)`). That covers both "doesn't exist" and "belongs to another user", so the response never shows whether another user's expense exists.

On POST:
- Call `delete_expense(id, user_id)`. If it returns 0 (the row was deleted between the lookup and the delete, e.g. in two tabs), `abort(404)`.
- On success, redirect to `url_for('profile')` (Post/Redirect/Get).
- The request body is ignored. The expense id comes only from the URL and the owner only from the session.

The existing stub becomes `@app.route("/expenses/<int:id>/delete", methods=["GET", "POST"])`. The route function keeps the name `delete_expense` so `url_for('delete_expense', id=…)` works. The DB helper is also called `delete_expense`, so import it under an alias, for example `from database.db import delete_expense as db_delete_expense`, so the route doesn't shadow it.

## Database changes
No database changes. Deleting a row needs no schema change, and no other table references `expenses`.

Add one helper to `database/db.py`:

| Helper | Signature | Behaviour |
|---|---|---|
| `delete_expense` | `delete_expense(expense_id, user_id)` | Parameterised `DELETE FROM expenses WHERE id = ? AND user_id = ?`. It commits, closes the connection in `finally`, and returns `cursor.rowcount` (1 if deleted, 0 if not found or not owned). |

- The `user_id` filter is in the SQL, so ownership is enforced in the database layer, not only in the route.
- This is a hard delete. There is no soft-delete column and no undo.

## Templates
- **Create:** `templates/delete_expense.html`
  - Extends `base.html` and links the existing `static/css/add_expense.css` for the card layout. Any extra styling goes in that file or `profile.css`; no new CSS file unless needed.
  - Heading "Delete expense" and a short warning such as "This can't be undone."
  - A summary of the expense: amount as `₹{{ "{:,.2f}".format(amount) }}`, category, date as `DD Mon YYYY`, and the description (or "No description" when `NULL`)
  - `<form method="post" action="{{ url_for('delete_expense', id=expense.id) }}">` with a "Delete expense" submit button styled as a destructive action (using `--danger` / `--danger-light`), and a "Cancel" link to `url_for('profile')`
  - No form fields other than the submit button. No JavaScript is needed.
- **Modify:** `templates/profile.html`
  - In the existing `txn-actions` cell, add a "Delete" link to `url_for('delete_expense', id=txn.id)` after the "Edit" link
  - Give it an accessible name that identifies the row, e.g. `aria-label="Delete {{ txn.description or txn.category }} on {{ txn.date }}"`
  - The column count stays at 5 (the empty-state `colspan` doesn't change)

## Files to change
- `app.py`
  - Import the `delete_expense` DB helper under an alias (see Routes)
  - Replace the `delete_expense` stub with the GET/POST route above, reusing `current_user()` and `get_expense_by_id()`
  - Shape the row for display with a small pure helper (or the existing `_display_date()`), so the route stays thin
  - Move the route out of the "Placeholder routes" section next to the edit route
- `database/db.py`: add `delete_expense()`
- `templates/profile.html`: per-row "Delete" link
- `static/css/profile.css`: style for the delete link (e.g. `.txn-delete`, using `--danger`), plus spacing between the Edit and Delete links
- `static/css/add_expense.css`: destructive button and expense-summary styles for the confirmation page, using existing CSS variables
- `CLAUDE.md`: mark `GET`/`POST /expenses/<id>/delete` as implemented (Step 9), and add `delete_expense()` to the architecture comment and the "helpers that exist" list

## Files to create
- `templates/delete_expense.html`: the confirmation page
- `tests/test_delete_expense.py`: tests for the feature (see Definition of done)

## New dependencies
No new dependencies.

## Rules for implementation
- No SQLAlchemy or ORMs, only raw `sqlite3` via `get_db()`
- Parameterised queries only (`?` placeholders), never f-strings or `%` formatting in SQL
- Passwords hashed with werkzeug (no auth changes in this step)
- Use CSS variables and never hardcode hex values (`--danger`, `--danger-light`, `--border` etc. already exist in `style.css`)
- All templates extend `base.html`
- No DB logic in `app.py`; reads and deletes go through `get_expense_by_id()` / `delete_expense()` in `database/db.py`
- Every query filters on both `id` and `user_id`, and `user_id` comes only from `session["user_id"]`
- A GET request must never delete anything; only POST deletes
- Use `abort(404)` for missing or foreign expenses, never a raw string return
- Redirect after a successful POST (Post/Redirect/Get)
- All amounts are INR and shown with `₹`, never `$`
- No inline `<style>` tags or inline styles; no JavaScript (no `confirm()` dialogs). The confirmation page is the confirmation.
- Use `url_for()` for every internal link and the form `action`
- Don't change the add or edit routes beyond what is listed here

## Definition of done
- [ ] `GET` and `POST /expenses/<id>/delete` while logged out redirect to `/login`, and the POST deletes nothing
- [ ] Logged in as `demo@spendly.com` / `demo123`, every row of the transaction history on `/profile` has a "Delete" link to `/expenses/<that row's id>/delete` next to its "Edit" link
- [ ] Opening the delete page for the "Weekly groceries" expense returns HTTP 200 and shows `₹450.00`, `Food`, the date and "Weekly groceries", plus a "Delete expense" button posting to the same URL and a "Cancel" link to `/profile`
- [ ] Opening the delete page (GET) does not delete the expense: it is still listed on `/profile`
- [ ] Submitting the form redirects to `/profile`. The "Weekly groceries" row is gone, the total drops from `₹6,800.50` to `₹6,350.50`, the transaction count goes from `8` to `7`, and the Food total in the category breakdown drops by `₹450.00`
- [ ] Deleting the only expense in a category removes that category from the breakdown
- [ ] Deleting every expense leaves `/profile` with `₹0.00`, a count of `0`, "—" as the top category and the "No expenses yet." empty state
- [ ] `GET /expenses/<id>/delete` for an expense that has just been deleted, and `POST` to it a second time, both return 404
- [ ] `GET` and `POST /expenses/<id>/delete` for an id that never existed return 404
- [ ] Logged in as a second user, `GET` and `POST` on one of the demo user's expense ids return 404, and the demo user's expense still exists
- [ ] A `user_id` or `id` field added to the POST body is ignored: only the expense in the URL, owned by the session user, is deleted
- [ ] Deleting one expense leaves every other expense (the user's own and other users') unchanged
- [ ] If the session user has been deleted, the delete page clears the session and redirects to `/login`
- [ ] `delete_expense.html` and any CSS changes contain no hardcoded hex colour values, and the templates contain no hardcoded internal URLs
- [ ] `pytest` passes, including the new `tests/test_delete_expense.py` and all existing tests unchanged
