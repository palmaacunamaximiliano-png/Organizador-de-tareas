"""SQLite storage. Times are stored as UTC ISO text."""

import sqlite3
from collections.abc import Iterator

from cryptography.fernet import Fernet

from app import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    team_id TEXT NOT NULL DEFAULT 'default',
    name TEXT NOT NULL,
    timezone TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS connections (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    provider TEXT NOT NULL,
    subject TEXT NOT NULL,          -- the user's permanent id at the provider
    refresh_token TEXT NOT NULL,    -- encrypted
    PRIMARY KEY (user_id, provider),
    UNIQUE (provider, subject)
);
CREATE TABLE IF NOT EXISTS shifts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    starts_at TEXT NOT NULL,
    ends_at TEXT NOT NULL
);
"""


def connect() -> sqlite3.Connection:
    db = sqlite3.connect(config.DATABASE, check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def create_tables() -> None:
    db = connect()
    db.executescript(SCHEMA)
    db.close()


def get_db() -> Iterator[sqlite3.Connection]:
    """One connection per request. Saves only if the request succeeded."""
    db = connect()
    try:
        yield db
        db.commit()
    finally:
        db.close()


def encrypt(text: str) -> str:
    return Fernet(config.TOKEN_KEY).encrypt(text.encode()).decode()


def decrypt(text: str) -> str:
    return Fernet(config.TOKEN_KEY).decrypt(text.encode()).decode()
