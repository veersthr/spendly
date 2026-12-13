import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import date
from typing import NamedTuple, Optional

from werkzeug.security import generate_password_hash

from validation import normalize_description, validate_expense_form

# SPENDLY_DB_PATH points the database somewhere else (on Render's free plan,
# data/spendly.db inside the app, which is NOT kept across restarts or
# redeploys); locally it falls back to expense_tracker.db in the project root.
DB_PATH = os.environ.get("SPENDLY_DB_PATH") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "expense_tracker.db",
)


def get_db():
    """Return a SQLite connection with Row access and foreign keys enabled.

    The caller is responsible for closing the connection. If the database's
    folder is missing (a fresh deploy with SPENDLY_DB_PATH=data/spendly.db,
    or the folder was removed), it is created and the connection retried
    (Step 16); the normal path never touches the filesystem first. DB_PATH is
    read on every call, because the tests point it at a temporary file.
    """
    try:
        conn = sqlite3.connect(DB_PATH)
    except sqlite3.OperationalError:
        folder = os.path.dirname(DB_PATH)
        if not folder or os.path.isdir(folder):
            raise
        os.makedirs(folder, exist_ok=True)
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
                updated_at TEXT DEFAULT (datetime('now')),
                summary      TEXT,
                summary_upto INTEGER
            )
            """)
        # Step 16: a short summary of the messages that dropped out of the
        # history window; summary_upto is the newest chat_messages id in it.
        thread_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(chat_threads)")
        }
        if "summary" not in thread_columns:
            conn.execute("ALTER TABLE chat_threads ADD COLUMN summary TEXT")
        if "summary_upto" not in thread_columns:
            conn.execute("ALTER TABLE chat_threads ADD COLUMN summary_upto INTEGER")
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
        # Chat messages sent per user per day (Step 14). Kept apart from
        # chat_messages, so deleting a thread doesn't give messages back and
        # a request whose model call failed still counts. busy_until marks a
        # message still waiting for its reply (one at a time per user).
        conn.execute("""
            CREATE TABLE IF NOT EXISTS chat_usage (
                user_id    INTEGER NOT NULL
                           REFERENCES users(id) ON DELETE CASCADE,
                day        TEXT NOT NULL,
                count      INTEGER NOT NULL DEFAULT 0 CHECK (count >= 0),
                busy_until TEXT,
                PRIMARY KEY (user_id, day)
            )
            """)
        usage_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(chat_usage)")
        }
        if "busy_until" not in usage_columns:
            conn.execute("ALTER TABLE chat_usage ADD COLUMN busy_until TEXT")
        # One embedding per distinct active description per user (Step 15).
        # text_key is normalize_description(description); vector holds
        # float32 bytes written and read by chatbot/search.py.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS description_vectors (
                user_id    INTEGER NOT NULL
                           REFERENCES users(id) ON DELETE CASCADE,
                text_key   TEXT NOT NULL,
                model      TEXT NOT NULL,
                vector     BLOB NOT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                PRIMARY KEY (user_id, text_key, model)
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


def _write(sql, params, conn=None):
    """Run one write; return (rowcount, lastrowid).

    With conn, the statement joins the caller's transaction and the caller
    commits (used by confirm_pending_action). Without it, a fresh connection
    runs the statement and commits at once.
    """
    if conn is not None:
        cursor = conn.execute(sql, params)
        return cursor.rowcount, cursor.lastrowid
    own = get_db()
    try:
        cursor = own.execute(sql, params)
        own.commit()
        return cursor.rowcount, cursor.lastrowid
    finally:
        own.close()


def _read_one(sql, params, conn=None):
    """fetchone() on conn if given, else on a fresh connection."""
    if conn is not None:
        return conn.execute(sql, params).fetchone()
    own = get_db()
    try:
        return own.execute(sql, params).fetchone()
    finally:
        own.close()


# Add expense
def create_expense(user_id, amount, category, date, description=None, conn=None):
    """Insert one expense for user_id and return its id.

    Raises sqlite3.IntegrityError if user_id does not exist (FKs are on).
    """
    _, new_id = _write(
        "INSERT INTO expenses (user_id, amount, category, date, description) "
        "VALUES (?, ?, ?, ?, ?)",
        (user_id, amount, category, date, description),
        conn,
    )
    return new_id


# Edit expense
def get_expense_by_id(expense_id, user_id, conn=None):
    """Active row (id, amount, category, date, description) owned by user_id.

    Returns None if missing, owned by another user or deleted.
    """
    return _read_one(
        "SELECT id, amount, category, date, description FROM expenses "
        "WHERE id = ? AND user_id = ? AND deleted_at IS NULL",
        (expense_id, user_id),
        conn,
    )


def update_expense(
    expense_id, user_id, amount, category, date, description=None, conn=None
):
    """Update one expense owned by user_id.

    Returns the number of rows changed: 1 if updated, 0 if the expense does
    not exist, belongs to another user or is deleted. user_id and created_at
    never change.
    """
    rowcount, _ = _write(
        "UPDATE expenses SET amount = ?, category = ?, date = ?, "
        "description = ? WHERE id = ? AND user_id = ? AND deleted_at IS NULL",
        (amount, category, date, description, expense_id, user_id),
        conn,
    )
    if rowcount:
        prune_description_vectors(user_id, conn=conn)
    return rowcount


# Delete expense
def delete_expense(expense_id, user_id, conn=None):
    """Soft-delete one expense owned by user_id by setting deleted_at.

    The row stays in the table, hidden from every read, so it can be restored
    later. Returns rows changed: 1 if deleted, 0 if missing, owned by another
    user or already deleted.
    """
    rowcount, _ = _write(
        "UPDATE expenses SET deleted_at = datetime('now') "
        "WHERE id = ? AND user_id = ? AND deleted_at IS NULL",
        (expense_id, user_id),
        conn,
    )
    if rowcount:
        prune_description_vectors(user_id, conn=conn)
    return rowcount


# Restore expense (Step 12: chat only, through a confirmed pending action)
def get_deleted_expenses(user_id, limit=10):
    """Soft-deleted rows (id, amount, category, date, description, deleted_at)
    owned by user_id, most recently deleted first."""
    conn = get_db()
    try:
        return conn.execute(
            "SELECT id, amount, category, date, description, deleted_at "
            "FROM expenses WHERE user_id = ? AND deleted_at IS NOT NULL "
            "ORDER BY deleted_at DESC, id DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()
    finally:
        conn.close()


def get_deleted_expense(expense_id, user_id, conn=None):
    """One soft-deleted row owned by user_id, or None."""
    return _read_one(
        "SELECT id, amount, category, date, description, deleted_at "
        "FROM expenses WHERE id = ? AND user_id = ? AND deleted_at IS NOT NULL",
        (expense_id, user_id),
        conn,
    )


def restore_expense(expense_id, user_id, conn=None):
    """Clear deleted_at on one of user_id's deleted expenses; returns rowcount."""
    rowcount, _ = _write(
        "UPDATE expenses SET deleted_at = NULL "
        "WHERE id = ? AND user_id = ? AND deleted_at IS NOT NULL",
        (expense_id, user_id),
        conn,
    )
    if rowcount:
        prune_description_vectors(user_id, conn=conn)
    return rowcount


