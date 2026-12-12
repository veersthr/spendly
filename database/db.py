import os
import sqlite3
from datetime import date

from werkzeug.security import generate_password_hash

# SPENDLY_DB_PATH points the database at a persistent volume in production;
# locally it falls back to expense_tracker.db in the project root.
DB_PATH = os.environ.get("SPENDLY_DB_PATH") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "expense_tracker.db",
)


def get_db():
    """Return a SQLite connection with Row access and foreign keys enabled.

    The caller is responsible for closing the connection.
    """
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    """Create all tables if they do not already exist."""
    conn = get_db()
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                name          TEXT NOT NULL,
                email         TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                created_at    TEXT DEFAULT (datetime('now'))
            )
            """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS expenses (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id     INTEGER NOT NULL,
                amount      REAL NOT NULL,
                category    TEXT NOT NULL,
                date        TEXT NOT NULL,
                description TEXT,
                created_at  TEXT DEFAULT (datetime('now')),
                deleted_at  TEXT,
                FOREIGN KEY (user_id) REFERENCES users(id)
            )
            """)
        # Databases created before soft delete have no deleted_at column, and
        # CREATE TABLE IF NOT EXISTS does not add it, so migrate them here.
        expense_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(expenses)")
        }
        if "deleted_at" not in expense_columns:
            conn.execute("ALTER TABLE expenses ADD COLUMN deleted_at TEXT")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_expenses_user_date "
            "ON expenses (user_id, date)"
        )

        # Chatbot tables. Rows that belong to a user are removed with the user.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS chat_threads (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id    INTEGER NOT NULL
                           REFERENCES users(id) ON DELETE CASCADE,
                title      TEXT NOT NULL,
                created_at TEXT DEFAULT (datetime('now')),
                updated_at TEXT DEFAULT (datetime('now'))
            )
            """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS chat_messages (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                thread_id  INTEGER NOT NULL
                           REFERENCES chat_threads(id) ON DELETE CASCADE,
                role       TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
                content    TEXT NOT NULL,
                created_at TEXT DEFAULT (datetime('now'))
            )
            """)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_chat_messages_thread "
            "ON chat_messages (thread_id, id)"
        )
        # A change the Expense agent prepared, waiting for Confirm or Cancel.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS pending_actions (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id    INTEGER NOT NULL
                           REFERENCES users(id) ON DELETE CASCADE,
                thread_id  INTEGER
                           REFERENCES chat_threads(id) ON DELETE CASCADE,
                action     TEXT NOT NULL
                           CHECK (action IN ('add', 'edit', 'delete', 'restore')),
                expense_id INTEGER REFERENCES expenses(id),
                payload    TEXT NOT NULL,
                status     TEXT NOT NULL DEFAULT 'pending'
                           CHECK (status IN
                                  ('pending', 'confirmed', 'cancelled', 'expired')),
                created_at TEXT DEFAULT (datetime('now')),
                expires_at TEXT NOT NULL
            )
            """)
        # One row for every confirmed change.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS audit_log (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id    INTEGER NOT NULL
                           REFERENCES users(id) ON DELETE CASCADE,
                expense_id INTEGER REFERENCES expenses(id),
                action     TEXT NOT NULL
                           CHECK (action IN ('add', 'edit', 'delete', 'restore')),
                source     TEXT NOT NULL CHECK (source IN ('form', 'chat')),
                old_values TEXT,
                new_values TEXT,
                created_at TEXT DEFAULT (datetime('now'))
            )
            """)
        conn.commit()
    finally:
        conn.close()


def get_user_by_email(email):
    """Return the user row matching email (case-insensitive), or None."""
    conn = get_db()
    try:
        return conn.execute(
            "SELECT * FROM users WHERE lower(email) = ?",
            (email.lower(),),
        ).fetchone()
    finally:
        conn.close()


def create_user(name, email, password):
    """Insert a new user with a hashed password and return the new id.

    Raises sqlite3.IntegrityError if the email is already registered.
    """
    conn = get_db()
    try:
        cursor = conn.execute(
            "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
            (name, email, generate_password_hash(password)),
        )
        conn.commit()
        return cursor.lastrowid
    finally:
        conn.close()


