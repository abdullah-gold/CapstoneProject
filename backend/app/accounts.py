import re
import sqlite3

from . import trading
from .db import tx
from .errors import ApiError
from .passwords import DUMMY_HASH, hash_password, verify_password
from .util import now_iso

_EMAIL = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


def _public(row: sqlite3.Row) -> dict:
    return {"id": row["id"], "name": row["name"], "email": row["email"]}


def register(conn: sqlite3.Connection, name: str, email: str, password: str) -> dict:
    name, email = name.strip(), email.strip()
    if not 2 <= len(name) <= 60:
        raise ApiError(422, "Enter your name (2 to 60 characters).")
    if len(email) > 254 or not _EMAIL.match(email):
        raise ApiError(422, "Enter a valid email address.")
    if not 8 <= len(password) <= 128:
        raise ApiError(422, "Use a password of 8 to 128 characters.")
    pw = hash_password(password)  # slow on purpose, done before the write transaction
    try:
        with tx(conn):
            cur = conn.execute(
                "INSERT INTO users(email, name, password_hash, created_at) VALUES(?,?,?,?)",
                (email, name, pw, now_iso()),
            )
            user_id = int(cur.lastrowid or 0)
            trading.open_account(conn, user_id)
    except sqlite3.IntegrityError:
        raise ApiError(409, "An account with this email already exists.") from None
    return {"id": user_id, "name": name, "email": email}


def login(conn: sqlite3.Connection, email: str, password: str) -> dict:
    row = conn.execute("SELECT * FROM users WHERE email = ?", (email.strip(),)).fetchone()
    ok = verify_password(password, row["password_hash"] if row else DUMMY_HASH)
    if not row or not ok:
        raise ApiError(401, "Email or password is incorrect.")
    return _public(row)


def get_user(conn: sqlite3.Connection, user_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return _public(row) if row else None