# Chat pending actions (Step 12). A change the Expense agent prepared waits
# here until the user presses Confirm or Cancel.
def create_pending_action(
    user_id, action, expense_id, payload, ttl_minutes=10, thread_id=None
):
    """Insert a 'pending' action and return its id.

    payload is a dict {"new": values | None, "old": values | None}; it is
    stored as JSON. expires_at uses SQLite's UTC clock, like the checks below.
    thread_id links the action to the chat thread it was prepared in (Step 13).
    """
    _, action_id = _write(
        "INSERT INTO pending_actions "
        "(user_id, thread_id, action, expense_id, payload, expires_at) "
        "VALUES (?, ?, ?, ?, ?, datetime('now', ?))",
        (
            user_id,
            thread_id,
            action,
            expense_id,
            json.dumps(payload, ensure_ascii=False),
            f"+{int(ttl_minutes)} minutes",
        ),
    )
    return action_id


def get_pending_action(action_id, user_id):
    """The pending_actions row owned by user_id (any status), or None."""
    return _read_one(
        "SELECT id, user_id, action, expense_id, payload, status, "
        "created_at, expires_at FROM pending_actions "
        "WHERE id = ? AND user_id = ?",
        (action_id, user_id),
    )


def cancel_pending_action(action_id, user_id):
    """Mark a pending action cancelled; returns rowcount (0 if not pending)."""
    rowcount, _ = _write(
        "UPDATE pending_actions SET status = 'cancelled' "
        "WHERE id = ? AND user_id = ? AND status = 'pending'",
        (action_id, user_id),
    )
    return rowcount


