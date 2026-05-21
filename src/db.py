"""Minimal DB setup — SQLite with raw SQL, no ORM bulk."""

from __future__ import annotations

import aiosqlite
import os

DB_PATH = os.getenv("DATABASE_PATH", "inventory.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    telegram_id INTEGER UNIQUE NOT NULL,
    low_stock_threshold INTEGER DEFAULT 2,
    weekly_budget REAL DEFAULT 350.0,
    currency TEXT DEFAULT 'EUR',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    name TEXT NOT NULL,
    category TEXT,
    location TEXT,
    quantity REAL DEFAULT 0,
    unit TEXT DEFAULT 'pcs',
    expiry_date TEXT,
    price_paid REAL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS item_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    action TEXT NOT NULL,
    quantity_change REAL DEFAULT 0,
    reason TEXT,
    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""


async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.executescript(SCHEMA)
        await db.commit()


def get_db():
    """Return an aiosqlite connection context manager. Use as: async with get_db() as db:"""
    conn = aiosqlite.connect(DB_PATH)
    # Wrap to set row_factory after connect
    return _DBContext(conn)


class _DBContext:
    def __init__(self, conn):
        self._conn = conn
        self._db = None

    async def __aenter__(self):
        self._db = await self._conn
        self._db.row_factory = aiosqlite.Row
        return self._db

    async def __aexit__(self, *exc):
        if self._db:
            await self._db.close()
