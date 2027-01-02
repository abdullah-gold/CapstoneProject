"""Paper trading: wallets, orders, order book, convert, portfolio. No real funds.

Amounts are floats rounded to 8 decimals, which is fine for paper money. A real-money system
must use decimal or integer minor units instead.
"""

import json
import math

from . import market
from .db import Connection, lock_user, tx
from .errors import ApiError
from .util import now_iso

FEE_RATE = 0.001  # 0.1%
MAX_DEPOSIT_USDT = 1_000_000
STARTING_USDT = 1_000_000.0
EPS = 1e-9
WALLETS = ("spot", "funding", "earn")


def fmt_usdt(v: float) -> str:
    return f"{v:,.0f} USDT" if v >= 1000 else f"{v:,.2f} USDT" if v >= 1 else f"{v:.6g} USDT"


def _r8(x: float) -> float:
    return round(x, 8)


def _balance(conn: Connection, uid: int, wallet: str, asset: str) -> float:
    row = conn.execute(
        "SELECT amount FROM wallets WHERE user_id=? AND wallet=? AND asset=?", (uid, wallet, asset)
    ).fetchone()
    return float(row["amount"]) if row else 0.0


def _add(conn: Connection, uid: int, wallet: str, asset: str, delta: float) -> None:
    if conn.is_postgres:
        insert_amount = "ROUND(CAST(? AS numeric), 8)::double precision"
        updated_amount = "ROUND(CAST(wallets.amount + excluded.amount AS numeric), 8)::double precision"
    else:
        insert_amount = "ROUND(?, 8)"
        updated_amount = "ROUND(wallets.amount + excluded.amount, 8)"
    conn.execute(
        f"INSERT INTO wallets(user_id, wallet, asset, amount) VALUES(?,?,?,{insert_amount}) "
        f"ON CONFLICT(user_id, wallet, asset) DO UPDATE SET amount = {updated_amount}",
        (uid, wallet, asset, delta),
    )


def _check_amount(x: float) -> None:
    if not math.isfinite(x) or x <= 0 or x > 1e9:
        raise ApiError(422, "Enter an amount greater than 0.")
    if abs(x * 1e8 - round(x * 1e8)) > 1e-6:
        raise ApiError(422, "Use at most 8 decimals.")


def _known(asset: str) -> bool:
    return asset == "USDT" or market.is_crypto(asset)


def _price(asset: str) -> float:
    if asset == "USDT":
        return 1.0
    a = market.asset_by_symbol(asset)
    return float(a["priceUsdt"]) if a else 0.0


def open_account(conn: Connection, uid: int) -> None:
    """Call inside a transaction (used by register)."""
    _add(conn, uid, "spot", "USDT", STARTING_USDT)


def order_cost(side: str, amount: float, price: float) -> tuple[float, float]:
    gross = amount * price
    fee = gross * FEE_RATE
    return fee, (gross + fee if side == "buy" else gross - fee)


def convert_quote(from_price: float, to_price: float, amount: float) -> tuple[float, float]:
    value = amount * from_price
    fee = value * FEE_RATE
    return fee, ((value - fee) / to_price if to_price > 0 else 0.0)


def account(conn: Connection, uid: int) -> dict:
    wallets: dict[str, list[dict]] = {w: [] for w in WALLETS}
    rows = conn.execute("SELECT wallet, asset, amount FROM wallets WHERE user_id=? AND amount > ?", (uid, EPS)).fetchall()
    for r in rows:
        wallets[r["wallet"]].append({"asset": r["asset"], "amount": r["amount"]})
    for w in WALLETS:
        wallets[w].sort(key=lambda h: (h["asset"] != "USDT", h["asset"]))
    return {"feeRate": FEE_RATE, "wallets": wallets}