# confirm_pending_action() outcomes
CONFIRMED = "confirmed"
NOT_FOUND = "not_found"  # missing, or owned by another user
NOT_PENDING = "not_pending"  # already confirmed, cancelled or expired
EXPIRED = "expired"  # past expires_at; the row is now marked 'expired'
CONFLICT = "conflict"  # the expense changed since the card was shown
INVALID = "invalid"  # the values no longer pass validate_expense_form()

CONFLICT_MESSAGE = "This expense has changed since the card was shown."


class ConfirmResult(NamedTuple):
    """What confirm_pending_action() did.

    detail: the current status for NOT_PENDING, the user-facing message for
    CONFLICT / INVALID, otherwise None. On CONFIRMED, action and values
    describe the saved change (values are the new values, or the deleted
    row's values for a delete).
    """

    outcome: str
    expense_id: Optional[int] = None
    detail: Optional[str] = None
    action: Optional[str] = None
    values: Optional[dict] = None


def expense_values(row):
    """An expense row as {"amount": float, "category", "date", "description"}."""
    return {
        "amount": float(row["amount"]),
        "category": row["category"],
        "date": row["date"],
        "description": row["description"] or None,
    }


def _form_from(values):
    """Stored expense values -> the string form validate_expense_form() reads."""
    return {
        "amount": f"{float(values['amount']):.2f}",
        "category": values["category"],
        "date": values["date"],
        "description": values.get("description") or "",
    }


def _current_target(conn, action, expense_id, user_id):
    """The row the action will change, read inside the transaction, or None."""
    if action == "restore":
        return get_deleted_expense(expense_id, user_id, conn=conn)
    return get_expense_by_id(expense_id, user_id, conn=conn)


def _apply_action(conn, action, user_id, expense_id, new):
    """Run the change on conn through the normal helpers.

    Returns the expense id, or None if no row matched (the target changed).
    """
    if action == "add":
        return create_expense(
            user_id,
            new["amount"],
            new["category"],
            new["date"],
            new["description"],
            conn=conn,
        )
    if action == "edit":
        changed = update_expense(
            expense_id,
            user_id,
            new["amount"],
            new["category"],
            new["date"],
            new["description"],
            conn=conn,
        )
    elif action == "delete":
        changed = delete_expense(expense_id, user_id, conn=conn)
    elif action == "restore":
        changed = restore_expense(expense_id, user_id, conn=conn)
    else:
        raise ValueError(f"Unknown action {action!r}")
    return expense_id if changed else None