def get_user_by_id(user_id):
    """Return the user row (id, name, email, created_at), or None."""
    conn = get_db()
    try:
        return conn.execute(
            "SELECT id, name, email, created_at FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
    finally:
        conn.close()


# Add expense
def create_expense(user_id, amount, category, date, description=None):
    """Insert one expense for user_id and return its id.

    Raises sqlite3.IntegrityError if user_id does not exist (FKs are on).
    """
    conn = get_db()
    try:
        cursor = conn.execute(
            "INSERT INTO expenses (user_id, amount, category, date, description) "
            "VALUES (?, ?, ?, ?, ?)",
            (user_id, amount, category, date, description),
        )
        conn.commit()
        return cursor.lastrowid
    finally:
        conn.close()


# Edit expense
def get_expense_by_id(expense_id, user_id):
    """Active row (id, amount, category, date, description) owned by user_id.

    Returns None if missing, owned by another user or deleted.
    """
    conn = get_db()
    try:
        return conn.execute(
            "SELECT id, amount, category, date, description FROM expenses "
            "WHERE id = ? AND user_id = ? AND deleted_at IS NULL",
            (expense_id, user_id),
        ).fetchone()
    finally:
        conn.close()


def update_expense(expense_id, user_id, amount, category, date, description=None):
    """Update one expense owned by user_id.

    Returns the number of rows changed: 1 if updated, 0 if the expense does
    not exist, belongs to another user or is deleted. user_id and created_at
    never change.
    """
    conn = get_db()
    try:
        cursor = conn.execute(
            "UPDATE expenses SET amount = ?, category = ?, date = ?, "
            "description = ? WHERE id = ? AND user_id = ? AND deleted_at IS NULL",
            (amount, category, date, description, expense_id, user_id),
        )
        conn.commit()
        return cursor.rowcount
    finally:
        conn.close()


# Delete expense
def delete_expense(expense_id, user_id):
    """Soft-delete one expense owned by user_id by setting deleted_at.

    The row stays in the table, hidden from every read, so it can be restored
    later. Returns rows changed: 1 if deleted, 0 if missing, owned by another
    user or already deleted.
    """
    conn = get_db()
    try:
        cursor = conn.execute(
            "UPDATE expenses SET deleted_at = datetime('now') "
            "WHERE id = ? AND user_id = ? AND deleted_at IS NULL",
            (expense_id, user_id),
        )
        conn.commit()
        return cursor.rowcount
    finally:
        conn.close()


# Profile: expense scope (user + optional inclusive date bounds)
# A fixed SQL fragment: the user filter, the soft-delete filter and the date
# bounds always travel together, and every value is bound through a `?`
# placeholder.
_EXPENSE_SCOPE = (
    "user_id = ? AND deleted_at IS NULL "
    "AND (? IS NULL OR date >= ?) AND (? IS NULL OR date <= ?)"
)


def _scope_params(user_id, start_date, end_date):
    """Parameters for _EXPENSE_SCOPE; None means no bound on that side."""
    return (user_id, start_date, start_date, end_date, end_date)


# Profile: transactions
def get_user_expenses(user_id, start_date=None, end_date=None):
    """Rows (id, amount, category, date, description), newest first.

    start_date / end_date are optional inclusive ISO (YYYY-MM-DD) bounds.
    """
    conn = get_db()
    try:
        return conn.execute(
            "SELECT id, amount, category, date, description FROM expenses "
            "WHERE " + _EXPENSE_SCOPE + " ORDER BY date DESC, id DESC",
            _scope_params(user_id, start_date, end_date),
        ).fetchall()
    finally:
        conn.close()


# Profile: summary
def get_expense_summary(user_id, start_date=None, end_date=None):
    """{"total_spent": float, "transaction_count": int, "top_category": str | None}.

    start_date / end_date are optional inclusive ISO (YYYY-MM-DD) bounds.
    """
    params = _scope_params(user_id, start_date, end_date)
    conn = get_db()
    try:
        totals = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) AS total, COUNT(*) AS cnt "
            "FROM expenses WHERE " + _EXPENSE_SCOPE,
            params,
        ).fetchone()
        top_row = conn.execute(
            "SELECT category FROM expenses WHERE " + _EXPENSE_SCOPE + " "
            "GROUP BY category ORDER BY SUM(amount) DESC, category ASC LIMIT 1",
            params,
        ).fetchone()
    finally:
        conn.close()
    return {
        "total_spent": float(totals["total"]),
        "transaction_count": int(totals["cnt"]),
        "top_category": top_row["category"] if top_row else None,
    }


# Profile: categories
def get_category_totals(user_id, start_date=None, end_date=None):
    """Rows (category, total, grand_total), largest total first.

    start_date / end_date are optional inclusive ISO (YYYY-MM-DD) bounds;
    grand_total uses the same bounds so percentages match the range.
    """
    params = _scope_params(user_id, start_date, end_date)
    conn = get_db()
    try:
        return conn.execute(
            "SELECT category, SUM(amount) AS total, "
            "(SELECT SUM(amount) FROM expenses WHERE " + _EXPENSE_SCOPE + ") "
            "AS grand_total "
            "FROM expenses WHERE " + _EXPENSE_SCOPE + " "
            "GROUP BY category ORDER BY total DESC, category ASC",
            # _EXPENSE_SCOPE appears twice (subquery + outer query), so the
            # same five parameters are bound twice, in order.
            params + params,
        ).fetchall()
    finally:
        conn.close()


def seed_db():
    """Insert a demo user and sample expenses (amounts in INR).

    Does nothing if any user already exists, so it is safe to call repeatedly.
    """
    conn = get_db()
    try:
        if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] > 0:
            return

        cursor = conn.execute(
            "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
            (
                "Demo User",
                "demo@spendly.com",
                generate_password_hash("demo123"),
            ),
        )
        user_id = cursor.lastrowid

        # Days are clamped to today so no seeded expense is in the future.
        today = date.today()
        days = [1, 3, 5, 8, 10, 12, 14, 16]
        dates = [
            date(today.year, today.month, min(day, today.day)).isoformat()
            for day in days
        ]

        expenses = [
            (user_id, 450.00, "Food", dates[0], "Weekly groceries"),
            (user_id, 180.00, "Transport", dates[1], "Metro card recharge"),
            (user_id, 1850.00, "Bills", dates[2], "Electricity bill"),
            (user_id, 600.00, "Health", dates[3], "Pharmacy"),
            (user_id, 750.00, "Entertainment", dates[4], "Movie night"),
            (user_id, 2400.00, "Shopping", dates[5], "New shoes"),
            (user_id, 320.50, "Food", dates[6], "Dinner with friends"),
            (user_id, 250.00, "Other", dates[7], "Gift wrapping and cards"),
        ]
        conn.executemany(
            "INSERT INTO expenses (user_id, amount, category, date, description) "
            "VALUES (?, ?, ?, ?, ?)",
            expenses,
        )
        conn.commit()
    finally:
        conn.close()
