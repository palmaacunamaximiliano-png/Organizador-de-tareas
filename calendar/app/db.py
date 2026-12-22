"""Storage. SQLite by default, or Postgres if DATABASE_URL is set.

Queries are written once, with ? for values, and work in both.
Times are stored as UTC ISO text.
"""

import sqlite3
from collections.abc import Iterator

import psycopg
from cryptography.fernet import Fernet
from psycopg.rows import dict_row

from app import config

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS users (
        id {auto_id},
        team_id TEXT NOT NULL DEFAULT 'default',
        name TEXT NOT NULL,
        timezone TEXT NOT NULL,
        email TEXT
    )""",
    # subject is the user's permanent id at the provider. refresh_token is encrypted.
    """CREATE TABLE IF NOT EXISTS connections (
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        provider TEXT NOT NULL,
        subject TEXT NOT NULL,
        refresh_token TEXT NOT NULL,
        PRIMARY KEY (user_id, provider),
        UNIQUE (provider, subject)
    )""",
    """CREATE TABLE IF NOT EXISTS shifts (
        id {auto_id},
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        starts_at TEXT NOT NULL,
        ends_at TEXT NOT NULL
    )""",
    # Anonymous answers to the public survey. answers holds JSON.
    """CREATE TABLE IF NOT EXISTS survey_responses (
        id {auto_id},
        created_at TEXT NOT NULL,
        lang TEXT NOT NULL,
        answers TEXT NOT NULL
    )""",
]


class Database:
    """One open connection, to SQLite or Postgres."""

    def __init__(self):
        self.is_postgres = bool(config.DATABASE_URL)
        if self.is_postgres:
            self.connection = psycopg.connect(
                config.DATABASE_URL, row_factory=dict_row, prepare_threshold=None
            )
        else:
            self.connection = sqlite3.connect(config.DATABASE, check_same_thread=False)
            self.connection.row_factory = sqlite3.Row
            self.connection.execute("PRAGMA foreign_keys = ON")

    def execute(self, query: str, values: tuple = ()):
        if self.is_postgres:
            query = query.replace("?", "%s")  # Postgres uses %s for values
        return self.connection.execute(query, values)

    def commit(self) -> None:
        self.connection.commit()

    def close(self) -> None:
        self.connection.close()


def create_tables() -> None:
    db = Database()
    auto_id = "SERIAL PRIMARY KEY" if db.is_postgres else "INTEGER PRIMARY KEY AUTOINCREMENT"
    for table in SCHEMA:
        db.execute(table.format(auto_id=auto_id))
    add_missing_columns(db)
    db.commit()
    db.close()


def add_missing_columns(db: Database) -> None:
    """Tables made by an older version lack newer columns. Add them, keeping the data."""
    if db.is_postgres:
        rows = db.execute(
            "SELECT column_name AS name FROM information_schema.columns"
            " WHERE table_schema = current_schema() AND table_name = 'users'"
        )
    else:
        rows = db.execute("PRAGMA table_info(users)")
    if "email" not in {row["name"] for row in rows.fetchall()}:
        db.execute("ALTER TABLE users ADD COLUMN email TEXT")


def get_db() -> Iterator[Database]:
    """One connection per request. Saves only if the request succeeded."""
    db = Database()
    try:
        yield db
        db.commit()
    finally:
        db.close()


def encrypt(text: str) -> str:
    return Fernet(config.TOKEN_KEY).encrypt(text.encode()).decode()


def decrypt(text: str) -> str:
    return Fernet(config.TOKEN_KEY).decrypt(text.encode()).decode()
