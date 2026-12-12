# Spendly project diagram

Spendly is a website where you save and track your daily expenses. This file shows how it works.
When you change the project, update the matching diagram too.

## 1. Features

Some pages are open to everyone; others need login.

```mermaid
flowchart LR
    app["Spendly"]
    app --> open["Open to everyone"]
    app --> private["Login needed"]
    open --> home["Home, Terms, Privacy"]
    open --> account["Register, Login, Logout"]
    private --> profile["Profile: totals, list, categories, date filter"]
    private --> manage["Add, edit, delete expense"]
    private --> analytics["Analytics (coming soon)"]
```

## 2. How the parts connect

The browser talks to `app.py`, `app.py` asks `db.py` for data, and then a template makes the page.

```mermaid
flowchart LR
    browser["Browser"] -->|"1. request"| app["app.py: routes and checks"]
    app -->|"2. ask for data"| db["database/db.py: all SQL"]
    db <-->|"3. read or save"| file[("SQLite file")]
    app -->|"4. send data"| pages["templates/: HTML pages"]
    pages -->|"5. finished page"| browser
    static["static/: CSS, JS, images"] --> browser
```

- **On start:** `init_db()` creates the tables. `seed_db()` adds a demo user and 8 expenses, but only if there are no users.
- **Online:** Render runs the code from the `main` branch using `render.yaml`. On the free plan, the data resets.

## 3. User flow

A new user registers, logs in, and then does everything from the Profile page.

```mermaid
flowchart TD
    home["Home page /"] --> register["/register"]
    home --> login["/login"]
    register -->|"account created"| login
    login -->|"correct password"| profile["/profile"]
    login -->|"wrong details"| login
    profile --> manage["Add, edit or delete expense"]
    manage -->|"saved or deleted"| profile
    profile --> analytics["/analytics"]
    profile --> logout["/logout"]
    logout --> home
```

- **Not logged in?** Private pages send you to `/login`.
- **Already logged in?** `/register` and `/login` send you to `/profile`.

## 4. Expense flow

Every change is checked first, and then you go back to the Profile page.

```mermaid
flowchart TD
    start["Open add, edit or delete"] --> auth{"Logged in?"}
    auth -->|"No"| login["Go to /login"]
    auth -->|"Yes, add"| form["Show form"]
    auth -->|"Yes, edit or delete"| own{"Is it your expense?"}
    own -->|"No"| missing["404 page"]
    own -->|"Edit"| form
    own -->|"Delete"| confirm["Ask: are you sure?"]
    form -->|"Submit"| valid{"Details correct?"}
    valid -->|"No, show error"| form
    valid -->|"Yes"| save["Save, then go to /profile"]
    confirm -->|"Yes"| remove["Delete, then go to /profile"]
```

The Profile page passes the same user and dates to `build_summary`, `build_transactions` and `build_categories`, so its numbers always match.

## 5. Database

One user can have many expenses, and each expense belongs to one user.

```mermaid
erDiagram
    users ||--o{ expenses : "has"
    users {
        INTEGER id PK
        TEXT name
        TEXT email UK
        TEXT password_hash
        TEXT created_at
    }
    expenses {
        INTEGER id PK
        INTEGER user_id FK
        REAL amount
        TEXT category
        TEXT date
        TEXT description "optional"
        TEXT created_at
    }
```

Categories are not a table. They are the `EXPENSE_CATEGORIES` list in `app.py`.

## 6. Where to make changes

| I want to change... | Edit this |
|---|---|
| Words or layout on a page | That page's file in `templates/` |
| Navbar or footer | `templates/base.html` |
| Colours and style | `static/css/style.css`, or the page's own CSS file |
| Style of the add, edit and delete pages | `static/css/add_expense.css` (shared by all three) |
| Expense categories | `EXPENSE_CATEGORIES` in `app.py`, and the `.badge-...` colours in `static/css/profile.css` |
| Form rules and error messages | `validate_expense_form` and the constants above it in `app.py` |
| Date filter | `parse_date_range` and `build_presets` in `app.py` |
| A new page | A route in `app.py` and a new file in `templates/` |
| How data is read or saved | `database/db.py` |
| A new expense field | `database/db.py`, `app.py`, and the add, edit, delete and profile templates |
| Analytics page | `analytics()` in `app.py` and `templates/analytics.html` |
| Online settings | `render.yaml` |

After any change, run `pytest` to check that nothing broke.

**Adding a database column?** `init_db()` doesn't change a table that already exists. You also need an `ALTER TABLE`, or you can delete your local `expense_tracker.db` and restart the app. Deleting it erases your local data.

## 7. How to edit this file

- The diagrams are plain text (Mermaid). GitHub shows them as pictures.
- Keep text inside quotes, like `["/login"]`.
- Don't use `end` as a box name.
- Paste a diagram into https://mermaid.live to check your change.
