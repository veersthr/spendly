# Spec: Date Filter for Profile Page

## Overview
Step 5 connected `/profile` to the database, but it always shows the user's entire history. This step adds a date-range filter so a user can narrow the summary stats, transaction history and category breakdown to a period, for example "this month" or 1–15 Nov. The filter is a plain GET form with a start date and an end date, plus a few preset links. The range travels in the query string (`/profile?start=YYYY-MM-DD&end=YYYY-MM-DD`), so a filtered view can be bookmarked and refreshed. With no filter applied the page behaves exactly as it does after Step 5. This step comes before the add, edit and delete expense steps (7–9) because it only reads data and reuses the query helpers from Step 5.

## Depends on
- Step 1: Database setup (`expenses.date` stored as ISO `YYYY-MM-DD` text)
- Step 3: Login + Logout (`session["user_id"]`)
- Step 4: Profile page (`templates/profile.html`, `static/css/profile.css`)
- Step 5: Backend connection (`get_user_expenses`, `get_expense_summary`, `get_category_totals`, and the `build_*` shaping helpers in `app.py`)

## Routes
No new routes.

- `GET /profile` (existing), logged-in only. It now accepts two optional query parameters:
  - `start`: inclusive lower bound, `YYYY-MM-DD`
  - `end`: inclusive upper bound, `YYYY-MM-DD`
  - Either one can be given alone (open-ended range). With neither, the page shows all time, as today.
  - A value that is not a valid `YYYY-MM-DD` date, or a `start` later than `end`, makes the page show an inline error message ("Please enter a valid date range.") and fall back to the unfiltered all-time view. It never returns a 400 or 500.
  - An empty string (e.g. `?start=&end=` from submitting a blank form) counts as "not given", not as invalid.

## Database changes
No database changes. `expenses.date` is already ISO `YYYY-MM-DD` text, so string comparison (`date >= ?`, `date <= ?`) sorts correctly.

Extend the three existing **query helpers** in `database/db.py` with optional keyword arguments. Do not add new helpers:

| Helper | New signature |
|---|---|
| `get_user_expenses` | `get_user_expenses(user_id, start_date=None, end_date=None)` |
| `get_expense_summary` | `get_expense_summary(user_id, start_date=None, end_date=None)` |
| `get_category_totals` | `get_category_totals(user_id, start_date=None, end_date=None)` |

- `None` means "no bound on that side". Existing callers that pass only `user_id` keep working unchanged.
- Apply the bounds with parameterised SQL only, e.g. `AND (? IS NULL OR date >= ?)` / `AND (? IS NULL OR date <= ?)`, or by appending fixed SQL fragments with `?` placeholders. Never interpolate the date values into the SQL string.
- In `get_category_totals`, the `grand_total` subquery must apply the same `user_id` and date bounds as the outer query, so the percentages add up to roughly 100 within the filtered range.
- `get_expense_summary`'s `top_category` must also respect the range.

## Templates
- **Create:** none
- **Modify:** `templates/profile.html`
  - Add a filter bar between the profile card and the stat tiles:
    - A `<form method="get" action="{{ url_for('profile') }}">` with two `<input type="date">` fields named `start` and `end`, each with a `<label>`, and an "Apply" submit button
    - Inputs are pre-filled with the active range (the values the server accepted), so the form reflects what is shown
    - A "Clear" link to `url_for('profile')` when a filter is active
    - Preset links built with `url_for('profile', start=..., end=...)`: **This month**, **Last month**, **Last 3 months**, **All time**. The preset that matches the active range is marked active (e.g. a modifier class and `aria-current="true"`)
  - When a valid range is active, show a short caption above the stats, e.g. "Showing 01 Nov 2026 – 30 Nov 2026" (same `DD Mon YYYY` format as the transaction dates). An open-ended range reads "From 01 Nov 2026" or "Up to 30 Nov 2026".
  - Show the inline error message (from the Routes section) when the query params were invalid
  - Empty states: when a filter is active and nothing matches, the transaction table reads "No expenses in this date range." and the category list reads "No spending in this date range." The unfiltered empty states from Step 5 stay as they are.
  - The profile card (name, email, initials, member since) is **not** affected by the filter

