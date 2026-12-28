# CryptoVerse API

FastAPI backend for the CryptoVerse web app (`cryptoverse-web`). Python 3.11+. Storage is SQLite through the standard library. Dependencies: FastAPI, uvicorn, PyJWT.

## Run

```
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # set SECRET_KEY for anything beyond a quick local try
uvicorn app.main:create_app --factory --port 8000 --env-file .env
```

Docs for developers: http://localhost:8000/docs (disabled in production). Health check: `/health`.

Tests:

```
python -m unittest tests.test_core -v     # 29 tests, standard library only
pip install -r requirements-dev.txt
python -m unittest tests.test_http -v     # HTTP level, needs fastapi and httpx
```

## What is real and what is demo

Real: accounts (scrypt password hashes, signed tokens), wallets, orders, reserved funds, convert, deposits, watchlists, community posts, likes, polls, stream links, per-user data separation, rate limits, validation.

Demo (simulated, labelled in the web app): market prices, order book, news, forecasts and their metrics, sentiment, spam and bot rules, the assistant, seeded community posts and polls. Replace these modules with your real pipeline and keep the return shapes:

| Module | Replace with |
|---|---|
| `app/market.py` | live prices, 24h change, 30-point series, overview, news, order book |
| `app/forecast.py` | your trained models: median, 80% range, metrics from real backtests, model name and version |
| `app/sentiment.py` | your credibility-weighted sentiment per platform and your spam and bot detection |
| `app/assistant.py` | your model with read-only data tools. Never give it order or fund tools |
| `app/live.py` | platform checks for live status and viewer counts (YouTube, Facebook, Instagram, Telegram, X APIs) |

Production guard: with `APP_ENV=production` the API refuses to start without a strong `SECRET_KEY`, and refuses simulated market data unless `ALLOW_DEMO_DATA=true`. `DATA_SOURCE=live` is not implemented yet and stops at startup on purpose.

## Endpoints

Public: `GET /v1/markets/assets`, `/v1/markets/overview`, `/v1/news/top`, `/v1/trading/orderbook/{symbol}`, `POST /v1/auth/register`, `POST /v1/auth/login`.
Signed in (`Authorization: Bearer <token>`): `GET /v1/auth/me`, `/v1/forecast/{symbol}?horizon=4h|1d|7d`, `/v1/sentiment/{symbol}`, `/v1/portfolio`, `GET`/`PUT /v1/watchlist`, `/v1/trading/account`, `GET`/`POST /v1/trading/orders`, `DELETE /v1/trading/orders/{id}`, `POST /v1/wallet/deposit|transfer|convert`, `GET`/`POST /v1/community/posts`, `POST /v1/community/posts/{id}/like`, `GET /v1/community/polls`, `POST /v1/community/polls/{id}/vote`, `POST /v1/assistant/chat`, `GET`/`POST /v1/live/streams`, `DELETE /v1/live/streams/{id}`.

Errors always look like `{"detail": "plain text"}`. JSON field names are camelCase and match the web app types.

## Security notes

- Every private query is filtered by the user id from the token. Order numbers are per user. Tests check that users cannot read or change each other's orders and streams.
- SQL uses parameters only. Post text is stored as plain text and the web app never renders it as HTML.
- Sign-in: constant-time password check (also for unknown emails), generic error message, limit of 5 attempts per minute per email and visitor, and 30 per minute per visitor. Registration: 10 per minute per visitor. Assistant: 20 messages per minute per user. Posting: 5 per minute per user.
- The rate limiter lives in memory, so it works for one process only. With several workers or servers, use Redis or the reverse proxy.
- The visitor address comes from `X-Forwarded-For`. The web app forwards it. Start uvicorn with `--proxy-headers --forwarded-allow-ips=<web server address>` so the header is trusted only from that server.
- Paper money uses floats rounded to 8 decimals. A real-money system must use decimals or integer minor units, an audit log, and idempotency keys.
- Not included yet: email verification, password reset, token revocation (tokens last `TOKEN_TTL_HOURS`), HTTPS (use a reverse proxy), request size limits at the proxy, backups, migrations (the schema is created if missing).
