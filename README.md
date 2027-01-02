# CryptoVerse

CryptoVerse is a cryptocurrency dashboard and research project with a Next.js frontend, a FastAPI app backend and an offline research pipeline.

## Project layout

- `frontend/` — Next.js and TypeScript web application.
- `backend/` — FastAPI app service (auth, paper trading, community, WebSocket prices) with PostgreSQL/TimescaleDB support and SQLite local/test fallback.
- `research/` — leakage-safe ML research pipeline (Binance/news/Reddit/X ingestion, features, walk-forward models, reports) and its read-only FastAPI layer. See `research/README.md`.

## Run the frontend

    cd frontend
    npm install
    cp .env.example .env.local
    npm run dev

## Run the backend

    cd backend
    python -m venv .venv
    source .venv/bin/activate
    pip install -r requirements.txt
    cp .env.example .env
    uvicorn app.main:create_app --factory --port 8000 --env-file .env

For live mode, set `NEXT_PUBLIC_DATA_MODE=live` and `NEXT_PUBLIC_API_BASE_URL=http://localhost:8000` in `frontend/.env.local`.

## Continuous integration

`.github/workflows/ci.yml` runs on push and pull request:

- research: `uv sync` with dev/ml/dl/api extras, then `make lint` and `make test`
  from `research/`.
- backend: ruff lint plus unit/HTTP/WebSocket tests against SQLite, then a
  separate PostgreSQL 16 service job that runs the Phase 7 database/migration
  tests with `TEST_DATABASE_URL`.
- frontend: Node 22, `npm ci`, ESLint, TypeScript typecheck and production
  build in demo mode. Playwright e2e remains available locally via
  `npm run test:e2e`.

See the READMEs in `frontend/` and `backend/` for more details.
