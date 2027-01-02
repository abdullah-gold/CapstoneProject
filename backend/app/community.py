import re

from . import market, sentiment
from .db import Connection, IntegrityError, tx
from .errors import ApiError
from .util import minutes_ago_iso, now_iso

MAX_POST = 500
POSTS_PER_MINUTE = 5
_TIER_LABEL = {1: "Exchange", 2: "Analyst", 3: "Community"}


def _post(r: dict, uid: int) -> dict:
    d = {
        "id": f"p{r['id']}",
        "handle": r["handle"],
        "tier": r["tier"],
        "isBot": bool(r["is_bot"]),
        "body": r["body"],
        "sentiment": r["sentiment"],
        "flagged": bool(r["flagged"]),
        "likes": r["base_likes"] + r["likes_n"],
        "likedByMe": bool(r["liked"]),
        "mine": r["user_id"] == uid,
        "createdAt": r["created_at"],
    }
    if r["coin"]:
        d["coin"] = r["coin"]
    return d


_SELECT = (
    "SELECT p.*, (SELECT COUNT(*) FROM post_likes l WHERE l.post_id = p.id) AS likes_n, "
    "EXISTS(SELECT 1 FROM post_likes l WHERE l.post_id = p.id AND l.user_id = ?) AS liked FROM posts p "
)


def feed(conn: Connection, uid: int) -> list[dict]:
    rows = conn.execute(_SELECT + "ORDER BY p.created_at DESC, p.id DESC LIMIT 200", (uid,)).fetchall()
    return [_post(r, uid) for r in rows]


def _post_id(post_id: str) -> int:
    m = re.fullmatch(r"p(\d{1,12})", post_id)
    if not m:
        raise ApiError(404, "This post no longer exists.")
    return int(m.group(1))


def create_post(conn: Connection, uid: int, name: str, body: str, coin: str | None) -> dict:
    text = body.strip()
    if not 1 <= len(text) <= MAX_POST:
        raise ApiError(422, f"Write a message between 1 and {MAX_POST} characters.")
    if coin and not market.is_crypto(coin):
        raise ApiError(422, "Unknown coin.")
    recent = conn.execute(
        "SELECT COUNT(*) AS c FROM posts WHERE user_id=? AND created_at > ?", (uid, minutes_ago_iso(1))
    ).fetchone()["c"]
    if recent >= POSTS_PER_MINUTE:
        raise ApiError(429, "You are posting too fast. Please wait a minute.")
    handle = "@" + (re.sub(r"[^a-z0-9]+", "", name.lower()) or "member")
    senti, flagged = sentiment.classify(text)
    with tx(conn):
        created = conn.execute(
            "INSERT INTO posts(user_id, handle, tier, is_bot, body, coin, sentiment, flagged, base_likes, created_at) "
            "VALUES(?,?,3,0,?,?,?,?,0,?) RETURNING id",
            (uid, handle, text, coin or None, senti, int(flagged), now_iso()),
        ).fetchone()
        pid = int(created["id"])
    row = conn.execute(_SELECT + "WHERE p.id = ?", (uid, pid)).fetchone()
    return _post(row, uid)


def toggle_like(conn: Connection, uid: int, post_id: str) -> dict:
    pid = _post_id(post_id)
    with tx(conn):
        if not conn.execute("SELECT 1 FROM posts WHERE id=?", (pid,)).fetchone():
            raise ApiError(404, "This post no longer exists.")
        if conn.execute("SELECT 1 FROM post_likes WHERE post_id=? AND user_id=?", (pid, uid)).fetchone():
            conn.execute("DELETE FROM post_likes WHERE post_id=? AND user_id=?", (pid, uid))
        else:
            conn.execute("INSERT INTO post_likes(post_id, user_id) VALUES(?,?)", (pid, uid))
    return _post(conn.execute(_SELECT + "WHERE p.id = ?", (uid, pid)).fetchone(), uid)


