# Decisions and assumptions

Date: 2027-01-01 (Phase 0, updated for Phase 1 and Phase 2)

## Scope decisions

- The research backend is a separate package in `research/` (`cryptoverse-research`).
  The existing app backend in `backend/` is left untouched. This matches the
  master prompt: research core first, app layer optional and last.
- Python 3.11 is the target interpreter (`requires-python = ">=3.11,<3.12"`),
  created with `uv` because the system default is Python 3.14.
- Phase 0 completed docs, schemas, scaffold, config and Makefile. Phase 1 added
  Binance hourly OHLCV ingestion and market features. Phase 2 adds optional
  news/Reddit/X ingestion, filtering and bot model, FinBERT scoring and
  credibility weights; stream features, models and the API are still pending.

## Phase 1 ingestion decisions

- Binance public spot REST `/api/v3/klines` is used directly through the
  standard library (no API key, no `ccxt` dependency). Endpoint, page limit,
  timeout, retry count and backoff bounds live in `sources.binance` in
  `config/config.yaml`.
- Horizontal pagination uses a cursor on `open_time`, so backfills are
  resumable by rerunning with the same window. HTTP 429, 418, 5xx and network
  errors are retried with exponential backoff and jitter; `Retry-After` in
  seconds is honoured. Other 4xx responses fail immediately.
- Raw kline arrays are stored verbatim inside a metadata wrapper, one daily
  JSONL file per coin keyed by UTC open date. Duplicate
  `(symbol, interval, open_time)` records are skipped; existing files are only
  appended to. Ingestion logs include a generated UTC run id.
- Daily OHLCV storage and the feature table use only observed data. No gaps or
  missing targets are filled with synthetic values.

## Phase 1 market feature decisions

- `pandas`/`numpy`/`duckdb`/`pyarrow` are core dependencies because Phase 1
  produces Parquet.
- Bars are reindexed on a continuous hourly grid before lags and rolling
  windows. This prevents a missing bar from shortening a lag or rolling window;
  bars with missing OHLCV or incomplete indicator warm-up are dropped.
- Return lags come from `features.return_lags_hours`; RSI uses Wilder smoothing
  over 14 bars; MACD uses EMA spans 12, 26 and 9; volatility is the 24-bar
  population standard deviation; volume change is relative to the prior bar.
- `target_return = r(t + 1) = ln(close(t + 1) / close(t))` and
  `target_direction = 1` when `target_return > 0`, else `0`. A missing next bar
  (or the latest bar) yields a null target.
- Phase 1 verification on the live public endpoint fetched 744 BTC hourly bars
  for 2026-12-01T00:00Z to 2027-01-01T00:00Z (31 daily files) and produced 711
  feature rows after the 33-bar warm-up. The local raw and Parquet outputs are
  generated data and remain ignored by git. This is a data smoke check, not a
  model result.

## Phase 2 ingestion and filtering decisions

- **News (RSS/Atom):** parsed with the standard-library XML parser. Only feeds
  explicitly listed and enabled in `config/source_trust.yaml` are read; the
  shipped `feeds` list remains empty until the team approves sources and
  verifies their terms. Entries without a timezone-aware publish timestamp are
  skipped rather than assigned an invented time. HTML is stripped to plain
  text. Each article is emitted once per mentioned configured coin. The feed
  `name` is stored as `author_id` so feed-level trust lookup is exact; article
  bylines are not stored. Feed language defaults to `en`; only English is
  supported in v1. Retries use exponential backoff with jitter and honour
  `Retry-After`; non-retryable 4xx responses fail immediately.
- **Reddit (official OAuth API only):** no HTML scraping and no collection
  without `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET` and `REDDIT_USER_AGENT`
  (loaded from `.env`). Submissions are read from `/r/<subreddit>/new` with
  pagination and stop once posts are older than the requested start. Comments
  are not ingested yet because the team has not verified an approved comments
  endpoint under current terms; this is a documented limitation to revisit
  with Reddit's current API documentation/approval. Author age and karma come
  from the user profile endpoint and are cached in
  `data/interim/reddit_users.json`; posts whose author profile is unavailable
  are skipped and logged. Requests are paced by
  `sources.reddit.max_requests_per_minute` (60/min conservative default, to be
  verified against current terms) and HTTP 429 is retried with exponential
  backoff and jitter or `Retry-After`. Engagement maps post score to `likes`
  and comment count to `replies`, stores the collection snapshot timestamp,
  and clamps negative scores to 0 for the non-negative schema. Raw storage is
  append-only and idempotent by `post_id` per UTC publish day, so reruns are
  resumable without duplicates. The `new` listing has finite history; long
  historical backfills may require scheduling/approval rather than assuming
  complete history is reachable.