def portfolio(conn: Connection, uid: int) -> dict:
    totals: dict[str, float] = {}
    for r in conn.execute("SELECT asset, SUM(amount) AS amt FROM wallets WHERE user_id=? GROUP BY asset", (uid,)):
        totals[r["asset"]] = float(r["amt"])
    # Money reserved by waiting orders still belongs to the user.
    for r in conn.execute(
        "SELECT reserve_asset AS asset, SUM(reserve_amount) AS amt FROM orders "
        "WHERE user_id=? AND status='open' AND reserve_asset IS NOT NULL GROUP BY reserve_asset",
        (uid,),
    ):
        totals[r["asset"]] = totals.get(r["asset"], 0.0) + float(r["amt"])

    balance = sum(amt * _price(asset) for asset, amt in totals.items())
    previous = 0.0
    for asset, amt in totals.items():
        a = market.asset_by_symbol(asset)
        previous += amt if asset == "USDT" or not a else amt * a["priceUsdt"] / (1 + a["change24h"] / 100)
    n = len(market.assets()[0]["spark"])
    series = []
    for t in range(n):
        total = 0.0
        for asset, amt in totals.items():
            a = market.asset_by_symbol(asset)
            total += amt if asset == "USDT" else (amt * a["spark"][t] if a else 0.0)
        series.append(total)
    return {
        "balanceUsdt": balance,
        "change24hPct": (balance / previous - 1) * 100 if previous > 0 else 0.0,
        "series": series,
    }


def _order_dict(r: dict) -> dict:
    d = {
        "id": f"ORD-{r['n']:04d}",
        "symbol": r["symbol"],
        "side": r["side"],
        "type": r["type"],
        "status": r["status"],
        "amount": r["amount"],
        "createdAt": r["created_at"],
    }
    for key, col in (("price", "price"), ("stopPrice", "stop_price"), ("filledPrice", "filled_price"), ("feeUsdt", "fee_usdt")):
        if r[col] is not None:
            d[key] = r[col]
    return d


def list_orders(conn: Connection, uid: int) -> list[dict]:
    rows = conn.execute("SELECT * FROM orders WHERE user_id=? ORDER BY n DESC LIMIT 50", (uid,)).fetchall()
    return [_order_dict(r) for r in rows]


def place_order(
    conn: Connection,
    uid: int,
    symbol: str,
    side: str,
    otype: str,
    amount: float,
    price: float | None = None,
    stop_price: float | None = None,
) -> dict:
    asset = market.asset_by_symbol(symbol)
    if not asset or asset["category"] != "crypto":
        raise ApiError(422, "This asset cannot be traded.")
    if side not in ("buy", "sell") or otype not in ("market", "limit", "stop_limit"):
        raise ApiError(422, "This order is not valid.")
    _check_amount(amount)
    if otype != "market" and not (price and price > 0 and math.isfinite(price)):
        raise ApiError(422, "Enter a price greater than 0.")
    if otype == "stop_limit" and not (stop_price and stop_price > 0 and math.isfinite(stop_price)):
        raise ApiError(422, "Enter a stop price greater than 0.")

    cur = float(asset["priceUsdt"])
    limit = price if price is not None else cur
    marketable = otype == "market"
    if otype == "limit":
        marketable = limit >= cur if side == "buy" else limit <= cur
    elif otype == "stop_limit":
        triggered = cur >= stop_price if side == "buy" else cur <= stop_price  # type: ignore[operator]
        marketable = triggered and (limit >= cur if side == "buy" else limit <= cur)

    with tx(conn):
        lock_user(conn, uid)
        n = conn.execute("SELECT COALESCE(MAX(n), 0) + 1 AS n FROM orders WHERE user_id=?", (uid,)).fetchone()["n"]
        created = now_iso()
        if marketable:
            fee, total = order_cost(side, amount, cur)
            if side == "buy":
                if _balance(conn, uid, "spot", "USDT") + EPS < total:
                    raise ApiError(422, f"Not enough USDT. This order needs {fmt_usdt(total)}.")
                _add(conn, uid, "spot", "USDT", -total)
                _add(conn, uid, "spot", symbol, amount)
            else:
                if _balance(conn, uid, "spot", symbol) + EPS < amount:
                    raise ApiError(422, f"Not enough {symbol}.")
                _add(conn, uid, "spot", symbol, -amount)
                _add(conn, uid, "spot", "USDT", total)
            conn.execute(
                "INSERT INTO orders(user_id,n,symbol,side,type,status,amount,price,stop_price,filled_price,fee_usdt,created_at) "
                "VALUES(?,?,?,?,?,'filled',?,?,?,?,?,?)",
                (uid, n, symbol, side, otype, amount, None if otype == "market" else limit, stop_price, cur, fee, created),
            )
        else:
            if side == "buy":
                r_asset, r_amount = "USDT", _r8(amount * limit * (1 + FEE_RATE))
            else:
                r_asset, r_amount = symbol, amount
            if _balance(conn, uid, "spot", r_asset) + EPS < r_amount:
                raise ApiError(
                    422,
                    f"Not enough USDT. This order needs {fmt_usdt(r_amount)}." if r_asset == "USDT" else f"Not enough {r_asset}.",
                )
            _add(conn, uid, "spot", r_asset, -r_amount)
            conn.execute(
                "INSERT INTO orders(user_id,n,symbol,side,type,status,amount,price,stop_price,reserve_asset,reserve_amount,created_at) "
                "VALUES(?,?,?,?,?,'open',?,?,?,?,?,?)",
                (uid, n, symbol, side, otype, amount, limit, stop_price, r_asset, r_amount, created),
            )
    return _order_dict(conn.execute("SELECT * FROM orders WHERE user_id=? AND n=?", (uid, n)).fetchone())