def _poll(conn: Connection, poll_id: str, uid: int) -> dict:
    p = conn.execute("SELECT * FROM polls WHERE id=?", (poll_id,)).fetchone()
    options = conn.execute(
        "SELECT id, label, votes FROM poll_options WHERE poll_id=? ORDER BY position, id", (poll_id,)
    ).fetchall()
    mine = conn.execute("SELECT option_id FROM poll_votes WHERE poll_id=? AND user_id=?", (poll_id, uid)).fetchone()
    d = {
        "id": p["id"],
        "question": p["question"],
        "options": [{"id": o["id"], "label": o["label"], "votes": o["votes"]} for o in options],
    }
    if mine:
        d["myVote"] = mine["option_id"]
    return d


def polls(conn: Connection, uid: int) -> list[dict]:
    return [
        _poll(conn, r["id"], uid)
        for r in conn.execute("SELECT id FROM polls ORDER BY position, id").fetchall()
    ]


def vote(conn: Connection, uid: int, poll_id: str, option_id: str) -> dict:
    with tx(conn):
        if not conn.execute("SELECT 1 FROM poll_options WHERE poll_id=? AND id=?", (poll_id, option_id)).fetchone():
            raise ApiError(404, "This poll option does not exist.")
        try:
            conn.execute("INSERT INTO poll_votes(poll_id, user_id, option_id) VALUES(?,?,?)", (poll_id, uid, option_id))
        except IntegrityError:
            raise ApiError(409, "You already voted in this poll.") from None
        conn.execute("UPDATE poll_options SET votes = votes + 1 WHERE poll_id=? AND id=?", (poll_id, option_id))
    return _poll(conn, poll_id, uid)


def seed(conn: Connection) -> None:
    """Sample posts and polls for demos. Not for production."""
    with tx(conn):
        if not conn.execute("SELECT 1 FROM posts LIMIT 1").fetchone():
            rows = [
                ("@ExchangeReports", 1, 1, "Weekly exchange report: spot volume on SOL rose while BTC inflows stayed flat.", "SOL", "positive", 0, 3, 60),
                ("@MacroAnalystDesk", 2, 0, "ETH looks range-bound this week. Watching funding rates before changing the view.", "ETH", "neutral", 0, 1, 120),
                ("@coin_notes", 3, 0, "Bullish on BTC after the latest dip, but I will wait for confirmation.", "BTC", "positive", 0, 5, 45),
                ("@moon_signals_99", 3, 0, "Guaranteed 100x returns, message me now!!!", None, "positive", 1, 0, 20),
                ("@NewListingsBot", 1, 1, "New listing NOVA draws heavy early trading volume.", "NOVA", "positive", 0, 2, 30),
            ]
            for handle, tier, bot, body, coin, senti, flagged, likes, mins in rows:
                conn.execute(
                    "INSERT INTO posts(user_id, handle, tier, is_bot, body, coin, sentiment, flagged, base_likes, created_at) "
                    "VALUES(NULL,?,?,?,?,?,?,?,?,?)",
                    (handle, tier, bot, body, coin, senti, flagged, likes, minutes_ago_iso(mins)),
                )
        if not conn.execute("SELECT 1 FROM polls LIMIT 1").fetchone():
            data = {
                "poll1": ("Where will Bitcoin close this week?", [("up", "Higher", 12), ("down", "Lower", 7), ("flat", "About the same", 5)]),
                "poll2": ("What should we cover next?", [("sent", "Reading sentiment", 9), ("stable", "Stablecoins", 6), ("wallet", "Wallet safety", 11)]),
            }
            for poll_pos, (pid, (question, options)) in enumerate(data.items(), start=1):
                conn.execute(
                    "INSERT INTO polls(id, question, position) VALUES(?,?,?)",
                    (pid, question, poll_pos),
                )
                for option_pos, (oid, label, votes) in enumerate(options, start=1):
                    conn.execute(
                        "INSERT INTO poll_options(poll_id, id, label, votes, position) VALUES(?,?,?,?,?)",
                        (pid, oid, label, votes, option_pos),
                    )
