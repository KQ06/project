import sqlite3
from pathlib import Path

import aiosqlite

SCHEMA_PATH = Path(__file__).with_name("schema.sql")
SCHEMA_VERSION = 2


def get_schema_sql() -> str:
    """Прочитать DDL-скрипт инициализации базы данных SQLite."""
    return SCHEMA_PATH.read_text(encoding="utf-8")


def migrate_db_sync(conn: sqlite3.Connection) -> None:
    """Выполнить идемпотентную миграцию существующей схемы SQLite до актуальной версии."""
    columns = {row[1] for row in conn.execute("PRAGMA table_info(users)").fetchall()}
    if "digest_enabled" not in columns:
        conn.execute(
            "ALTER TABLE users ADD COLUMN digest_enabled INTEGER NOT NULL DEFAULT 1"
        )
    conn.executescript(get_schema_sql())
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION};")
    conn.commit()


async def migrate_db(conn: aiosqlite.Connection) -> None:
    """Асинхронно выполнить идемпотентную миграцию схемы SQLite до актуальной версии."""
    cursor = await conn.execute("PRAGMA table_info(users)")
    rows = await cursor.fetchall()
    columns = {row[1] for row in rows}
    if "digest_enabled" not in columns:
        await conn.execute(
            "ALTER TABLE users ADD COLUMN digest_enabled INTEGER NOT NULL DEFAULT 1"
        )
    await conn.executescript(get_schema_sql())
    await conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION};")
    await conn.commit()


def init_db_sync(db_path: str | Path) -> sqlite3.Connection:
    """Создать таблицы и индексы в SQLite и вернуть открытое синхронное соединение."""
    path_str = str(db_path)
    if path_str != ":memory:":
        Path(path_str).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path_str)
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.executescript(get_schema_sql())
    migrate_db_sync(conn)
    return conn


async def init_db(db_path: str | Path) -> aiosqlite.Connection:
    """Асинхронно инициализировать SQLite БД и вернуть соединение aiosqlite."""
    path_str = str(db_path)
    if path_str != ":memory:":
        Path(path_str).parent.mkdir(parents=True, exist_ok=True)
    conn = await aiosqlite.connect(path_str)
    conn.row_factory = aiosqlite.Row
    await conn.execute("PRAGMA foreign_keys = ON;")
    await conn.executescript(get_schema_sql())
    await migrate_db(conn)
    return conn
