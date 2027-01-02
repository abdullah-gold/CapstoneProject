# Initial integration testing record

Date: 2027-01-02
Status: initial testing configuration implemented, offline tests verified, public
Binance and RSS smoke checks completed. Real Reddit, X and Telegram collection
remain disabled/blocked as described below.

This is the single running record for the initial backend/integration testing
setup. It separates real public API checks from mock/synthetic fixtures and
never records synthetic output as research evidence.

## 1. Approved initial testing configuration

The shipped `config/config.yaml` now targets an initial testing window of:

| Item | Initial value | Notes |
| --- | --- | --- |
| Market source | Binance public REST `/api/v3/klines` | No API key required; spot USDT pairs |
| Coins | `BTC`, `ETH`, `SOL`, `BNB`, `XRP`, `DOGE` | `BTCUSDT`, `ETHUSDT`, `SOLUSDT`, `BNBUSDT`, `XRPUSDT`, `DOGEUSDT` |
| Bar frequency | `4h` | Approved deviation for initial testing; code and tests retain `1h` compatibility |
| History window | `history_months: 12` | Subject to Binance/API limits and resumable pagination |
| News | Four public RSS feeds in `config/source_trust.yaml` | `cointelegraph`, `decrypt` (tier 1); `bitcoinmagazine`, `cryptoslate` (tier 2) |
| Reddit | Official OAuth architecture kept, disabled by default, `mock: true` | Emits clearly labelled deterministic synthetic fixtures; no network calls |
| X / influencer | Disabled, zero read budget, empty handle list | Architecture kept; no paid requests/charges without explicit approval and `X_BEARER_TOKEN` |
| Telegram | Disabled placeholder (`mode: public_channel`, `channels: []`) | No network calls; future public-channel design only |

Frequency semantics:

- Bar-based quantities (`return_lags_hours`, RSI/MACD periods, sequence
  windows, embargo bars) are applied as bar counts at the configured frequency.
- Duration-based values (`regime.vol_window_hours`,
  `influencer.response_horizon_hours`, `influencer.decay_tau_hours`) are
  converted from wall-clock hours with `utils/frequency.py`. At `4h`, the
  24-hour volatility window is 6 bars; at `1h` it remains 24 bars.
- `bar_delta`, `frequency_hours`, `bars_for_hours`, `floor_to_frequency` and
  `bars_per_year` are shared by market/stream features, influencer signal and
  tuning, regime, walk-forward/backtest annualization and CLI windows.
- Artifact and schema names such as `hourly_features.parquet`, `HourlyFeature`,
  `volatility_24h`, `return_lag_*` and `/v1` backend contracts are preserved.
  At `4h`, Sharpe annualization uses `sqrt(2190)` (365 × 24 / 4); at `1h` it
  remains `sqrt(8760)`.
- The master prompt's default is hourly BTC/ETH/SOL. The shipped `4h` and
  six-coin values are the approved initial-testing configuration; the 1h
  default behavior remains supported and unit-tested.

## 2. Source status indicators and error handling

`src/cryptoverse/ingest/status.py` defines the status vocabulary
`working`, `disabled`, `awaiting_credentials`, `mock`, `error`. Each source
entry is `{status, detail}`.

Current shipped status (no credentials required for the active sources):

| Source | Status | Detail / behavior |
| --- | --- | --- |
| Binance | `working` | Public REST enabled for six coins at `4h`; no API key required |
| News | `working` | Four approved public RSS feeds enabled |
| Reddit | `mock` | Deterministic synthetic Reddit fixtures; no network calls or credentials |
| Influencer (X) | `disabled` | Disabled pending explicit approval, `X_BEARER_TOKEN` and non-zero read budget; no paid requests |
| Telegram | `disabled` | Placeholder disabled; no network calls |

Other states implemented:

- Reddit with `mock: false` and `enabled: false` → `disabled`; with
  `enabled: true` and missing env vars → `awaiting_credentials` naming
  `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`, `REDDIT_USER_AGENT`.
- X with `enabled: true` and zero budget → `disabled` (zero-budget guard);
  with non-zero budget and missing `X_BEARER_TOKEN` → `awaiting_credentials`;
  with token but empty account list → `disabled`; complete → `working`.
- Telegram with `enabled: true` and missing `TELEGRAM_BOT_TOKEN` →
  `awaiting_credentials`; with token it still reports the placeholder as
  `disabled` because no network implementation exists.
- Missing trust/influencer config files or explicit ingestion errors produce
  `error` entries without crashing the CLI or API.
- CLI `ingest` catches missing credentials/errors, logs them, prints per-source
  status lines and exits `0`; research `GET /health` and backend `GET /health`
  expose the same additive `sources` map without network calls.

## 3. Implementation summary

- `config/config.yaml`: six coins, `4h`, 12-month history, Reddit
  `enabled: false`/`mock: true`, X disabled with zero budget, Telegram disabled
  placeholder, frequency notes.
- `config/source_trust.yaml`: four public RSS feeds verified to return XML
  (live check 2027-01-02); tiers are initial placeholders for later ablation.
  CoinDesk RSS was excluded after returning HTTP 429 HTML in the live check.
- `config/influencers.yaml` and `config/.env.example`: wording updated for six
  coins, X approval requirement and Telegram placeholder; no handles or secrets
  added.
- `src/cryptoverse/config.py`: `RedditSourceConfig.mock` (default `False`,
  shipped `true`) and optional `TelegramSourceConfig` (disabled defaults).
- `src/cryptoverse/ingest/common.py`: BNB/XRP/DOGE aliases added; extraction
  remains case-insensitive word/cashtag matching in configured coin order.
