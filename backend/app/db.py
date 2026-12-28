import sqlite3
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT NOT NULL UNIQUE COLLATE NOCASE,
  name TEXT NOT NULL,
  password_hash TEXT NOT NULL,
  created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS wallets(
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  wallet TEXT NOT NULL, asset TEXT NOT NULL, amount REAL NOT NULL DEFAULT 0,
  PRIMARY KEY(user_id, wallet, asset));
CREATE TABLE IF NOT EXISTS orders(
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  n INTEGER NOT NULL, symbol TEXT NOT NULL, side TEXT NOT NULL, type TEXT NOT NULL, status TEXT NOT NULL,
  amount REAL NOT NULL, price REAL, stop_price REAL, filled_price REAL, fee_usdt REAL,
  reserve_asset TEXT, reserve_amount REAL, created_at TEXT NOT NULL,
  PRIMARY KEY(user_id, n));
CREATE TABLE IF NOT EXISTS watchlists(
  user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, symbols TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS posts(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
  handle TEXT NOT NULL, tier INTEGER NOT NULL, is_bot INTEGER NOT NULL, body TEXT NOT NULL, coin TEXT,
  sentiment TEXT NOT NULL, flagged INTEGER NOT NULL, base_likes INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_posts_created ON posts(created_at);
CREATE TABLE IF NOT EXISTS post_likes(
  post_id INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  PRIMARY KEY(post_id, user_id));
CREATE TABLE IF NOT EXISTS polls(id TEXT PRIMARY KEY, question TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS poll_options(
  poll_id TEXT NOT NULL REFERENCES polls(id) ON DELETE CASCADE,
  id TEXT NOT NULL, label TEXT NOT NULL, votes INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY(poll_id, id));
CREATE TABLE IF NOT EXISTS poll_votes(
  poll_id TEXT NOT NULL REFERENCES polls(id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  option_id TEXT NOT NULL,
  PRIMARY KEY(poll_id, user_id));
CREATE TABLE IF NOT EXISTS streams(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  platform TEXT NOT NULL, title TEXT NOT NULL, url TEXT NOT NULL, created_at TEXT NOT NULL);
"""


def connect(path: str) -> sqlite3.Connection:
    # isolation_level=None: autocommit, transactions are explicit through tx().
    conn = sqlite3.connect(path, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    if path != ":memory:":
        conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init(path: str) -> None:
    conn = connect(path)
    try:
        conn.executescript(SCHEMA)
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(orders)")}
        if "fee_bdt" in columns and "fee_usdt" not in columns:
            conn.execute("ALTER TABLE orders RENAME COLUMN fee_bdt TO fee_usdt")
    finally:
        conn.close()


@contextmanager
def tx(conn: sqlite3.Connection):
    """One write transaction. Rolls back on any error, including ApiError."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")
