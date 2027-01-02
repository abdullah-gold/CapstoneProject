# CryptoVerse API

FastAPI backend for the CryptoVerse web app (`cryptoverse-web`). Python 3.11+.
Storage is PostgreSQL/TimescaleDB via `DATABASE_URL`, with SQLite as the
local/test fallback (`DATABASE_PATH`). Dependencies: FastAPI, uvicorn, PyJWT
and psycopg.

## Run

Quick local start (SQLite, created on first run):

```
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # set SECRET_KEY for anything beyond a quick local try
uvicorn app.main:create_app --factory --port 8000 --env-file .env
```

PostgreSQL/TimescaleDB start (optional `compose.yaml`, or use your own server):

```
# put POSTGRES_PASSWORD in .env (never commit secrets)
docker compose up -d
# in .env: DATABASE_URL=postgresql://cryptoverse:<password>@localhost:5432/cryptoverse
uvicorn app.main:create_app --factory --port 8000 --env-file .env
```

The app applies versioned SQL migrations from `backend/migrations/` on startup
(`schema_migrations` records applied versions). On PostgreSQL, the optional
`price_ticks` table is created normally and converted to a TimescaleDB
hypertable automatically when the `timescaledb` extension is available; plain
PostgreSQL works without the extension.

Docs for developers: http://localhost:8000/docs (disabled in production). Health
check: `/health` (includes `database` and `timescale` metadata). Tests:

```
python -m unittest tests.test_core -v        # standard library only
pip install -r requirements-dev.txt
python -m ruff check app tests               # lint (configuration in ruff.toml)
python -m unittest tests.test_http -v        # HTTP level, needs fastapi and httpx
python -m unittest tests.test_phase7 -v      # Phase 7 DB/WebSocket/auth/trading checks
python -m unittest tests.test_live_market -v # live Binance source (mocked network)
python -m unittest tests.test_frontend_contract -v # frontend live-client path/shape contract

# Optional PostgreSQL integration run against a disposable database whose name contains "test":
TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/cryptoverse_test \
  python -m unittest tests.test_phase7 -v
```

CI runs the backend lint plus the SQLite test suite, and a separate PostgreSQL
16 service job runs the Phase 7 database/app tests with `TEST_DATABASE_URL`.

The PostgreSQL tests reset the public schema of the test database before each
test, so they refuse any database whose name does not contain `test`.

## What is real and what is demo

Real: accounts (scrypt password hashes, signed tokens), wallets, orders,
reserved funds, convert, deposits, watchlists, community posts, likes, polls,
stream links, per-user data separation, rate limits, validation, PostgreSQL/
SQLite migrations and the WebSocket price transport. With `DATA_SOURCE=live`,
market assets, 24h changes, sparklines, order book, paper-trading prices and the
WebSocket quotes come from Binance's public REST API.

Demo (simulated, labelled in the web app and in WebSocket messages): market
prices/order book in the default `demo` mode, news, forecasts and their
metrics, sentiment, spam and bot rules, the assistant, seeded community posts
and polls. Replace these modules with your real pipeline and keep the return
shapes:

| Module | Replace with |
|---|---|
| `app/market.py` | demo facade; `app/live_market.py` already provides live Binance prices, order book and WebSocket prices |
| `app/forecast.py` | your trained models: median, 80% range, metrics from real backtests, model name and version |
| `app/sentiment.py` | your credibility-weighted sentiment per platform and your spam and bot detection |
| `app/assistant.py` | your model with read-only data tools. Never give it order or fund tools |
| `app/live.py` | platform checks for live status and viewer counts (YouTube, Facebook, Instagram, Telegram, X APIs) |

Production guard: with `APP_ENV=production` the API refuses to start without a strong `SECRET_KEY`, and refuses simulated market data unless `ALLOW_DEMO_DATA=true`.

### Live market data mode

Set `DATA_SOURCE=live` to use real Binance public spot data (no API key required;
`LIVE_MARKET_BASE_URL` is configurable for tests/proxies, with short in-memory
caching controlled by `LIVE_MARKET_CACHE_SECONDS` and request timeout
`LIVE_MARKET_TIMEOUT_SECONDS`). Live mode serves:

- `GET /v1/markets/assets` — real BTC, ETH, BNB, XRP, SOL, DOGE, ADA prices,
  24h changes and 30 hourly closes; USDT is the quote unit (price 1). Fictional
  demo tokens and stock/commodity placeholders are omitted rather than faked.
- `GET /v1/trading/orderbook/{symbol}` — real Binance spot depth (8 levels).
- `WS /v1/ws/prices` — messages labelled `"source": "live", "demo": false`.
- Paper-trading fills, portfolio valuation, convert and deposits use the fetched
  live prices.

Demo-only endpoints return `503` in live mode instead of mixing simulated values
with real prices: `/v1/markets/overview`, `/v1/news/top`, `/v1/forecast/{symbol}`,
`/v1/sentiment/{symbol}` and `/v1/assistant/chat`. If Binance is unreachable the
live market endpoints return `503`; there is no silent fallback to demo data.

## Endpoints

Public: `GET /v1/markets/assets`, `/v1/markets/overview`, `/v1/news/top`, `/v1/trading/orderbook/{symbol}`, `POST /v1/auth/register`, `POST /v1/auth/login`, `WS /v1/ws/prices`.

