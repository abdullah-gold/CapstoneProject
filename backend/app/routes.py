import re
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from . import accounts, assistant, community, forecast, live, market, sentiment, tokens, trading
from .db import Connection, connect
from .errors import ApiError

router = APIRouter(prefix="/v1")

Symbol = Annotated[str, StringConstraints(pattern=r"^[A-Z0-9]{1,10}$")]
SymbolPath = Annotated[str, Path(min_length=1, max_length=12)]
WalletId = Literal["spot", "funding", "earn"]
SIGN_IN = "Please sign in again."


# ---------- dependencies ----------
def get_conn(request: Request):
    conn = connect(request.app.state.settings.database_target)
    try:
        yield conn
    finally:
        conn.close()


Conn = Annotated[Connection, Depends(get_conn)]


def current_user(request: Request, conn: Conn, authorization: Annotated[str | None, Header()] = None) -> dict:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise ApiError(401, SIGN_IN)
    uid = tokens.decode_token(authorization[7:].strip(), request.app.state.settings.secret_key)
    user = accounts.get_user(conn, uid) if uid else None
    if not user:
        raise ApiError(401, SIGN_IN)
    return user


User = Annotated[dict, Depends(current_user)]


def _ip(request: Request) -> str:
    # Behind a reverse proxy, run uvicorn with --proxy-headers and --forwarded-allow-ips.
    return request.client.host if request.client else "unknown"


def _limit(request: Request, key: str, limit: int, window: float = 60.0) -> None:
    if not request.app.state.limiter.allow(key, limit, window):
        raise ApiError(429, "Too many attempts. Please wait a minute and try again.")


def _demo_only(request: Request, feature: str) -> None:
    if request.app.state.settings.data_source != "demo":
        raise ApiError(503, f"{feature} is not available for the live data source yet.")


# ---------- request bodies ----------
class RegisterIn(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=128)


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class WatchlistIn(BaseModel):
    symbols: list[Symbol] = Field(max_length=20)


class OrderIn(BaseModel):
    symbol: Symbol
    side: Literal["buy", "sell"]
    type: Literal["limit", "market", "stop_limit"]
    amount: float = Field(gt=0, le=1e9)
    price: float | None = Field(default=None, gt=0, le=1e12)
    stopPrice: float | None = Field(default=None, gt=0, le=1e12)


class DepositIn(BaseModel):
    amountUsdt: float = Field(gt=0, le=1e9)


class TransferIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    asset: Symbol
    amount: float = Field(gt=0, le=1e9)
    from_: WalletId = Field(alias="from")
    to: WalletId


class ConvertIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    from_: Symbol = Field(alias="from")
    to: Symbol
    amount: float = Field(gt=0, le=1e9)


class PostIn(BaseModel):
    body: str = Field(min_length=1, max_length=2000)
    coin: Symbol | None = None


class VoteIn(BaseModel):
    optionId: str = Field(min_length=1, max_length=40)


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class ChatIn(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=20)
    mode: Literal["strategy", "risk", "sentiment"]


class StreamIn(BaseModel):
    url: str = Field(min_length=1, max_length=2048)
    title: str | None = Field(default=None, max_length=200)


# ---------- auth ----------
def _auth_response(request: Request, user: dict) -> dict:
    s = request.app.state.settings
    return {
        "access_token": tokens.create_token(user["id"], s.secret_key, s.token_ttl_hours),
        "user": {"name": user["name"], "email": user["email"]},
    }


@router.post("/auth/register")
def register(body: RegisterIn, request: Request, conn: Conn):
    _limit(request, f"reg:{_ip(request)}", 10)
    return _auth_response(request, accounts.register(conn, body.name, body.email, body.password))


@router.post("/auth/login")
def login(body: LoginIn, request: Request, conn: Conn):
    _limit(request, f"login-ip:{_ip(request)}", 30)
    _limit(request, f"login:{_ip(request)}:{body.email.strip().lower()}", 5)
    return _auth_response(request, accounts.login(conn, body.email, body.password))


@router.get("/auth/me")
def me(user: User):
    return {"name": user["name"], "email": user["email"]}


# ---------- public market data ----------
@router.get("/markets/assets")
def assets():
    return market.assets()


@router.get("/markets/overview")
def overview(request: Request):
    _demo_only(request, "Market overview")
    return market.overview()


@router.get("/news/top")
def news_top(request: Request):
    _demo_only(request, "News")
    return market.stories()