- **X influencer stream (optional, disabled):** only handles in
  `config/influencers.yaml` are read; no accounts are invented and the list is
  empty. Requests require `X_BEARER_TOKEN` only when enabled and budget is
  available; `sources.influencer.enabled` is false and budget caps are 0 in
  the shipped config. A persistent guard in `data/interim/x_budget_usage.json`
  tracks `reads_today` and `reads_total`, resets the daily counter on a new UTC
  date, keeps the total, and stops/logs when a cap is reached. The guard counts
  returned post reads and never requests more posts than remaining budget;
  because a user-tweet listing page has a minimum size of 5, ingestion stops
  before issuing a request when fewer than 5 reads remain. It refuses to
  exceed the cap silently. Zero budget stops before requiring credentials or
  making a network request. Only English posts mentioning a configured coin
  are kept, with engagement snapshot time stored.
- **Hard filter:** matches `kappa = 0` when account age at post time is below
  `tau_age_days` AND audience is below threshold: `followers < tau_followers`
  for X, `karma < tau_karma` for Reddit (Reddit has no follower count). RSS
  news is not account-filtered and missing account fields do not trigger the
  failure condition (`kappa = 1`). Account age uses post publish time, never
  collection time. Thresholds remain starting placeholders from the prompt.
- **Near-duplicate clustering:** TF-IDF (word 1-2 grams, English stop words)
  cosine similarity `>= duplicate_cosine_threshold` forms connected-component
  clusters; `novelty = 1 / cluster_size`. Clustering is done per
  `(source_type, coin)` so one article emitted for two coins is not collapsed
  across coin streams. `flags` record `hard_filtered`, `duplicate` and
  `bot_flagged` (model probability >= 0.5).
- **Bot model and labels:** features are the documented account/text features
  in `docs/data_dictionary.md`; `posts_per_hour` is causal (trailing 24h at
  each post timestamp) and `following` is a new optional schema field for the
  follower/following ratio. Logistic Regression and Random Forest are fit only
  on the labelled rows passed to `fit_bot_model`; rows with missing or
  disagreeing annotations are excluded when consensus labels are derived from
  two annotators. Cohen's kappa is reported when two annotators exist. Both
  models are scored on the same held-out 20% split and the higher held-out F1
  model is selected; precision, recall, F1, accuracy and ROC-AUC are written to
  `data/results/bot_metrics.json` (non-finite values serialized as null).
  `export-labels` writes a deterministic sample CSV with blank annotator
  columns; `data/labels/bot_labels.csv` is still missing and must be
  hand-labelled. Missing labels fail visibly rather than assuming
  `bot_prob = 0`. Phase 2 fits on the provided labels for pipeline
  verification; Phase 4/5 must call the same fit inside each walk-forward
  training fold only.
- **FinBERT:** lazy adapter around `ProsusAI/finbert`; no model is downloaded
  or loaded at import time. Inputs are batched (`--extra dl` required for real
  inference; GPU used when available) and scores are cached by `post_id` in
  `data/interim/finbert_cache.parquet`. `s = p_pos - p_neg` and
  `c = max(p_pos, p_neu, p_neg)`. Tests inject a deterministic fake scorer;
  no real sentiment scores are claimed yet.
- **Credibility weights:** `w = kappa * trust * (1 - bot_prob) * novelty * c *
  engagement_factor`, where `engagement_factor = ln(1 + likes + reposts +
  replies)` (Reddit: score + comments) when an engagement snapshot exists, and
  `1` when the snapshot timestamp is null (RSS news) as required by the
  section 15 implementation note. Phase 2 uses the stored snapshot; Phase 3
  hourly aggregation must enforce that snapshots after prediction time fall
  back to factor `1`. News trust uses feed tier, crowd trust uses subreddit
  value with default fallback, and influencer trust uses the configured
  default; all values remain placeholders for ablation.

## Assumptions for open inputs (section 20)