def _claim_failure(conn, action_id, user_id):
    """Why the claim matched no row; marks an expired action 'expired'."""
    row = conn.execute(
        "SELECT status FROM pending_actions WHERE id = ? AND user_id = ?",
        (action_id, user_id),
    ).fetchone()
    if row is None:
        return ConfirmResult(NOT_FOUND)
    if row["status"] != "pending":
        return ConfirmResult(NOT_PENDING, detail=row["status"])
    conn.execute(
        "UPDATE pending_actions SET status = 'expired' "
        "WHERE id = ? AND user_id = ? AND status = 'pending'",
        (action_id, user_id),
    )
    return ConfirmResult(EXPIRED)


def confirm_pending_action(action_id, user_id, today):
    """Apply one pending action for user_id and return a ConfirmResult.

    The claim, a re-check of the target, the expense change and the audit row
    share one transaction, so an action is applied at most once, a failed
    change never leaves it marked 'confirmed', and an edit or delete is
    refused (CONFLICT) if the expense changed after the card was shown.
    """
    conn = get_db()
    conn.isolation_level = None  # manage the transaction by hand

    def rollback(result):
        conn.execute("ROLLBACK")
        return result

    try:
        conn.execute("BEGIN IMMEDIATE")
        claimed = conn.execute(
            "UPDATE pending_actions SET status = 'confirmed' "
            "WHERE id = ? AND user_id = ? AND status = 'pending' "
            "AND expires_at > datetime('now')",
            (action_id, user_id),
        ).rowcount
        if not claimed:
            conn.execute("ROLLBACK")
            return _claim_failure(conn, action_id, user_id)  # autocommit

        row = conn.execute(
            "SELECT action, expense_id, payload FROM pending_actions WHERE id = ?",
            (action_id,),
        ).fetchone()
        action, expense_id = row["action"], row["expense_id"]
        payload = json.loads(row["payload"])
        new, old = payload.get("new"), payload.get("old")

        if action != "add":
            # The expense must still be exactly what the card showed.
            current = _current_target(conn, action, expense_id, user_id)
            if current is None or expense_values(current) != old:
                return rollback(ConfirmResult(CONFLICT, detail=CONFLICT_MESSAGE))
            old = expense_values(current)

        if action != "delete":
            new, error = validate_expense_form(_form_from(new), today)
            if error:
                return rollback(ConfirmResult(INVALID, detail=error))

        expense_id = _apply_action(conn, action, user_id, expense_id, new)
        if expense_id is None:
            return rollback(ConfirmResult(CONFLICT, detail=CONFLICT_MESSAGE))

        conn.execute(
            "INSERT INTO audit_log "
            "(user_id, expense_id, action, source, old_values, new_values) "
            "VALUES (?, ?, ?, 'chat', ?, ?)",
            (
                user_id,
                expense_id,
                action,
                json.dumps(old, ensure_ascii=False) if old else None,
                None if action == "delete" else json.dumps(new, ensure_ascii=False),
            ),
        )
        conn.execute("COMMIT")
        return ConfirmResult(
            CONFIRMED,
            expense_id,
            action=action,
            values=old if action == "delete" else new,
        )
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


# Chat daily limit (Step 14). claim_chat_message() outcomes:
CHAT_CLAIMED = "claimed"  # counted; the user's message may go to the model
CHAT_LIMIT = "limit"  # the user already sent `limit` messages that day
CHAT_BUSY = "busy"  # the user's previous message is still waiting for a reply
# A claim holds the user's lock until release_chat_message(), or at most this
# long, so a worker that died mid-request can't lock the user out for good.
CHAT_BUSY_SECONDS = 120


