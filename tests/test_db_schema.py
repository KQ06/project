import asyncio
import sqlite3

import pytest

from src.bot.db.database import SCHEMA_VERSION, get_schema_sql, init_db, init_db_sync


def test_schema_creates_required_tables():
    conn = init_db_sync(":memory:")
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        table_names = {row[0] for row in rows}
        assert {
            "users",
            "deadlines",
            "notifications",
            "groups",
            "group_members",
            "group_deadlines",
        }.issubset(table_names)
        assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    finally:
        conn.close()


def test_schema_creates_indexes_on_user_id_and_due_date():
    conn = init_db_sync(":memory:")
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index'"
        ).fetchall()
        index_names = {row[0] for row in rows}
        assert "idx_deadlines_user_id" in index_names
        assert "idx_deadlines_due_date" in index_names
        assert "idx_notifications_deadline_id" in index_names
        assert "idx_groups_invite_code" in index_names
        assert "idx_group_members_user_id" in index_names
        assert "idx_group_deadlines_group_id" in index_names
    finally:
        conn.close()


def test_schema_enforces_foreign_keys():
    conn = init_db_sync(":memory:")
    try:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO deadlines (user_id, title, due_date) VALUES (?, ?, ?)",
                (999999, "Лаба 5", "2026-12-01 23:59:00"),
            )

        conn.execute(
            "INSERT INTO users (user_id, username, first_name) VALUES (?, ?, ?)",
            (101, "kq06", "Андрей"),
        )
        conn.execute(
            "INSERT INTO deadlines (id, user_id, title, due_date) VALUES (?, ?, ?, ?)",
            (1, 101, "Лаба 5", "2026-12-01 23:59:00"),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO notifications (deadline_id, offset_days, planned_at) VALUES (?, ?, ?)",
                (888, 3, "2026-11-28 09:00:00"),
            )
    finally:
        conn.close()


def test_group_tables_constraints_and_roles():
    conn = init_db_sync(":memory:")
    try:
        conn.execute(
            "INSERT INTO users (user_id, username, first_name) VALUES (?, ?, ?)",
            (101, "owner", "Староста"),
        )
        conn.execute(
            "INSERT INTO users (user_id, username, first_name) VALUES (?, ?, ?)",
            (102, "student", "Студент"),
        )
        conn.execute(
            "INSERT INTO groups (id, name, invite_code, owner_id) VALUES (?, ?, ?, ?)",
            (1, "ИУ5-31Б", "K7Q2M9XA", 101),
        )
        conn.execute(
            "INSERT INTO group_members (group_id, user_id, role) VALUES (?, ?, ?)",
            (1, 101, "admin"),
        )
        conn.execute(
            "INSERT INTO group_members (group_id, user_id, role) VALUES (?, ?, ?)",
            (1, 102, "member"),
        )
        conn.execute(
            "INSERT INTO group_deadlines (group_id, created_by, title, due_date) VALUES (?, ?, ?, ?)",
            (1, 101, "Курсовая", "2026-12-20 23:59:00"),
        )

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO group_members (group_id, user_id, role) VALUES (?, ?, ?)",
                (1, 102, "member"),
            )
        conn.execute(
            "INSERT INTO users (user_id, username, first_name) VALUES (?, ?, ?)",
            (103, "other", "Гость"),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO group_members (group_id, user_id, role) VALUES (?, ?, ?)",
                (1, 103, "guest"),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO groups (name, invite_code, owner_id) VALUES (?, ?, ?)",
                ("Другая", "K7Q2M9XA", 101),
            )
    finally:
        conn.close()


def test_migrate_v1_database_preserves_data_and_adds_groups(tmp_path):
    db_file = tmp_path / "legacy_v1.db"
    legacy = sqlite3.connect(db_file)
    legacy.executescript(
        """
        CREATE TABLE users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            timezone TEXT NOT NULL DEFAULT 'Europe/Moscow',
            remind_hour INTEGER NOT NULL DEFAULT 9,
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE deadlines (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            due_date TEXT NOT NULL,
            hours REAL,
            weight REAL,
            status TEXT NOT NULL DEFAULT 'active',
            completed_at TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        INSERT INTO users (user_id, username, first_name) VALUES (1, 'kq06', 'Андрей');
        INSERT INTO deadlines (user_id, title, due_date) VALUES (1, 'Лаба 6', '2026-12-20 23:59:00');
        """
    )
    legacy.commit()
    legacy.close()

    async def verify_async():
        conn = await init_db(db_file)
        try:
            cursor = await conn.execute("SELECT digest_enabled FROM users WHERE user_id = 1")
            user_row = await cursor.fetchone()
            assert user_row["digest_enabled"] == 1

            cursor = await conn.execute("SELECT title FROM deadlines WHERE user_id = 1")
            deadline_row = await cursor.fetchone()
            assert deadline_row["title"] == "Лаба 6"

            cursor = await conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name IN ('groups', 'group_members', 'group_deadlines')"
            )
            tables = {row[0] for row in await cursor.fetchall()}
            assert tables == {"groups", "group_members", "group_deadlines"}
        finally:
            await conn.close()

    asyncio.run(verify_async())


def test_init_db_sync_file_path_creates_parent_dir(tmp_path):
    db_file = tmp_path / "nested" / "deadlinebot.db"
    conn = init_db_sync(db_file)
    try:
        assert db_file.exists()
        assert "CREATE TABLE IF NOT EXISTS deadlines" in get_schema_sql()
    finally:
        conn.close()
