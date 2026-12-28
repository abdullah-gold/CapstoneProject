# CryptoVerse

CryptoVerse is a cryptocurrency dashboard project with a Next.js frontend and a FastAPI backend.

## Project layout

- `frontend/` — Next.js and TypeScript web application.
- `backend/` — FastAPI service, SQLite data layer, and backend tests.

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

See the READMEs in `frontend/` and `backend/` for more details.