Signed in (`Authorization: Bearer <token>`): `GET /v1/auth/me`, `/v1/forecast/{symbol}?horizon=4h|1d|7d`, `/v1/sentiment/{symbol}`, `/v1/portfolio`, `GET`/`PUT /v1/watchlist`, `/v1/trading/account`, `GET`/`POST /v1/trading/orders`, `DELETE /v1/trading/orders/{id}`, `POST /v1/wallet/deposit|transfer|convert`, `GET`/`POST /v1/community/posts`, `POST /v1/community/posts/{id}/like`, `GET /v1/community/polls`, `POST /v1/community/polls/{id}/vote`, `POST /v1/assistant/chat`, `GET`/`POST /v1/live/streams`, `DELETE /v1/live/streams/{id}`.

Errors always look like `{"detail": "plain text"}`. JSON field names are camelCase and match the web app types.

### WebSocket prices

Connect to `/v1/ws/prices?symbols=BTC,ETH` (symbols optional; defaults to the
configured crypto assets; up to 50). The server accepts the connection, sends a
price snapshot immediately and then one update every
`WS_PRICE_INTERVAL_SECONDS` (default 5 seconds). Messages are JSON:

```json
{
  "type": "prices",
  "source": "demo",
  "demo": true,
  "updatedAt": "2027-01-02T05:00:00.000Z",
  "prices": [{"symbol": "BTC", "priceUsdt": 76056, "change24h": 0.58}]
}
```

The stream is public and read-only. `source`/`demo` always identify whether
prices come from the demo provider or the live Binance provider. Unknown or
invalid symbols return an `error` message and close with code `1008`. Clients
may send `{"type":"ping"}` (receives `pong`) or
`{"type":"subscribe","symbols":["SOL"]}` (receives a fresh snapshot for the new
selection). Demo mode returns static labelled prices and does not invent live
movements; `DATA_SOURCE=live` streams cached real Binance quotes and reports
upstream outages as error messages/503 without falling back to demo values.

## Phase 7 app-layer notes

- `app/db.py` keeps one SQL parameter style (`?` placeholders) and translates
  it for psycopg. Migrations live in `migrations/sqlite/001_init.sql` and
  `migrations/postgres/001_init.sql`; `migrations/postgres/002_timescale.sql`
  adds `price_ticks`.
- SQLite databases from earlier versions are upgraded in place (legacy
  `fee_bdt` column renamed to `fee_usdt`, poll ordering columns added).
- Auth, paper trading, orders, wallets, community and live-stream logic now
  run on both SQLite and PostgreSQL. Paper amounts are USDT with `feeUsdt` in
  responses, matching the frontend types. Writes that check balances lock the
  user row on PostgreSQL (`SELECT ... FOR UPDATE`) so concurrent orders cannot
  overspend.
- Tested locally against PostgreSQL 18 (database migrations, auth, paper
  trading, community, HTTP/WebSocket). Docker and the TimescaleDB extension
  are not installed in this environment, so the compose service and
  hypertable conversion were not exercised at runtime; `price_ticks` is
  created as a normal PostgreSQL table and the app runs without the extension.
- `compose.yaml` uses `timescale/timescaledb:latest-pg16`; pull/run it with
  Docker separately if you want to verify the TimescaleDB extension path.

## Security notes

- Every private query is filtered by the user id from the token. Order numbers are per user. Tests check that users cannot read or change each other's orders and streams.
- SQL uses parameters only. Post text is stored as plain text and the web app never renders it as HTML.
- Sign-in: constant-time password check (also for unknown emails), generic error message, limit of 5 attempts per minute per email and visitor, and 30 per minute per visitor. Registration: 10 per minute per visitor. Assistant: 20 messages per minute per user. Posting: 5 per minute per user.
- The rate limiter lives in memory, so it works for one process only. With several workers or servers, use Redis or the reverse proxy. Tracked keys are capped (including expired-key pruning and LRU eviction) so one-off login emails cannot grow memory without bound.
- The visitor address comes from `X-Forwarded-For`. The web app forwards it. Start uvicorn with `--proxy-headers --forwarded-allow-ips=<web server address>` so the header is trusted only from that server.
- Request bodies above `MAX_REQUEST_BODY_BYTES` (default 1,000,000) receive a JSON `413`, including chunked bodies without a `Content-Length`. Keep a matching limit at the reverse proxy as well.
- Every response sets `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy` for camera/microphone/geolocation, and `Cache-Control` (`no-store` except the explicit public GET cache paths).
- Settings reject non-finite numbers, invalid token lifetimes/body limits, malformed CORS origins, missing database targets and non-HTTP(S) live-market URLs before the app starts.
- Paper money uses floats rounded to 8 decimals. A real-money system must use decimals or integer minor units, an audit log, and idempotency keys.
- Database credentials belong in `.env` only (`DATABASE_URL` / `POSTGRES_PASSWORD`); never commit them. The app exposes only `/health` database type/extension metadata, not connection details.
- Not included yet: email verification, password reset, token revocation (tokens last `TOKEN_TTL_HOURS`), HTTPS (use a reverse proxy), backups, and TimescaleDB-specific retention/compression policies. Set proxy request limits too, especially for slow or very large uploads.
