"""Tests for spec 10: chatbot foundation.

Covers the new tables and indexes, the init_db migration, soft delete,
validation.py, requirements/env/render/CLAUDE.md changes and the privacy page.
"""

import ast
import os
import re
import sqlite3
from datetime import date, timedelta

import pytest
from werkzeug.security import generate_password_hash

import app as app_module
import database.db as db
import validation

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = {"email": "demo@spendly.com", "password": "demo123"}
TODAY = date.today()
TODAY_ISO = TODAY.isoformat()

NEW_TABLES = {
    "users",
    "expenses",
    "chat_threads",
    "chat_messages",
    "pending_actions",
    "audit_log",
}


# ---------- helpers ----------


def read_file(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


def login(client):
    return client.post("/login", data=DEMO)


def query(sql, params=()):
    conn = db.get_db()
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def execute(sql, params=()):
    """Run one write on a FK-enforcing connection; return lastrowid."""
    conn = db.get_db()
    try:
        cursor = conn.execute(sql, params)
        conn.commit()
        return cursor.lastrowid
    finally:
        conn.close()


def demo_id():
    return db.get_user_by_email(DEMO["email"])["id"]


def groceries_id():
    return query(
        "SELECT id FROM expenses WHERE description = ?", ("Weekly groceries",)
    )[0]["id"]


def stat_value(html, label):
    match = re.search(
        r'<span class="stat-label">\s*'
        + re.escape(label)
        + r'\s*</span>\s*<span class="stat-value">\s*([^<]*?)\s*</span>',
        html,
    )
    assert match, f"stat {label!r} not found on profile"
    return match.group(1)


def table_names():
    rows = query("SELECT name FROM sqlite_master WHERE type = 'table'")
    return {r["name"] for r in rows}


def index_names():
    rows = query("SELECT name FROM sqlite_master WHERE type = 'index'")
    return [r["name"] for r in rows]


def make_user(email="u@example.com"):
    return execute(
        "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
        ("U", email, "x"),
    )


def make_thread(user_id, title="hello"):
    return execute(
        "INSERT INTO chat_threads (user_id, title) VALUES (?, ?)", (user_id, title)
    )


def make_pending(user_id, thread_id=None, action="add", status=None):
    if status is None:
        return execute(
            "INSERT INTO pending_actions "
            "(user_id, thread_id, action, payload, expires_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (user_id, thread_id, action, "{}", "2099-01-01 00:00:00"),
        )
    return execute(
        "INSERT INTO pending_actions "
        "(user_id, thread_id, action, payload, status, expires_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, thread_id, action, "{}", status, "2099-01-01 00:00:00"),
    )


def make_audit(user_id, action="add", source="form"):
    return execute(
        "INSERT INTO audit_log (user_id, action, source) VALUES (?, ?, ?)",
        (user_id, action, source),
    )


def make_message(thread_id, role="user"):
    return execute(
        "INSERT INTO chat_messages (thread_id, role, content) VALUES (?, ?, ?)",
        (thread_id, role, "hi"),
    )


def render_block(key):
    """Text of one `- key: KEY` block in render.yaml (parsed as plain text)."""
    text = read_file("render.yaml")
    match = re.search(
        r"^\s*-\s*key:\s*" + re.escape(key) + r"\s*$(.*?)(?=^\s*-\s*key:|\Z)",
        text,
        re.M | re.S,
    )
    assert match, f"{key} not found in render.yaml"
    return match.group(1)


def env_example_values():
    values = {}
    for line in read_file(".env.example").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


# ---------- fresh database schema ----------


class TestFreshSchema:
    def test_fresh_db_has_all_six_tables(self, app):
        assert NEW_TABLES <= table_names(), "Expected the six spec tables to exist"

    def test_expenses_has_deleted_at_column(self, app):
        cols = {r["name"] for r in query("PRAGMA table_info(expenses)")}
        assert "deleted_at" in cols

    def test_expenses_user_date_index_exists_on_user_id_and_date(self, app):
        assert "idx_expenses_user_date" in index_names()
        info = query("PRAGMA index_info(idx_expenses_user_date)")
        cols = [r["name"] for r in sorted(info, key=lambda r: r["seqno"])]
        assert cols == ["user_id", "date"]

    def test_expenses_index_list_shows_user_date_index(self, app):
        names = [r["name"] for r in query("PRAGMA index_list(expenses)")]
        assert "idx_expenses_user_date" in names

    def test_chat_messages_thread_index_exists(self, app):
        assert "idx_chat_messages_thread" in index_names()
        info = query("PRAGMA index_info(idx_chat_messages_thread)")
        cols = [r["name"] for r in sorted(info, key=lambda r: r["seqno"])]
        assert cols == ["thread_id", "id"]

    def test_chat_threads_columns(self, app):
        cols = {r["name"] for r in query("PRAGMA table_info(chat_threads)")}
        assert {"id", "user_id", "title", "created_at", "updated_at"} <= cols

    def test_pending_actions_columns(self, app):
        cols = {r["name"] for r in query("PRAGMA table_info(pending_actions)")}
        assert {
            "id",
            "user_id",
            "thread_id",
            "action",
            "expense_id",
            "payload",
            "status",
            "created_at",
            "expires_at",
        } <= cols

    def test_audit_log_columns(self, app):
        cols = {r["name"] for r in query("PRAGMA table_info(audit_log)")}
        assert {
            "id",
            "user_id",
            "expense_id",
            "action",
            "source",
            "old_values",
            "new_values",
            "created_at",
        } <= cols

    def test_pending_status_defaults_to_pending(self, app):
        pid = make_pending(demo_id())
        row = query("SELECT status FROM pending_actions WHERE id = ?", (pid,))[0]
        assert row["status"] == "pending"

    def test_created_at_defaults_are_filled(self, app):
        tid = make_thread(demo_id())
        row = query(
            "SELECT created_at, updated_at FROM chat_threads WHERE id = ?", (tid,)
        )[0]
        assert row["created_at"] and row["updated_at"]


# ---------- idempotency ----------


class TestIdempotency:
    def test_init_db_twice_raises_nothing_and_keeps_schema(self, app):
        before_tables = table_names()
        before_indexes = sorted(index_names())
        db.init_db()
        db.init_db()
        assert table_names() == before_tables
        assert sorted(index_names()) == before_indexes

    def test_no_duplicate_indexes(self, app):
        db.init_db()
        names = index_names()
        assert names.count("idx_expenses_user_date") == 1
        assert names.count("idx_chat_messages_thread") == 1

    def test_seed_twice_creates_no_duplicate_demo_data(self, app):
        db.seed_db()
        db.seed_db()
        users = query("SELECT COUNT(*) AS n FROM users")[0]["n"]
        expenses = query("SELECT COUNT(*) AS n FROM expenses")[0]["n"]
        assert users == 1
        assert expenses == 8

    def test_init_db_does_not_lose_existing_data(self, app):
        db.init_db()
        assert len(db.get_user_expenses(demo_id())) == 8


# ---------- migration of an old database ----------


class TestOldSchemaMigration:
    @pytest.fixture
    def old_db(self, app, tmp_path, monkeypatch):
        path = str(tmp_path / "old.db")
        conn = sqlite3.connect(path)
        conn.executescript("""
            CREATE TABLE users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT DEFAULT (datetime('now'))
            );
            CREATE TABLE expenses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                amount REAL NOT NULL,
                category TEXT NOT NULL,
                date TEXT NOT NULL,
                description TEXT,
                created_at TEXT DEFAULT (datetime('now')),
                FOREIGN KEY (user_id) REFERENCES users(id)
            );
            """)
        conn.execute(
            "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
            ("Old User", "old@example.com", generate_password_hash("oldpass123")),
        )
        conn.executemany(
            "INSERT INTO expenses (user_id, amount, category, date, description) "
            "VALUES (?, ?, ?, ?, ?)",
            [
                (1, 100.00, "Food", TODAY_ISO, "old one"),
                (1, 250.50, "Bills", TODAY_ISO, "old two"),
            ],
        )
        conn.commit()
        conn.close()
        monkeypatch.setattr(db, "DB_PATH", path)
        return path

    def test_old_db_lacks_deleted_at_before_init(self, old_db):
        cols = {r["name"] for r in query("PRAGMA table_info(expenses)")}
        assert "deleted_at" not in cols, "Fixture should model the old schema"

    def test_init_db_adds_deleted_at(self, old_db):
        db.init_db()
        cols = {r["name"] for r in query("PRAGMA table_info(expenses)")}
        assert "deleted_at" in cols

    def test_init_db_twice_on_old_db_does_not_fail(self, old_db):
        db.init_db()
        db.init_db()
        cols = [r["name"] for r in query("PRAGMA table_info(expenses)")]
        assert cols.count("deleted_at") == 1

    def test_existing_rows_stay_active(self, old_db):
        db.init_db()
        db.init_db()
        rows = query("SELECT deleted_at FROM expenses")
        assert len(rows) == 2
        assert all(r["deleted_at"] is None for r in rows)

    def test_old_db_gets_new_tables_and_indexes(self, old_db):
        db.init_db()
        assert NEW_TABLES <= table_names()
        assert "idx_expenses_user_date" in index_names()
        assert "idx_chat_messages_thread" in index_names()

    def test_totals_unchanged_after_migration(self, old_db):
        db.init_db()
        db.init_db()
        summary = db.get_expense_summary(1)
        assert summary["total_spent"] == pytest.approx(350.50)
        assert summary["transaction_count"] == 2
        assert len(db.get_user_expenses(1)) == 2

    def test_migrated_expenses_visible_on_profile(self, old_db, client):
        db.init_db()
        resp = client.post(
            "/login", data={"email": "old@example.com", "password": "oldpass123"}
        )
        assert resp.status_code == 302
        html = client.get("/profile").get_data(as_text=True)
        assert stat_value(html, "Total spent") == "₹350.50"
        assert stat_value(html, "Transactions") == "2"
        assert "old one" in html and "old two" in html


# ---------- foreign keys and cascade ----------


class TestCascade:
    @pytest.mark.parametrize("table", ["chat_threads", "pending_actions", "audit_log"])
    def test_user_fk_cascades_on_delete(self, app, table):
        fks = query(f"PRAGMA foreign_key_list({table})")  # fixed names only
        user_fks = [r for r in fks if r["table"] == "users"]
        assert user_fks, f"{table} has no FK to users"
        assert user_fks[0]["to"] == "id"
        assert user_fks[0]["on_delete"].upper() == "CASCADE"

    def test_messages_fk_cascades_from_thread(self, app):
        fks = query("PRAGMA foreign_key_list(chat_messages)")
        thread_fks = [r for r in fks if r["table"] == "chat_threads"]
        assert thread_fks and thread_fks[0]["on_delete"].upper() == "CASCADE"

    def test_pending_actions_thread_fk_cascades(self, app):
        fks = query("PRAGMA foreign_key_list(pending_actions)")
        thread_fks = [r for r in fks if r["table"] == "chat_threads"]
        assert thread_fks and thread_fks[0]["on_delete"].upper() == "CASCADE"

    def test_deleting_user_removes_all_their_chat_data(self, app):
        uid = make_user("gone@example.com")
        other = make_user("stay@example.com")
        tid = make_thread(uid)
        make_message(tid, "user")
        make_message(tid, "assistant")
        make_pending(uid, tid)
        make_pending(uid, None, action="delete")
        make_audit(uid)
        other_tid = make_thread(other)
        make_message(other_tid)
        make_pending(other, other_tid)
        make_audit(other)

        execute("DELETE FROM users WHERE id = ?", (uid,))

        def count(table, col, val):
            return query(f"SELECT COUNT(*) AS n FROM {table} WHERE {col} = ?", (val,))[
                0
            ]["n"]

        assert count("chat_threads", "user_id", uid) == 0
        assert count("chat_messages", "thread_id", tid) == 0
        assert count("pending_actions", "user_id", uid) == 0
        assert count("audit_log", "user_id", uid) == 0
        # Another user's rows are untouched.
        assert count("chat_threads", "user_id", other) == 1
        assert count("chat_messages", "thread_id", other_tid) == 1
        assert count("pending_actions", "user_id", other) == 1
        assert count("audit_log", "user_id", other) == 1

    def test_deleting_thread_removes_its_messages_and_pending(self, app):
        uid = make_user("t@example.com")
        tid = make_thread(uid)
        make_message(tid)
        make_pending(uid, tid)
        execute("DELETE FROM chat_threads WHERE id = ?", (tid,))
        assert query("SELECT COUNT(*) AS n FROM chat_messages")[0]["n"] == 0
        assert query("SELECT COUNT(*) AS n FROM pending_actions")[0]["n"] == 0

    def test_thread_for_missing_user_is_rejected(self, app):
        with pytest.raises(sqlite3.IntegrityError):
            make_thread(99999)

    def test_message_for_missing_thread_is_rejected(self, app):
        with pytest.raises(sqlite3.IntegrityError):
            make_message(99999)


# ---------- CHECK constraints ----------


class TestCheckConstraints:
    def test_message_role_system_rejected(self, app):
        tid = make_thread(demo_id())
        with pytest.raises(sqlite3.IntegrityError):
            make_message(tid, "system")

    @pytest.mark.parametrize("role", ["user", "assistant"])
    def test_message_valid_roles_accepted(self, app, role):
        tid = make_thread(demo_id())
        assert make_message(tid, role)

    def test_pending_status_done_rejected(self, app):
        with pytest.raises(sqlite3.IntegrityError):
            make_pending(demo_id(), status="done")

    @pytest.mark.parametrize("status", ["pending", "confirmed", "cancelled", "expired"])
    def test_pending_valid_statuses_accepted(self, app, status):
        assert make_pending(demo_id(), status=status)

    def test_pending_invalid_action_rejected(self, app):
        with pytest.raises(sqlite3.IntegrityError):
            make_pending(demo_id(), action="update")

    @pytest.mark.parametrize("action", ["add", "edit", "delete", "restore"])
    def test_pending_valid_actions_accepted(self, app, action):
        assert make_pending(demo_id(), action=action)

    def test_audit_source_api_rejected(self, app):
        with pytest.raises(sqlite3.IntegrityError):
            make_audit(demo_id(), source="api")

    @pytest.mark.parametrize("source", ["form", "chat"])
    def test_audit_valid_sources_accepted(self, app, source):
        assert make_audit(demo_id(), source=source)

    def test_audit_invalid_action_rejected(self, app):
        with pytest.raises(sqlite3.IntegrityError):
            make_audit(demo_id(), action="purge")

    @pytest.mark.parametrize("action", ["add", "edit", "delete", "restore"])
    def test_audit_valid_actions_accepted(self, app, action):
        assert make_audit(demo_id(), action=action)

    def test_chat_thread_title_required(self, app):
        with pytest.raises(sqlite3.IntegrityError):
            execute("INSERT INTO chat_threads (user_id) VALUES (?)", (demo_id(),))

    def test_pending_payload_and_expires_required(self, app):
        with pytest.raises(sqlite3.IntegrityError):
            execute(
                "INSERT INTO pending_actions (user_id, action) VALUES (?, ?)",
                (demo_id(), "add"),
            )


# ---------- soft delete ----------


class TestSoftDelete:
    def test_delete_redirects_to_profile(self, client):
        login(client)
        resp = client.post(f"/expenses/{groceries_id()}/delete")
        assert resp.status_code == 302
        assert resp.headers["Location"].endswith("/profile")

    def test_total_and_count_drop_on_profile(self, client):
        login(client)
        html = client.get("/profile").get_data(as_text=True)
        assert stat_value(html, "Total spent") == "₹6,800.50"
        assert stat_value(html, "Transactions") == "8"
        client.post(f"/expenses/{groceries_id()}/delete")
        html = client.get("/profile").get_data(as_text=True)
        assert stat_value(html, "Total spent") == "₹6,350.50"
        assert stat_value(html, "Transactions") == "7"
        assert "Weekly groceries" not in html

    def test_row_stays_in_table_with_deleted_at_set(self, client):
        login(client)
        eid = groceries_id()
        client.post(f"/expenses/{eid}/delete")
        rows = query("SELECT * FROM expenses WHERE id = ?", (eid,))
        assert len(rows) == 1, "Soft delete must keep the row"
        assert rows[0]["deleted_at"] is not None
        assert rows[0]["description"] == "Weekly groceries"
        assert rows[0]["amount"] == 450.0

    def test_other_rows_remain_active(self, client):
        login(client)
        client.post(f"/expenses/{groceries_id()}/delete")
        active = query("SELECT COUNT(*) AS n FROM expenses WHERE deleted_at IS NULL")
        assert active[0]["n"] == 7
        total = query("SELECT COUNT(*) AS n FROM expenses")
        assert total[0]["n"] == 8

    def test_get_delete_page_404_after_delete(self, client):
        login(client)
        eid = groceries_id()
        client.post(f"/expenses/{eid}/delete")
        assert client.get(f"/expenses/{eid}/delete").status_code == 404

    def test_post_delete_again_404(self, client):
        login(client)
        eid = groceries_id()
        client.post(f"/expenses/{eid}/delete")
        assert client.post(f"/expenses/{eid}/delete").status_code == 404

    def test_get_edit_404_after_delete(self, client):
        login(client)
        eid = groceries_id()
        client.post(f"/expenses/{eid}/delete")
        assert client.get(f"/expenses/{eid}/edit").status_code == 404

    def test_post_edit_404_after_delete_and_row_unchanged(self, client):
        login(client)
        eid = groceries_id()
        client.post(f"/expenses/{eid}/delete")
        resp = client.post(
            f"/expenses/{eid}/edit",
            data={
                "amount": "999",
                "category": "Bills",
                "date": TODAY_ISO,
                "description": "hacked",
            },
        )
        assert resp.status_code == 404
        row = query("SELECT * FROM expenses WHERE id = ?", (eid,))[0]
        assert row["amount"] == 450.0
        assert row["description"] == "Weekly groceries"

    def test_get_get_delete_does_not_delete(self, client):
        login(client)
        eid = groceries_id()
        assert client.get(f"/expenses/{eid}/delete").status_code == 200
        row = query("SELECT deleted_at FROM expenses WHERE id = ?", (eid,))[0]
        assert row["deleted_at"] is None

    def test_missing_expense_delete_404(self, client):
        login(client)
        assert client.post("/expenses/999999/delete").status_code == 404

    def test_logged_out_delete_redirects_and_deletes_nothing(self, client):
        eid = groceries_id()
        resp = client.post(f"/expenses/{eid}/delete")
        assert resp.status_code == 302
        assert "/login" in resp.headers["Location"]
        row = query("SELECT deleted_at FROM expenses WHERE id = ?", (eid,))[0]
        assert row["deleted_at"] is None

    def test_other_users_expense_404_and_untouched(self, client, new_user):
        eid = groceries_id()
        new_user(client)
        assert client.post(f"/expenses/{eid}/delete").status_code == 404
        assert client.get(f"/expenses/{eid}/delete").status_code == 404
        row = query("SELECT deleted_at FROM expenses WHERE id = ?", (eid,))[0]
        assert row["deleted_at"] is None

    def test_delete_expense_helper_returns_1_then_0(self, app):
        eid = groceries_id()
        uid = demo_id()
        assert db.delete_expense(eid, uid) == 1
        assert db.delete_expense(eid, uid) == 0

    def test_delete_expense_helper_wrong_user_returns_0(self, app):
        other = make_user("other@example.com")
        assert db.delete_expense(groceries_id(), other) == 0
        assert db.get_expense_by_id(groceries_id(), demo_id()) is not None

    def test_delete_expense_helper_missing_id_returns_0(self, app):
        assert db.delete_expense(424242, demo_id()) == 0

    def test_get_expense_by_id_none_after_delete(self, app):
        eid, uid = groceries_id(), demo_id()
        assert db.get_expense_by_id(eid, uid) is not None
        db.delete_expense(eid, uid)
        assert db.get_expense_by_id(eid, uid) is None

    def test_update_expense_returns_0_after_delete(self, app):
        eid, uid = groceries_id(), demo_id()
        db.delete_expense(eid, uid)
        assert db.update_expense(eid, uid, 1.0, "Food", TODAY_ISO, "x") == 0
        row = query("SELECT amount FROM expenses WHERE id = ?", (eid,))[0]
        assert row["amount"] == 450.0

    def test_update_expense_still_works_on_active_row(self, app):
        eid, uid = groceries_id(), demo_id()
        assert db.update_expense(eid, uid, 12.0, "Food", TODAY_ISO, "x") == 1

    def test_helpers_hide_deleted_rows(self, app):
        eid, uid = groceries_id(), demo_id()
        db.delete_expense(eid, uid)
        assert eid not in [r["id"] for r in db.get_user_expenses(uid)]
        summary = db.get_expense_summary(uid)
        assert summary["total_spent"] == pytest.approx(6350.50)
        assert summary["transaction_count"] == 7

    def test_category_totals_exclude_deleted_incl_percentages(self, app):
        eid, uid = groceries_id(), demo_id()
        db.delete_expense(eid, uid)
        rows = {r["category"]: r for r in db.get_category_totals(uid)}
        assert rows["Food"]["total"] == pytest.approx(320.50)
        for r in rows.values():
            assert r["grand_total"] == pytest.approx(6350.50)
        assert sum(r["total"] for r in rows.values()) == pytest.approx(6350.50)

    def test_deleting_whole_category_removes_it_from_breakdown(self, app):
        uid = demo_id()
        row = query("SELECT id FROM expenses WHERE category = 'Shopping'")[0]
        db.delete_expense(row["id"], uid)
        cats = [r["category"] for r in db.get_category_totals(uid)]
        assert "Shopping" not in cats

    def test_deleted_row_excluded_from_every_date_preset(self, client):
        login(client)
        client.post(f"/expenses/{groceries_id()}/delete")
        for preset in app_module.build_presets(TODAY):
            if preset["start"] is None:
                url = "/profile"
            else:
                url = f"/profile?start={preset['start']}&end={preset['end']}"
            html = client.get(url).get_data(as_text=True)
            assert (
                "Weekly groceries" not in html
            ), f"Deleted expense leaked into preset {preset['label']}"

    def test_deleted_amount_excluded_from_this_month_total(self, client):
        login(client)
        client.post(f"/expenses/{groceries_id()}/delete")
        preset = app_module.build_presets(TODAY)[0]
        html = client.get(
            f"/profile?start={preset['start']}&end={preset['end']}"
        ).get_data(as_text=True)
        assert stat_value(html, "Total spent") == "₹6,350.50"

    def test_deleted_expense_not_counted_in_ranged_helpers(self, app):
        eid, uid = groceries_id(), demo_id()
        start = (TODAY - timedelta(days=60)).isoformat()
        db.delete_expense(eid, uid)
        rows = db.get_user_expenses(uid, start, TODAY_ISO)
        assert eid not in [r["id"] for r in rows]


# ---------- validation.py ----------


class TestValidationModule:
    def test_validation_file_exists(self):
        assert os.path.isfile(os.path.join(ROOT, "validation.py"))

    def test_validation_has_no_flask_or_database_imports(self):
        tree = ast.parse(read_file("validation.py"))
        modules = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules += [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                modules.append(node.module or "")
        for mod in modules:
            top = mod.split(".")[0]
            assert top not in (
                "flask",
                "database",
                "sqlite3",
                "app",
            ), f"validation.py must not import {mod}"

    def test_names_importable_from_app(self):
        from app import EXPENSE_CATEGORIES, validate_expense_form  # noqa: F401

        assert "Food" in EXPENSE_CATEGORIES

    def test_app_names_are_the_same_objects_as_validation(self):
        assert app_module.validate_expense_form is validation.validate_expense_form
        assert app_module.EXPENSE_CATEGORIES is validation.EXPENSE_CATEGORIES

    def test_spec_example_returns_cleaned_values_without_error(self):
        values, error = validation.validate_expense_form(
            {
                "amount": "499.99",
                "category": "Food",
                "date": TODAY_ISO,
                "description": "",
            },
            TODAY,
        )
        assert error is None
        assert values["amount"] == pytest.approx(499.99)
        assert values["category"] == "Food"
        assert values["date"] == TODAY_ISO
        assert not values["description"]

    def test_plain_dict_with_description_is_cleaned(self):
        values, error = validation.validate_expense_form(
            {
                "amount": " 10 ",
                "category": "Bills",
                "date": TODAY_ISO,
                "description": "  rent  ",
            },
            TODAY,
        )
        assert error is None
        assert values["amount"] == 10.0
        assert values["description"] == "rent"

    def test_app_reexport_gives_same_result_as_validation(self):
        form = {"amount": "5", "category": "Other", "date": TODAY_ISO}
        assert app_module.validate_expense_form(form, TODAY) == (
            validation.validate_expense_form(form, TODAY)
        )

    @pytest.mark.parametrize(
        "form",
        [
            {"amount": "", "category": "Food", "date": TODAY_ISO},
            {"amount": "0", "category": "Food", "date": TODAY_ISO},
            {"amount": "-5", "category": "Food", "date": TODAY_ISO},
            {"amount": "abc", "category": "Food", "date": TODAY_ISO},
            {"amount": "1e3", "category": "Food", "date": TODAY_ISO},
            {"amount": "nan", "category": "Food", "date": TODAY_ISO},
            {"amount": "1.234", "category": "Food", "date": TODAY_ISO},
            {"amount": "10000001", "category": "Food", "date": TODAY_ISO},
            {"amount": "5", "category": "Nope", "date": TODAY_ISO},
            {"amount": "5", "category": "", "date": TODAY_ISO},
            {"amount": "5", "category": "Food", "date": ""},
            {"amount": "5", "category": "Food", "date": "not-a-date"},
            {"amount": "5", "category": "Food", "date": "2024-02-30"},
            {
                "amount": "5",
                "category": "Food",
                "date": (TODAY + timedelta(days=1)).isoformat(),
            },
            {
                "amount": "5",
                "category": "Food",
                "date": TODAY_ISO,
                "description": "x" * 201,
            },
            {},
        ],
    )
    def test_invalid_input_returns_error_message(self, form):
        values, error = validation.validate_expense_form(form, TODAY)
        assert isinstance(error, str) and error, f"Expected an error for {form}"

    def test_boundary_values_accepted(self):
        values, error = validation.validate_expense_form(
            {
                "amount": "10000000",
                "category": "Other",
                "date": TODAY_ISO,
                "description": "x" * 200,
            },
            TODAY,
        )
        assert error is None
        assert values["amount"] == 10_000_000

    def test_sql_injection_text_in_description_passes_as_text(self):
        values, error = validation.validate_expense_form(
            {
                "amount": "5",
                "category": "Food",
                "date": TODAY_ISO,
                "description": "'; DROP TABLE expenses; --",
            },
            TODAY,
        )
        assert error is None
        assert values["description"] == "'; DROP TABLE expenses; --"

    def test_error_values_keep_submitted_strings_for_refill(self):
        values, error = validation.validate_expense_form(
            {"amount": " abc ", "category": "Food", "date": TODAY_ISO}, TODAY
        )
        assert error
        assert values["amount"] == "abc"
        assert values["category"] == "Food"

    def test_add_route_still_saves_validated_values(self, client):
        login(client)
        resp = client.post(
            "/expenses/add",
            data={
                "amount": "499.99",
                "category": "Food",
                "date": TODAY_ISO,
                "description": "lunch",
            },
        )
        assert resp.status_code == 302
        assert resp.headers["Location"].endswith("/profile")
        rows = query("SELECT * FROM expenses WHERE description = ?", ("lunch",))
        assert len(rows) == 1
        assert rows[0]["amount"] == pytest.approx(499.99)
        assert rows[0]["deleted_at"] is None

    def test_add_route_invalid_amount_rerenders_with_error(self, client):
        login(client)
        resp = client.post(
            "/expenses/add",
            data={"amount": "0", "category": "Food", "date": TODAY_ISO},
        )
        assert resp.status_code == 200
        assert "₹0" in resp.get_data(as_text=True)


# ---------- requirements / env / render / app.py / CLAUDE.md ----------


class TestConfigFiles:
    @pytest.mark.parametrize(
        "package", ["langgraph", "langchain-groq", "langsmith", "python-dotenv"]
    )
    def test_requirements_pins_package_with_double_equals(self, package):
        text = read_file("requirements.txt")
        pattern = r"^" + re.escape(package) + r"==\d[\w.]*\s*$"
        assert re.search(
            pattern, text, re.M | re.I
        ), f"{package} must be pinned with =="

    def test_requirements_keeps_existing_packages(self):
        text = read_file("requirements.txt").lower()
        for name in ("flask", "werkzeug", "pytest", "gunicorn"):
            assert name in text

    def test_requirements_has_no_huggingface_packages(self):
        text = read_file("requirements.txt").lower()
        for name in ("transformers", "sentence-transformers", "huggingface"):
            assert name not in text

    def test_env_example_exists(self):
        assert os.path.isfile(os.path.join(ROOT, ".env.example"))

    @pytest.mark.parametrize(
        "key",
        [
            "SPENDLY_SECRET_KEY",
            "SPENDLY_DB_PATH",
            "GROQ_API_KEY",
            "LANGSMITH_API_KEY",
            "LANGSMITH_TRACING",
            "LANGSMITH_PROJECT",
        ],
    )
    def test_env_example_lists_variable(self, key):
        assert key in env_example_values(), f"{key} missing from .env.example"

    def test_env_example_has_no_real_keys(self):
        values = env_example_values()
        for key in ("GROQ_API_KEY", "LANGSMITH_API_KEY", "SPENDLY_SECRET_KEY"):
            value = values[key]
            assert len(value) < 20, f"{key} looks like a real secret"
            assert not value.startswith(("gsk_", "lsv2_", "lsv2")), key
        assert not re.search(
            r"gsk_[A-Za-z0-9]{10,}|lsv2_[A-Za-z0-9_]{10,}", read_file(".env.example")
        )

    def test_env_example_defaults(self):
        values = env_example_values()
        assert values["LANGSMITH_TRACING"] == "false"
        assert values["LANGSMITH_PROJECT"] == "spendly"

    def test_dotenv_is_gitignored(self):
        lines = [l.strip() for l in read_file(".gitignore").splitlines()]
        assert ".env" in lines

    @pytest.mark.parametrize("key", ["GROQ_API_KEY", "LANGSMITH_API_KEY"])
    def test_render_secret_keys_not_synced(self, key):
        block = render_block(key)
        assert re.search(r"sync:\s*false", block)
        assert "value:" not in block, f"{key} must not have a committed value"

    def test_render_langsmith_tracing_false(self):
        assert re.search(r'value:\s*"false"', render_block("LANGSMITH_TRACING"))

    @pytest.mark.parametrize("key", ["LANGSMITH_HIDE_INPUTS", "LANGSMITH_HIDE_OUTPUTS"])
    def test_render_langsmith_hides_contents(self, key):
        assert re.search(r'value:\s*"true"', render_block(key))

    def test_render_keeps_existing_settings(self):
        text = read_file("render.yaml")
        assert "SPENDLY_SECRET_KEY" in text
        assert "gunicorn app:app" in text

    def test_load_dotenv_called_before_database_import(self):
        source = read_file("app.py")
        call = re.search(r"^load_dotenv\(", source, re.M)
        assert call, "app.py must call load_dotenv() at module level"
        db_import = re.search(r"^from database\.db import", source, re.M)
        assert db_import, "app.py must import from database.db"
        assert (
            call.start() < db_import.start()
        ), "load_dotenv() must run before importing database.db"

    def test_load_dotenv_before_secret_key_is_read(self):
        source = read_file("app.py")
        call = source.index("load_dotenv(")
        secret = source.index("SPENDLY_SECRET_KEY")
        assert call < secret

    def test_app_has_no_inline_validation_definitions(self):
        tree = ast.parse(read_file("app.py"))
        defined = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
        assert "validate_expense_form" not in defined
        assert "_parse_amount" not in defined

    def test_app_does_not_contain_api_keys(self):
        source = read_file("app.py") + read_file("validation.py")
        assert not re.search(r"gsk_[A-Za-z0-9]{10,}", source)

    def test_claude_md_mentions_validation_module(self):
        assert "validation.py" in read_file("CLAUDE.md")

    @pytest.mark.parametrize(
        "package", ["langgraph", "langchain-groq", "langsmith", "python-dotenv"]
    )
    def test_claude_md_lists_approved_packages(self, package):
        assert package in read_file("CLAUDE.md")

    def test_claude_md_mentions_soft_delete(self):
        text = read_file("CLAUDE.md")
        assert "deleted_at" in text
        assert "soft" in text.lower()

    @pytest.mark.parametrize(
        "table", ["chat_threads", "chat_messages", "pending_actions", "audit_log"]
    )
    def test_claude_md_lists_new_tables(self, table):
        assert table in read_file("CLAUDE.md")

    def test_claude_md_mentions_chatbot_env_vars(self):
        text = read_file("CLAUDE.md")
        assert "GROQ_API_KEY" in text
        assert "LANGSMITH" in text


# ---------- privacy page ----------


class TestPrivacyPage:
    def test_privacy_returns_200(self, client):
        assert client.get("/privacy").status_code == 200

    @pytest.mark.parametrize(
        "needle", ["groq", "langsmith", "chat history", "deleted expenses"]
    )
    def test_privacy_mentions(self, client, needle):
        html = client.get("/privacy").get_data(as_text=True).lower()
        assert needle in html, f"/privacy should mention {needle!r}"

    def test_privacy_says_deleted_expenses_can_be_restored(self, client):
        html = client.get("/privacy").get_data(as_text=True).lower()
        assert "restor" in html

    def test_privacy_still_extends_base(self):
        source = read_file("templates", "privacy.html")
        assert re.search(r"{%\s*extends\s+[\"']base\.html[\"']\s*%}", source)

    def test_privacy_renders_base_layout(self, client):
        html = client.get("/privacy").get_data(as_text=True)
        assert "<html" in html.lower()
        assert "Privacy" in html

    def test_privacy_has_no_inline_style_tags(self):
        assert "<style" not in read_file("templates", "privacy.html").lower()

    def test_privacy_has_no_hardcoded_internal_links(self):
        source = read_file("templates", "privacy.html")
        assert not re.search(r'href="/', source)