## Files to change
- `database/db.py`: add `start_date` / `end_date` keyword arguments to `get_user_expenses`, `get_expense_summary`, `get_category_totals`
- `app.py`
  - Add a small pure helper, e.g. `parse_date_range(args)`, that reads `start` / `end` from `request.args` and returns the validated `(start_date, end_date, error)`. Validate with `datetime.strptime(value, "%Y-%m-%d")`. The route itself stays thin.
  - Add a small pure helper, e.g. `build_presets(today)`, that returns the preset list `[{"label", "start", "end"}]` computed from `date.today()` ("Last 3 months" = the first day of the month two months before the current one up to today; "Last month" = the full previous calendar month, correct across the January → December year boundary)
  - `build_transactions`, `build_summary`, `build_categories` accept and pass through `start_date` / `end_date`
  - `profile()` passes the active range, presets and error to the template, in addition to the existing context
- `templates/profile.html`: filter bar, range caption, error message, filtered empty states
- `static/css/profile.css`: styles for the filter bar, preset links (including the active state), range caption and error message
- `CLAUDE.md`: update the `GET /profile` row to mention the date filter (Step 6) and note the new optional arguments on the three helpers

## Files to create
- `tests/test_profile_date_filter.py`: tests for the date filter (see Definition of done)

## New dependencies
No new dependencies. Use only `datetime` from the standard library.

## Rules for implementation
- No SQLAlchemy or ORMs, only raw `sqlite3` via `get_db()`
- Parameterised queries only (`?` placeholders), never f-strings or `%` formatting with user input in SQL
- Passwords hashed with werkzeug (no auth changes in this step)
- Use CSS variables and never hardcode hex values
- All templates extend `base.html`
- No DB logic in `app.py`; every query lives in `database/db.py`
- Every expense query must still filter on `user_id = ?`. The date filter narrows the user's data and must never widen it.
- Validate dates on the server. Do not trust the browser's `<input type="date">` validation.
- The filter is GET-only, with no session storage and no JavaScript required for it to work
- All amounts are INR and shown with `₹`, never `$`
- No inline `<style>` tags or inline styles
- Use `url_for()` for every internal link, including the preset links and the Clear link
- Do not implement the Step 7–9 expense stub routes

## Definition of done
- [ ] Visiting `/profile` without being logged in still redirects to `/login`, with or without query params
- [ ] Logged in as `demo@spendly.com` / `demo123`, `/profile` with no params shows the same figures as before this step (total `₹6,800.50`, `8` transactions, top category `Shopping`)
- [ ] The filter bar shows start and end date inputs, an Apply button and the four preset links
- [ ] With a user who has expenses dated `2026-10-15`, `2026-11-05` and `2026-11-20`, `/profile?start=2026-11-01&end=2026-11-30` shows only the two November expenses, and the total, count, top category and category breakdown reflect only those two
- [ ] Both bounds are inclusive: an expense dated exactly on `start` or `end` is included
- [ ] `?start=2026-11-01` alone shows everything from 1 Nov onward; `?end=2026-10-31` alone shows everything up to 31 Oct
- [ ] Category percentages are computed against the filtered total, not the all-time total
- [ ] A range with no matching expenses shows `₹0.00`, `0` transactions, `—`, and the "in this date range" empty-state messages, with HTTP 200
- [ ] `?start=not-a-date`, `?start=2026-02-30`, and `?start=2026-12-01&end=2026-11-01` each return HTTP 200, show "Please enter a valid date range." and fall back to the all-time figures
- [ ] `?start=&end=` behaves exactly like no filter, with no error message
- [ ] After applying a filter, the date inputs are pre-filled with the active range and a "Showing …" caption appears
- [ ] The "This month" preset link points to the 1st of the current month through today, and is marked active when that range is applied
- [ ] The "Last month" preset covers the full previous calendar month, including across a year boundary (tested via the pure helper with a January date)
- [ ] "Clear" returns to `/profile` with no query params
- [ ] Another user's expenses inside the same date range never appear in the demo user's filtered view
- [ ] The profile card (name, email, initials, member since) is the same filtered or unfiltered
- [ ] `profile.html` and `profile.css` contain no hardcoded hex colour values, and `profile.html` contains no hardcoded internal URLs
- [ ] `pytest` passes, including the new `tests/test_profile_date_filter.py` and the existing profile tests unchanged