def claim_chat_message(user_id, day, limit):
    """Count one chat message for user_id on day (ISO date) and lock the user.

    Returns CHAT_CLAIMED, CHAT_LIMIT (also for a limit of 0 or less) or
    CHAT_BUSY. The count and the lock are taken in one statement, so two
    requests at once can never both take the last message, and one user
    can't have several replies running at the same time. Call
    release_chat_message() when the request ends.
    """
    if limit <= 0:
        return CHAT_LIMIT
    rowcount, _ = _write(
        "INSERT INTO chat_usage (user_id, day, count, busy_until) "
        "VALUES (?, ?, 1, datetime('now', ?)) "
        "ON CONFLICT (user_id, day) DO UPDATE SET "
        "count = count + 1, busy_until = excluded.busy_until "
        "WHERE count < ? "
        "AND (busy_until IS NULL OR busy_until <= datetime('now'))",
        (user_id, day, f"+{CHAT_BUSY_SECONDS} seconds", limit),
    )
    if rowcount == 1:
        return CHAT_CLAIMED
    return CHAT_LIMIT if get_chat_usage(user_id, day) >= limit else CHAT_BUSY


def release_chat_message(user_id, day):
    """Unlock user_id after the message claimed on day has been answered."""
    _write(
        "UPDATE chat_usage SET busy_until = NULL WHERE user_id = ? AND day = ?",
        (user_id, day),
    )


def get_chat_usage(user_id, day):
    """How many chat messages user_id sent on day (ISO date); 0 if none."""
    row = _read_one(
        "SELECT count FROM chat_usage WHERE user_id = ? AND day = ?",
        (user_id, day),
    )
    return row["count"] if row else 0


# Chat threads and messages (Step 13). Every query is scoped to the owner:
# threads by user_id, messages through a join on chat_threads.
def create_chat_thread(user_id, title):
    """Insert a chat thread for user_id and return its id."""
    _, thread_id = _write(
        "INSERT INTO chat_threads (user_id, title) VALUES (?, ?)",
        (user_id, title),
    )
    return thread_id