@router.get("/trading/orderbook/{symbol}")
def orderbook(symbol: SymbolPath):
    book = market.order_book(symbol.upper())
    if not book:
        raise ApiError(404, "Unknown asset.")
    return book


# ---------- signed in: research ----------
@router.get("/forecast/{symbol}")
def get_forecast(
    symbol: SymbolPath,
    request: Request,
    user: User,
    horizon: Annotated[str, Query(max_length=3)] = "1d",
):
    _demo_only(request, "Forecast")
    return forecast.forecast(symbol.upper(), horizon)


@router.get("/sentiment/{symbol}")
def get_sentiment(symbol: SymbolPath, request: Request, user: User):
    _demo_only(request, "Sentiment")
    return sentiment.summary(symbol.upper())


@router.get("/portfolio")
def get_portfolio(user: User, conn: Conn):
    return trading.portfolio(conn, user["id"])


@router.get("/watchlist")
def get_watchlist(user: User, conn: Conn):
    return {"symbols": trading.get_watchlist(conn, user["id"])}


@router.put("/watchlist")
def put_watchlist(body: WatchlistIn, user: User, conn: Conn):
    return {"symbols": trading.set_watchlist(conn, user["id"], list(body.symbols))}


# ---------- signed in: trading and wallet ----------
@router.get("/trading/account")
def get_account(user: User, conn: Conn):
    return trading.account(conn, user["id"])


@router.get("/trading/orders")
def get_orders(user: User, conn: Conn):
    return trading.list_orders(conn, user["id"])


@router.post("/trading/orders")
def post_order(body: OrderIn, user: User, conn: Conn):
    return trading.place_order(conn, user["id"], body.symbol, body.side, body.type, body.amount, body.price, body.stopPrice)


@router.delete("/trading/orders/{order_id}")
def delete_order(order_id: Annotated[str, Path(max_length=20)], user: User, conn: Conn):
    m = re.fullmatch(r"ORD-(\d{1,9})", order_id)
    if not m:
        raise ApiError(404, "This order cannot be cancelled.")
    return trading.cancel_order(conn, user["id"], int(m.group(1)))


@router.post("/wallet/deposit")
def post_deposit(body: DepositIn, user: User, conn: Conn):
    return trading.deposit(conn, user["id"], body.amountUsdt)


@router.post("/wallet/transfer")
def post_transfer(body: TransferIn, user: User, conn: Conn):
    return trading.transfer(conn, user["id"], body.asset, body.amount, body.from_, body.to)


@router.post("/wallet/convert")
def post_convert(body: ConvertIn, user: User, conn: Conn):
    return trading.convert(conn, user["id"], body.from_, body.to, body.amount)


# ---------- signed in: community ----------
@router.get("/community/posts")
def get_posts(user: User, conn: Conn):
    return community.feed(conn, user["id"])


@router.post("/community/posts")
def post_post(body: PostIn, user: User, conn: Conn):
    return community.create_post(conn, user["id"], user["name"], body.body, body.coin)


@router.post("/community/posts/{post_id}/like")
def post_like(post_id: Annotated[str, Path(max_length=20)], user: User, conn: Conn):
    return community.toggle_like(conn, user["id"], post_id)


@router.get("/community/polls")
def get_polls(user: User, conn: Conn):
    return community.polls(conn, user["id"])


@router.post("/community/polls/{poll_id}/vote")
def post_vote(poll_id: Annotated[str, Path(max_length=40)], body: VoteIn, user: User, conn: Conn):
    return community.vote(conn, user["id"], poll_id, body.optionId)


# ---------- signed in: assistant and live ----------
@router.post("/assistant/chat")
def post_chat(body: ChatIn, request: Request, user: User):
    _limit(request, f"chat:{user['id']}", 20)
    _demo_only(request, "Assistant")
    return assistant.chat([m.model_dump() for m in body.messages], body.mode)


@router.get("/live/streams")
def get_streams(user: User, conn: Conn):
    return live.list_streams(conn, user["id"])


@router.post("/live/streams")
def post_stream(body: StreamIn, user: User, conn: Conn):
    return live.add_stream(conn, user["id"], body.url, body.title)


@router.delete("/live/streams/{stream_id}")
def delete_stream(stream_id: Annotated[str, Path(max_length=20)], user: User, conn: Conn):
    return live.remove_stream(conn, user["id"], stream_id)
