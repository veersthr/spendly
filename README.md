# Spendly

A lightweight personal expense tracker built with Flask and SQLite. Record what you spend, see where it goes, and filter by date. All amounts are in Indian Rupees (₹).

**Live demo:** https://spendly-lj23.onrender.com

Log in with `demo@spendly.com` / `demo123`, or register your own account.

> The demo runs on a free server. The first visit can take about a minute to load, and all data, including new accounts, is erased whenever the server restarts or sits idle. Please don't store real expenses there.

## Features

- **Accounts:** register, log in and log out. Passwords are stored hashed.
- **Expenses:** add, edit and delete expenses with an amount, category, date and optional description. Deleting asks for confirmation first.
- **Spending summary:** total spent, number of transactions, top category and a breakdown by category.
- **Date filter:** choose a custom range, or use This month, Last month, Last 3 months or All time.
- **Private data:** each user can see and change only their own expenses.

The Analytics page is a "coming soon" placeholder for now.

## Tech stack

| Part | Built with |
|---|---|
| Backend | Python, Flask 3.1 |
| Database | SQLite, using Python's built-in `sqlite3` (no ORM) |
| Frontend | Jinja2 templates, plain CSS and vanilla JavaScript |
| Tests | pytest, pytest-flask |
| Production server | gunicorn |

## Getting started

You need Python 3.10 or newer.

```bash
git clone https://github.com/veersthr/spendly.git
cd spendly

python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt

python app.py
```

Open http://127.0.0.1:5001 and log in with `demo@spendly.com` / `demo123`.

The first run creates `expense_tracker.db` in the project folder and fills it with a demo user and eight sample expenses. To start over, stop the app, delete that file and run the app again.

## Configuration

These environment variables are optional for local development.

| Variable | Purpose | Default |
|---|---|---|
| `SPENDLY_SECRET_KEY` | Signs login sessions. **Always set this in production** to a long random value. | An insecure development key |
| `SPENDLY_DB_PATH` | Path to the SQLite database file | `expense_tracker.db` in the project folder |
| `SPENDLY_ENV` | Set to `production` to make the app refuse to start without `SPENDLY_SECRET_KEY` | `development` |
| `FLASK_DEBUG` | `1` turns on debug mode (auto-reload, debugger) for `python app.py`. Never in production | Off |

You can generate a secret key with:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

## Running the tests

```bash
pytest                                 # everything
pytest tests/test_delete_expense.py    # one file
pytest -k "date_filter"                # tests matching a name
```

Tests use a temporary database, so they never touch your own data.

## Project structure

```
spendly/
├── app.py              # All routes and form validation
├── database/
│   └── db.py           # Schema, sample data and all SQL queries
├── templates/          # Jinja2 pages, all extending base.html
├── static/
│   ├── css/            # Global and page-specific styles
│   ├── images/         # Icons
│   └── js/main.js      # Navbar menu behaviour
├── tests/              # pytest suite
├── render.yaml         # Render deployment
├── railway.json        # Railway deployment
└── requirements.txt
```

## Routes

| Route | Methods | Description | Login required |
|---|---|---|---|
| `/` | GET | Landing page | No |
| `/register` | GET, POST | Create an account | No |
| `/login` | GET, POST | Log in | No |
| `/logout` | GET | Log out | No |
| `/terms`, `/privacy` | GET | Legal pages | No |
| `/profile` | GET | Summary, expenses and date filter (`?start=` and `?end=` as `YYYY-MM-DD`) | Yes |
| `/expenses/add` | GET, POST | Add an expense | Yes |
| `/expenses/<id>/edit` | GET, POST | Edit an expense | Yes |
| `/expenses/<id>/delete` | GET, POST | Confirm, then delete an expense | Yes |
| `/analytics` | GET | Placeholder page | Yes |

Opening an expense that doesn't exist, or that belongs to someone else, returns a 404.

## Deployment

`render.yaml` is a [Render Blueprint](https://render.com/docs/infrastructure-as-code) that creates one free web service and generates the secret key for you:

1. Fork this repository.
2. In the [Render Dashboard](https://dashboard.render.com), choose **New > Blueprint** and connect your fork.
3. Review the plan and apply it.

After that, a push to `main` should redeploy the app; if it doesn't, start a manual deploy.

**Keeping data:** the Blueprint uses Render's **free** plan, which has no persistent disk. The database lives at `data/spendly.db` inside the app (`SPENDLY_DB_PATH`, set by the Blueprint; the folder is created on start). That file is **erased on every restart, redeploy or spin-down**. The service spins down after about 15 minutes without traffic, so data can disappear after a quiet spell too. The free plan has no snapshots or backups, so keep your own copy of anything important. The first visit after a spin-down can take about a minute.

To check a deploy:

1. Deploy by hand from the Render Dashboard (**Manual Deploy**); a push to `main` may not trigger one.
2. Register a test user, add an expense and send a chat message.
3. Restart or redeploy (or leave the site idle for about 15 minutes), then open it again. It wakes up, the data is gone and only the demo user is left. That is expected on the free plan.

If data must last, move to a paid Render plan, attach a persistent disk (for example at `/var/data`) and set `SPENDLY_DB_PATH=/var/data/spendly.db`.

On any other host, start the app with gunicorn, where `PORT` is the port your host provides:

```bash
gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 4
```

Don't use `python app.py` in production, because it turns on Flask's debugger. Keep to one worker: with several, they can clash while creating the demo user on first start.

## Known limitations

- Forms don't use CSRF tokens yet. The `SameSite=Lax` session cookie gives partial protection.
- The demo account is created on every new database, including in production.
- There is no password reset or email verification.

## Contributing

1. Create a branch from `main`.
2. Make your change and add tests for it.
3. Run `pytest` and open a pull request.

Project conventions are in [CLAUDE.md](CLAUDE.md). In short: routes go in `app.py`, SQL goes in `database/db.py` with `?` placeholders, templates use `url_for()` for links, and styles use CSS variables.

## License

This project doesn't have a license yet.