- `src/cryptoverse/ingest/social.py`: official OAuth path preserved; when
  `mock: true`, `ingest_reddit` emits deterministic fixtures before any
  disabled/credential/network check. Fixtures use `platform="reddit_mock"`,
  `post_id` prefix `mock-reddit:`, synthetic text marked
  `[SYNTHETIC MOCK REDDIT - NOT REAL DATA]`, deterministic engagement, and are
  idempotent on rerun.
- `src/cryptoverse/ingest/telegram.py`: disabled placeholder; validates input
  and returns `[]` without network calls. Enabling with channels raises a clear
  `TelegramError` stating the placeholder is not implemented.
- `src/cryptoverse/ingest/news.py`: unchanged RSS ingestion already provides
  XML parsing, timezone-aware publish timestamps, coin attribution, feed-name
  `author_id` attribution, append-only deduplication by `post_id`, retries and
  per-feed error reporting. RSS items flow through existing hard filtering,
  TF-IDF duplicate clustering/novelty and FinBERT credibility scoring.
- `src/cryptoverse/ingest/status.py`: source status computation.
- `src/cryptoverse/utils/frequency.py` and frequency propagation through
  market features, stream features, influencer beta/signal/tuning, regime,
  feature table, backtest, experiment, CLI and API health.
- `src/cryptoverse/api/schemas.py` / `service.py`: research `/health` includes
  validated `sources` entries.
- `backend/app/main.py`: backend `/health` adds a non-breaking `sources` map
  for `binance`, `news`, `reddit`, `influencer`, `telegram`; `/v1` endpoints
  are unchanged and no network calls are made by `/health`.
- `tests/test_integrations.py`: deterministic offline integration tests.
  `backend/tests/test_http.py` and `test_live_market.py`: `/health` source
  status coverage.

## 4. Verification commands and results

All commands were run on 2027-01-02.

### Offline test suites

```bash
cd research
make test
make lint

cd ../backend
.venv/bin/python -m unittest discover -s tests
uvx ruff check app tests
```

Results:

- Research test suite: 136 passed (including 16 new integration tests covering
  frequency semantics, source statuses, Reddit mock/disabled, X
  disabled/zero-budget, Telegram placeholder, RSS attribution/dedup/trust/
  sentiment/failure handling, CLI missing credentials and research API health).
- Research Ruff: all checks passed.
- Backend unit/HTTP/WebSocket suite: 68 tests run, 2 environment-dependent
  skips, OK. Backend Ruff: all checks passed.

### Live public smoke checks (real public data; not research results)

A temporary script under `/tmp/opencode/` called the actual ingestion code
with the shipped configuration into a temporary directory (not committed, not
written to `research/data/`):

- Window: 2026-12-26T16:00Z to 2027-01-02T16:00Z for Binance `4h` bars;
  news window used recent 14 days ending at run time.
- Binance: all six symbols fetched 42 bars each, written 42 each, skipped 0 —
  252 stored real kline records total. This confirms public access, `4h`
  interval request, pagination/storage and the six-coin universe.
- RSS news: all four feeds returned real XML with no error:
  `cointelegraph` fetched/written 17, `decrypt` 17, `bitcoinmagazine` 11,
  `cryptoslate` 8 — 53 stored real `news` posts with `platform="rss"`, each
  attributed to its feed name and tagged with mentioned configured coins.
- No Reddit, X or Telegram network calls were made. No paid requests or charges
  occurred.

This smoke check only verifies connectivity and ingestion plumbing. The items
are real public data but are not reported as model results, and no sentiment or
research findings are claimed from them.

## 5. Compliance, safety and real-vs-synthetic separation

- Reddit: official OAuth code remains intact, but live collection is disabled
  by default and no real Reddit data has been collected. Shipped `mock: true`
  output is synthetic and explicitly marked in `platform`, `post_id`, `url_or_id`
  and text. Real Reddit remains blocked on approved access, terms review and
  credentials.
- X: integration architecture remains, but `enabled: false`, budget caps are
  `0` and `influencers.yaml` has no real handles. No paid requests or charges
  are allowed without explicit approval, `X_BEARER_TOKEN` and a non-zero
  approved budget; credentials belong only in environment variables.
- Telegram: disabled placeholder only. Future public-channel support must be
  approved and implemented behind the existing config/CLI interface.
- News: only the four publicly accessible RSS feeds listed above are enabled;
  feed names are stored as `author_id` for attribution/trust lookup. Trust tiers
  are placeholders subject to later ablation, not findings.
- Missing credentials never crash the backend/CLI; they are logged and reported
  as status entries. `.env` files and secrets are never printed or committed.
- No real-time feeds, handles, labels, results or citations are invented.
  `theta` remains fixed because duplicate-pair labels are absent; hard-filter
  thresholds still require hand labels; influencer tuning still uses validation
  inside the training window only.
- Synthetic fixtures (`tests/`, Reddit mock mode, demo scripts) are never
  presented as real research evidence.

## 6. Remaining blockers

- Real Reddit data awaits approved API access/terms and credentials; set
  `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`, `REDDIT_USER_AGENT`, disable
  mock mode only after approval.
- Real X data awaits explicit approval, `X_BEARER_TOKEN`, approved handles and
  a non-zero read budget; currently zero budget and no calls.
- Real Telegram collection awaits approved channel design/access; placeholder
  makes no calls.
- Real B/C research results, CredSent-XGB ablations, real ETH/SOL sentiment,
  hand-labelled `data/labels/bot_labels.csv`, filter threshold tuning and
  FinBERT scoring remain blocked on approved feeds/credentials/labels.
