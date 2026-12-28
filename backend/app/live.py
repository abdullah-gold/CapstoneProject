import re
import sqlite3
from urllib.parse import urlsplit

from .db import tx
from .errors import ApiError
from .util import now_iso

MAX_STREAMS = 20
_HOSTS = [
    ("youtube.com", "YouTube"), ("youtu.be", "YouTube"), ("facebook.com", "Facebook"), ("fb.watch", "Facebook"),
    ("instagram.com", "Instagram"), ("t.me", "Telegram"), ("telegram.me", "Telegram"), ("x.com", "X"), ("twitter.com", "X"),
]
BAD_URL = "Use an https link from YouTube, Facebook, Instagram, Telegram or X."


def parse_stream_url(raw: str) -> tuple[str, str] | None:
    """(platform, normalized url) for https links on known platforms, otherwise None."""
    try:
        u = urlsplit(raw.strip())
        host = (u.hostname or "").lower()
    except ValueError:
        return None
    if u.scheme != "https" or u.username or u.password or not host:
        return None
    for domain, platform in _HOSTS:
        if host == domain or host.endswith("." + domain):
            return platform, u.geturl()
    return None


def _stream(r: sqlite3.Row) -> dict:
    # Live status and viewer counts must come from the platform APIs. Until that is built,
    # status is unknown (null) and no viewer count is sent.
    return {"id": f"s{r['id']}", "platform": r["platform"], "title": r["title"], "url": r["url"], "live": None, "mine": True}


def list_streams(conn: sqlite3.Connection, uid: int) -> list[dict]:
    return [_stream(r) for r in conn.execute("SELECT * FROM streams WHERE user_id=? ORDER BY id DESC", (uid,))]


def add_stream(conn: sqlite3.Connection, uid: int, url: str, title: str | None) -> dict:
    parsed = parse_stream_url(url)
    if not parsed:
        raise ApiError(422, BAD_URL)
    platform, clean = parsed
    with tx(conn):
        if conn.execute("SELECT COUNT(*) AS c FROM streams WHERE user_id=?", (uid,)).fetchone()["c"] >= MAX_STREAMS:
            raise ApiError(422, f"You can keep up to {MAX_STREAMS} stream links.")
        cur = conn.execute(
            "INSERT INTO streams(user_id, platform, title, url, created_at) VALUES(?,?,?,?,?)",
            (uid, platform, (title or "").strip()[:80] or f"{platform} stream", clean, now_iso()),
        )
        sid = cur.lastrowid
    return _stream(conn.execute("SELECT * FROM streams WHERE id=?", (sid,)).fetchone())


def remove_stream(conn: sqlite3.Connection, uid: int, stream_id: str) -> dict:
    m = re.fullmatch(r"s(\d{1,12})", stream_id)
    if not m:
        raise ApiError(404, "This stream link does not exist.")
    with tx(conn):
        cur = conn.execute("DELETE FROM streams WHERE id=? AND user_id=?", (int(m.group(1)), uid))
        if cur.rowcount == 0:
            raise ApiError(404, "This stream link does not exist.")
    return {"id": stream_id}