| # | Open input | Assumption used now | Owner must confirm |
| --- | --- | --- | --- |
| 1 | Study period / history | Most recent 12 months of hourly data, configurable | yes |
| 2 | Sources and keys | Binance public OHLCV + RSS/free news + Reddit official API; X only if a paid key and budget are approved | yes |
| 3 | Influencer list | `config/influencers.yaml` has the inclusion rule; `accounts` is empty until the team populates 10 to 20 real handles (or 20 to 50 if scope changes) | yes |
| 4 | Source trust values | Placeholder values from section 16 in `config/source_trust.yaml`; test by ablation | yes |
| 5 | Bot labels | None collected yet; `data/labels/` is empty. Phase 2 adds `make export-labels` to create a sample for two-annotator hand-labelling; no labels are invented | yes |
| 6 | Hardware | CPU-only baseline; neural models kept small; GPU optional | yes |
| 7 | Deadline / team split | Phases followed in order, one owner per module | yes |
| 8 | App layer | Not needed for the research core | yes |
| 9 | Frequency | Hourly (4h is a config option) | yes |

## Schema extensions beyond section 5

- `raw_posts.collected_at_utc` (required): section 19 requires publish time and
  collection time for every item.
- `raw_posts.karma` and `raw_posts.subreddit` (optional): Part C section 22
  replaces follower count with karma for Reddit and stores subreddit as a
  feature.
- `raw_posts.engagement_collected_at_utc` (optional): Reddit engagement changes
  over time, so the snapshot time must be stored (section 22).
- `hourly_features.missing_news`, `missing_crowd`: the function contract in
  section 17 returns a missing flag; it is stored as a boolean column.
- `hourly_features.I_influencer` is nullable so the table still runs when the
  influencer stream is disabled (section 23).
- `hourly_features.target_return` and `target_direction` are nullable for the
  latest bar, which has no next-hour target yet.

## Configuration decisions

- `sources.influencer.enabled` defaults to `false`.
- Influencer budget guard values default to `0` reads until the team sets an
  actual budget. This is safer than inventing a spending limit.
- `config/source_trust.yaml` lists the example subreddits named in the prompt
  with placeholder trust 0.5. `feeds` is empty until the team verifies feed
  terms and approves a list.
- `config/influencers.yaml` contains no invented handles.
- Reddit/X compliance: Phase 1 collects only public Binance market data. Before
  any Reddit or X collection, the team must read current developer terms, apply
  for Reddit access where required, and record the terms date/version here.

## API keys needed later

| Source | Keys | Status |
| --- | --- | --- |
| Binance | none for public OHLCV; optional `BINANCE_API_KEY`, `BINANCE_API_SECRET` | not set |
| Reddit | `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`, `REDDIT_USER_AGENT` after approval | not set |
| X | `X_BEARER_TOKEN` | not set; stream disabled |
| News feeds | depends on approved feed; optional `NEWS_API_KEY` | not set |

## Phase 2 verification and blockers

- `make test` (64 tests) and `make lint` pass. Tests cover RSS parsing and
  idempotence, Reddit OAuth/profile caching/429 backoff (no duplicate records),
  Reddit age+karma hard filter, novelty sums, weight formula/engagement
  fallback, FinBERT batching/cache, trust resolution, label export, bot metrics
  and a clearly synthetic end-to-end run producing `filtered_posts.parquet`
  and `scored_posts.parquet`.
- **No real Phase 2 data was collected or scored.** `source_trust.yaml` has no
  approved feeds, Reddit credentials/approval are absent, X is disabled with
  zero budget and empty `influencers.yaml`, `data/labels/bot_labels.csv` does
  not exist, and the optional FinBERT runtime (`--extra dl`) is not installed.
  The CLI prints/logs these blockers and stops or skips visibly. This is
  intentional compliance with the no-collection-before-approval rule.
- Reddit/X developer terms must be read and the date/version recorded here
  before any real collection; Reddit approval should be kept in `docs/`.

## Things not claimed

No model results, evaluation metrics, real bot labels, real sentiment scores
or API behaviour are claimed yet. All thresholds and model parameters remain
starting guesses from the prompt. Phase 1 verified real Binance OHLCV
ingestion and market feature generation; Phase 2 verifies the pipeline only
with synthetic fixtures until approved real sources, labels and FinBERT
dependencies are in place.
