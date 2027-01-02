# CryptoVerse web

Next.js (App Router) + TypeScript + Tailwind CSS v4. Frontend only. The backend (FastAPI) is a separate project.

## Run

```
npm install
cp .env.example .env.local
npm run dev        # http://localhost:3000
npm run typecheck
npm run lint
npm run build
npx playwright install chromium
npm run test:e2e
```

CI (`.github/workflows/ci.yml`) runs `npm ci`, `npm run lint`,
`npm run typecheck` and `npm run build` on Node 22 in demo mode. Playwright e2e
(`npm run test:e2e`) remains available locally and builds/serves its own
production app.

## Rules

- No simulated numbers in live mode. Demo data always carries the "Demo data" badge (`NEXT_PUBLIC_DATA_MODE`).
- Design tokens live in `src/app/globals.css`. No hardcoded colors in components.
- User text is rendered by React (no `dangerouslySetInnerHTML`).
- Every async view needs loading, empty and error states.

## Phases

F1 setup (done) · F2 public Home and Markets (done) · F3 extra public pages (done) · F4 auth and route guard (done) · F5 Dashboard and Coin forecast (done) · F6 Trade and Wallet (done) · F7a Community feed and polls (done) · F7b Assistant and Live (done) · F8 quality pass (done: lint, a11y tests, lazy charts, security headers) · B1 backend (done, see cryptoverse-api).

shadcn/ui: components are added on demand (`npx shadcn@latest init`) from F2 onward. `ui/button.tsx` is already shadcn-style.

## Data layer

`src/lib/data` defines `MarketDataProvider`. `demo.ts` is deterministic simulated data. `live.ts` calls the FastAPI service; its paths (`/v1/markets/assets`, `/v1/markets/overview`, `/v1/news/top`) are a proposal for backend phase B1. Pages only call `getProvider()` and handle `status: "error"` with a visible state.

## Auth (F4)

- Forms use Server Actions (`src/lib/auth/actions.ts`). The session is an httpOnly, SameSite=Lax cookie (`cv_session`, `Secure` in production).
- `src/proxy.ts` does the early redirect (`/login?next=...`). `getSession()` is the real check. Call it in every protected page and data fetch.
- `next` is validated by `safeNext()` (same-site paths only).
- Demo mode: any email works, nothing is stored, the token is unsigned. It is never used in live mode.
- Live mode expects `POST /v1/auth/register`, `POST /v1/auth/login` (return `{ access_token, user }`) and `GET /v1/auth/me` (Bearer token). Password hashing, rate limiting and lockout belong to the backend.
- Every page reads the session cookie for the header, so pages render dynamically. If caching matters later, move the signed-in header part to the client.

## Forecast, sentiment, watchlist (F5)

- Signed-in users see the forecast chart (actual, median, 80% range), metric tiles, sentiment and a watchlist toggle on `/price/[symbol]`. Signed-out users see locked panels. The horizon is the `?h=4h|1d|7d` search param.
- `getForecast`, `getSentiment`, `getPortfolio` take the session token. The backend must enforce access too, hiding in the UI is not security.
- Demo forecast, metrics and sentiment are simulated and always carry the Demo data badge. Live mode shows an error state if the service is down. Nothing is invented.
- Watchlist: demo mode keeps it in a cookie, live mode uses `GET` and `PUT /v1/watchlist`.
- The dashboard asks for a 4h forecast and sentiment per watchlist coin (N calls). Add a batch endpoint if lists get long.

## Trade and Wallet (F6)

- Paper trading only. Market, limit and stop-limit orders, order book, open orders with cancel, history. Wallet has Spot, Funding and Earn, plus deposit, transfer and convert.
- All money rules live in the `TradingProvider` (demo in server memory, live in the backend). Forms and actions only validate input shape. The backend must re-check balances and ownership.
- Demo: accounts reset when the server restarts. Prices do not move, so a limit order that is not already marketable stays open until cancelled. Starting balance: USDT 1,000,000, 0.02 BTC, 0.2 ETH. Fee 0.1%.
- Waiting orders reserve funds (USDT for buys, coins for sells) until they fill or are cancelled.
- The dashboard balance comes from the trading account (`getPortfolio`).

## Community (F7a)

- `/community`: composer (max 500 characters, optional coin), feed with tier badges (1 Exchange, 2 Analyst, 3 Community, flagged = Tier 4), BOT label, likes, coin filter, "Show flagged posts" toggle, community pulse and polls (one vote per user).
- The backend decides spam flags, tiers and sentiment. Demo mode uses simple keyword rules and one shared community in server memory (resets on restart, shared by every demo user). Seed posts and polls are demo content.
- Flagged posts are hidden by default, shown with weight 0 and never counted in the pulse.
- Post text is rendered as plain text by React, never as HTML. Posting is rate limited in demo (5 per minute). Live rate limits and moderation belong to the backend.

## Assistant and Live (F7b)

- `/assistant`: chat with Strategy, Risk and Sentiment modes and an Agent activity panel that lists the tool calls. The assistant is read-only: the provider interface has no order or fund tools, and the backend must keep it that way. Replies come in one request, streaming can be added later (`POST /v1/assistant/chat`).
- Demo assistant: a scripted template that reads the demo market, forecast and sentiment tools. It is not a language model and it is labelled Demo data. Answers are analysis, not financial advice.
- `/live`: stream cards by platform. Links are accepted only if they are https links on YouTube, Facebook, Instagram, Telegram or X (`parseStreamUrl`), and checked again before rendering. Live status and viewer counts must come from the backend. Demo shows labelled sample cards and unknown status for added links, never a made-up "LIVE" badge.

## Quality pass (F8) and how to verify

Run these on your machine. The code has not been executed by the author.

1. `npm run typecheck` and `npm run lint` must be clean.
2. `npm run build`, then `npm run test:e2e`. `e2e/a11y.spec.ts` runs axe (WCAG 2.0/2.1 A and AA) on public and signed-in pages in light and night mode and fails on serious or critical issues.
3. Lighthouse (Chrome DevTools, Mobile): check `/`, `/markets`, `/price/btc`, `/dashboard` against a production build (`npm run build && npm run start`).
4. Chrome DevTools: Network tab (the Recharts chunk loads only on chart pages), Console (no errors or hydration warnings), Application tab (cookies `cv_session`, `cv_theme` are as expected).
5. Keyboard: Tab through each page. A skip link appears first, focus is always visible.

Done in F8: ESLint (flat config), skip link and `main` landmark, charts loaded lazily, security headers (`nosniff`, frame deny, referrer and permissions policy), state resets moved out of effects, time helper out of components.
Not done: a Content-Security-Policy (needs nonces for Next inline scripts, add it before a public launch), real-user monitoring.

## Run with the backend (live mode)

1. Start the API: see `cryptoverse-api/README.md` (`uvicorn app.main:create_app --factory --port 8000 --env-file .env`).
2. In `.env.local` set `NEXT_PUBLIC_DATA_MODE=live` and `NEXT_PUBLIC_API_BASE_URL=http://localhost:8000`. Rebuild, these values are baked in at build time.
3. While the backend still uses its simulated data source, also set `NEXT_PUBLIC_SHOW_DEMO_BADGE=true`. Remove it only when the API serves real data.
4. Sign-in attempts are limited per visitor by the API. This app forwards the visitor address in `X-Forwarded-For`; start the API with `--proxy-headers --forwarded-allow-ips=<this server address>` so it trusts that header only from this server.