def cancel_order(conn: Connection, uid: int, n: int) -> dict:
    with tx(conn):
        lock_user(conn, uid)
        row = conn.execute("SELECT * FROM orders WHERE user_id=? AND n=?", (uid, n)).fetchone()
        if not row or row["status"] != "open":
            raise ApiError(404, "This order cannot be cancelled.")
        if row["reserve_asset"]:
            _add(conn, uid, "spot", row["reserve_asset"], row["reserve_amount"])
        conn.execute(
            "UPDATE orders SET status='cancelled', reserve_asset=NULL, reserve_amount=NULL WHERE user_id=? AND n=?",
            (uid, n),
        )
    return _order_dict(conn.execute("SELECT * FROM orders WHERE user_id=? AND n=?", (uid, n)).fetchone())


def deposit(conn: Connection, uid: int, amount: float) -> dict:
    _check_amount(amount)
    if amount > MAX_DEPOSIT_USDT:
        raise ApiError(422, f"Paper deposits are limited to {fmt_usdt(MAX_DEPOSIT_USDT)} each.")
    with tx(conn):
        lock_user(conn, uid)
        _add(conn, uid, "funding", "USDT", amount)
    return account(conn, uid)


def transfer(conn: Connection, uid: int, asset: str, amount: float, src: str, dst: str) -> dict:
    if src not in WALLETS or dst not in WALLETS or src == dst:
        raise ApiError(422, "Choose two different wallets.")
    if not _known(asset):
        raise ApiError(422, "Unknown asset.")
    _check_amount(amount)
    with tx(conn):
        lock_user(conn, uid)
        if _balance(conn, uid, src, asset) + EPS < amount:
            raise ApiError(422, f"Not enough {asset} in your {src} wallet.")
        _add(conn, uid, src, asset, -amount)
        _add(conn, uid, dst, asset, amount)
    return account(conn, uid)


def convert(conn: Connection, uid: int, src: str, dst: str, amount: float) -> dict:
    if src == dst:
        raise ApiError(422, "Choose two different assets.")
    if not (_known(src) and _known(dst)) or not (_price(src) > 0 and _price(dst) > 0):
        raise ApiError(422, "This pair cannot be converted.")
    _check_amount(amount)
    fee, received = convert_quote(_price(src), _price(dst), amount)
    with tx(conn):
        lock_user(conn, uid)
        if _balance(conn, uid, "spot", src) + EPS < amount:
            raise ApiError(422, f"Not enough {src} in your spot wallet.")
        _add(conn, uid, "spot", src, -amount)
        _add(conn, uid, "spot", dst, received)
    return {"received": received, "feeUsdt": fee}


def get_watchlist(conn: Connection, uid: int) -> list[str]:
    row = conn.execute("SELECT symbols FROM watchlists WHERE user_id=?", (uid,)).fetchone()
    return json.loads(row["symbols"]) if row else []


def set_watchlist(conn: Connection, uid: int, symbols: list[str]) -> list[str]:
    clean: list[str] = []
    for s in symbols:
        if not market.asset_by_symbol(s):
            raise ApiError(422, f"Unknown asset {s}.")
        if s not in clean:
            clean.append(s)
    if len(clean) > 20:
        raise ApiError(422, "A watchlist can hold up to 20 coins.")
    with tx(conn):
        lock_user(conn, uid)
        conn.execute(
            "INSERT INTO watchlists(user_id, symbols) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET symbols=excluded.symbols",
            (uid, json.dumps(clean)),
        )
    return clean