def get_chat_threads(user_id, limit=50):
    """The user's threads (id, title, updated_at), most recently updated first."""
    conn = get_db()
    try:
        return conn.execute(
            "SELECT id, title, updated_at FROM chat_threads "
            "WHERE user_id = ? ORDER BY updated_at DESC, id DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()
    finally:
        conn.close()


def get_chat_thread(thread_id, user_id):
    """The thread owned by user_id, or None."""
    return _read_one(
        "SELECT id, title, created_at, updated_at FROM chat_threads "
        "WHERE id = ? AND user_id = ?",
        (thread_id, user_id),
    )


def get_chat_messages(thread_id, user_id, limit=None):
    """(role, content, created_at) rows of the user's thread, oldest first.

    With limit, only the last `limit` messages (still oldest first). A thread
    that is missing or owned by someone else gives [].
    """
    base = (
        "SELECT m.id, m.role, m.content, m.created_at FROM chat_messages m "
        "JOIN chat_threads t ON t.id = m.thread_id "
        "WHERE m.thread_id = ? AND t.user_id = ?"
    )
    conn = get_db()
    try:
        if limit is None:
            return conn.execute(
                base + " ORDER BY m.id", (thread_id, user_id)
            ).fetchall()
        return conn.execute(
            "SELECT role, content, created_at FROM ("
            + base
            + " ORDER BY m.id DESC LIMIT ?) ORDER BY id",
            (thread_id, user_id, limit),
        ).fetchall()
    finally:
        conn.close()


def add_chat_exchange(thread_id, user_id, user_text, reply):
    """Save one user message and its reply in the user's thread.

    One transaction: the ownership check (bumping updated_at) and both inserts
    succeed together. Returns False and writes nothing if the thread is not
    the user's.
    """
    conn = get_db()
    conn.isolation_level = None  # manage the transaction by hand
    try:
        conn.execute("BEGIN IMMEDIATE")
        owned = conn.execute(
            "UPDATE chat_threads SET updated_at = datetime('now') "
            "WHERE id = ? AND user_id = ?",
            (thread_id, user_id),
        ).rowcount
        if not owned:
            conn.execute("ROLLBACK")
            return False
        conn.executemany(
            "INSERT INTO chat_messages (thread_id, role, content) " "VALUES (?, ?, ?)",
            [(thread_id, "user", user_text), (thread_id, "assistant", reply)],
        )
        conn.execute("COMMIT")
        return True
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def delete_chat_thread(thread_id, user_id):
    """Delete the user's thread; returns rowcount.

    Its messages and pending actions go by ON DELETE CASCADE. Expenses and
    audit_log rows are never touched.
    """
    rowcount, _ = _write(
        "DELETE FROM chat_threads WHERE id = ? AND user_id = ?",
        (thread_id, user_id),
    )
    return rowcount


# ------------------------------------------------------------------ #
# Chat summaries (Step 16)                                            #
# ------------------------------------------------------------------ #


def get_chat_summary(thread_id, user_id):
    """A row with the user's thread summary and summary_upto, or None if
    the thread is missing or not theirs."""
    return _read_one(
        "SELECT summary, summary_upto FROM chat_threads "
        "WHERE id = ? AND user_id = ?",
        (thread_id, user_id),
    )


def get_messages_to_summarise(thread_id, user_id, keep_last):
    """(id, role, content) rows not yet in the summary, oldest first.

    Only messages older than the thread's last `keep_last` messages (those
    still go to the model as history) and newer than summary_upto. A thread
    that is missing or owned by someone else gives [].
    """
    if keep_last < 0:
        return []
    conn = get_db()
    try:
        return conn.execute(
            "SELECT m.id, m.role, m.content FROM chat_messages m "
            "JOIN chat_threads t ON t.id = m.thread_id "
            "WHERE m.thread_id = ? AND t.user_id = ? "
            "AND m.id > COALESCE(t.summary_upto, 0) "
            "AND m.id NOT IN ("
            "SELECT id FROM chat_messages WHERE thread_id = ? "
            "ORDER BY id DESC LIMIT ?) "
            "ORDER BY m.id",
            (thread_id, user_id, thread_id, keep_last),
        ).fetchall()
    finally:
        conn.close()


def save_chat_summary(thread_id, user_id, summary, upto_id):
    """Store the user's thread summary; returns rowcount.

    Only moves forward: refused (0) when upto_id is not newer than the
    stored summary_upto, so two overlapping requests cannot undo each
    other. updated_at is not touched (the thread list order stays).
    """
    rowcount, _ = _write(
        "UPDATE chat_threads SET summary = ?, summary_upto = ? "
        "WHERE id = ? AND user_id = ? "
        "AND (summary_upto IS NULL OR summary_upto < ?)",
        (summary, upto_id, thread_id, user_id, upto_id),
    )
    return rowcount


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


# Search by meaning (Step 15). The vectors are bytes here; chatbot/search.py
# encodes and compares them. Descriptions are matched on their
# normalize_description() key, computed in Python because SQLite's lower()
# only folds ASCII letters.
#
# update_expense() / delete_expense() / restore_expense() prune vectors right
# after their change. With conn= that is one transaction; without it the
# change has already committed, so a crash in between can leave a stale
# vector. That is harmless: chatbot/search.py prunes again before searching.
@contextmanager
def _connection(conn=None):
    """conn itself (the caller commits and closes), or a fresh connection
    that is closed afterwards."""
    if conn is not None:
        yield conn
        return
    own = get_db()
    try:
        yield own
    finally:
        own.close()


def _scoped_rows(
    conn, user_id, start_date, end_date, category, extra_sql="", extra_params=()
):
    """Active rows (id, amount, category, date, description), newest first,
    in the date bounds, optionally one category, plus an optional AND clause."""
    return conn.execute(
        "SELECT id, amount, category, date, description FROM expenses "
        "WHERE "
        + _EXPENSE_SCOPE
        + " AND (? IS NULL OR category = ?)"
        + extra_sql
        + " ORDER BY date DESC, id DESC",
        _scope_params(user_id, start_date, end_date)
        + (category, category)
        + tuple(extra_params),
    ).fetchall()


def get_active_descriptions(user_id, conn=None):
    """Set of normalised keys of user_id's active, non-empty descriptions."""
    with _connection(conn) as c:
        rows = c.execute(
            "SELECT DISTINCT description FROM expenses "
            "WHERE user_id = ? AND deleted_at IS NULL "
            "AND description IS NOT NULL AND TRIM(description) != ''",
            (user_id,),
        ).fetchall()
    keys = {normalize_description(r["description"]) for r in rows}
    keys.discard("")
    return keys


def get_description_vectors(user_id, model, conn=None):
    """[(text_key, vector_bytes)] stored for user_id and model."""
    with _connection(conn) as c:
        rows = c.execute(
            "SELECT text_key, vector FROM description_vectors "
            "WHERE user_id = ? AND model = ? ORDER BY text_key",
            (user_id, model),
        ).fetchall()
    return [(r["text_key"], bytes(r["vector"])) for r in rows]


def save_description_vectors(user_id, model, items):
    """Store [(text_key, vector_bytes)] for user_id and model, in one
    transaction. An existing row for the same key and model is replaced."""
    items = list(items)
    if not items:
        return
    conn = get_db()
    try:
        conn.executemany(
            "INSERT OR REPLACE INTO description_vectors "
            "(user_id, text_key, model, vector) VALUES (?, ?, ?, ?)",
            [(user_id, key, model, vector) for key, vector in items],
        )
        conn.commit()
    finally:
        conn.close()


def prune_description_vectors(user_id, conn=None):
    """Delete user_id's vectors whose key no longer belongs to an active
    expense (any model). Returns the number of rows deleted.

    With conn it joins the caller's transaction (confirm_pending_action);
    without it, it commits on its own connection.
    """
    with _connection(conn) as c:
        active = get_active_descriptions(user_id, conn=c)
        stored = {
            r["text_key"]
            for r in c.execute(
                "SELECT DISTINCT text_key FROM description_vectors "
                "WHERE user_id = ?",
                (user_id,),
            )
        }
        stale = sorted(stored - active)
        if stale:
            c.executemany(
                "DELETE FROM description_vectors WHERE user_id = ? AND text_key = ?",
                [(user_id, key) for key in stale],
            )
            if conn is None:
                c.commit()
        return len(stale)


def get_expenses_by_descriptions(
    user_id, text_keys, start_date=None, end_date=None, category=None
):
    """Active rows (id, amount, category, date, description), newest first,
    whose normalised description is in text_keys; optional inclusive date
    bounds and category. An empty text_keys returns [] without a query.

    The key match runs in Python, not as SQL IN (...): the keys come from
    normalize_description(), which SQLite's ASCII-only lower() can't repeat
    for Hindi or accented text. The SQL still narrows the rows by user,
    deleted_at, dates and category, so the cost grows with the user's rows
    in that range, which is small for a personal tracker.
    """
    keys = set(text_keys or ())
    if not keys:
        return []
    with _connection() as conn:
        rows = _scoped_rows(conn, user_id, start_date, end_date, category)
    return [r for r in rows if normalize_description(r["description"]) in keys]


def _like_pattern(word):
    """'%word%' with LIKE wildcards in word escaped (escape character \\)."""
    escaped = word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def search_descriptions_like(
    user_id, words, start_date=None, end_date=None, category=None
):
    """Active rows whose description contains any of words (case-insensitive
    for ASCII), newest first; optional inclusive date bounds and category.
    Wildcards in words are literal. Empty words returns [] without a query."""
    words = [w for w in (words or ()) if w]
    if not words:
        return []
    # One fixed clause per word; only the count shapes the SQL, every value
    # is bound through a ? placeholder.
    clause = " OR ".join(["description LIKE ? ESCAPE '\\'"] * len(words))
    conn = get_db()
    try:
        return _scoped_rows(
            conn,
            user_id,
            start_date,
            end_date,
            category,
            " AND (" + clause + ")",
            [_like_pattern(w) for w in words],
        )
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
