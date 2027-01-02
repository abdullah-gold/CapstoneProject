# Decisions and assumptions

Date: 2027-01-01 (Phase 0, updated for Phases 1-6 and initial integration testing on 2027-01-02)

## Scope decisions

- The research backend is a separate package in `research/` (`cryptoverse-research`).
  The existing app backend in `backend/` is left untouched. This matches the
  master prompt: research core first, app layer optional and last.
- Python 3.11 is the target interpreter (`requires-python = ">=3.11,<3.12"`),
  created with `uv` because the system default is Python 3.14.
- Initial integration testing configuration (approved 2027-01-02) uses six
  Binance USDT pairs (`BTC`, `ETH`, `SOL`, `BNB`, `XRP`, `DOGE`) on `4h` bars
  with a 12-month history window. This is an explicit deviation from the
  master-prompt hourly BTC/ETH/SOL default; `1h` remains supported and tested.
  Reddit OAuth code is kept but live collection is disabled by default, with a
  clearly labelled deterministic mock mode (`reddit_mock`). X stays disabled
  with zero budget, Telegram is a disabled placeholder, and four verified
  public RSS feeds are enabled. Full record: `docs/integration_testing.md`.
- Phase 0 completed docs, schemas, scaffold, config and Makefile. Phase 1 added
  Binance hourly OHLCV ingestion and market features. Phase 2 added optional
  news/Reddit/X ingestion, filtering and bot model, FinBERT scoring and
  credibility weights. Phase 3 added stream features, influencer beta/signal,
  regime labelling, the hourly feature table and settings A/B/C. Phase 4 added
  baselines and walk-forward evaluation, Phase 5 added neural models,
  CredSent-XGB, backtests, ablations, SHAP and reports, and Phase 6 added the
  read-only API over stored outputs and saved model artifacts.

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
- Bars are reindexed on a continuous configured-frequency grid (`1h` or `4h`)
  before lags and rolling windows. This prevents a missing bar from shortening
  a lag or rolling window; bars with missing OHLCV or incomplete indicator
  warm-up are dropped.
- Return lags come from `features.return_lags_hours` (bar counts at the
  configured frequency); RSI uses Wilder smoothing over 14 bars; MACD uses EMA
  spans 12, 26 and 9; volatility is the population standard deviation over the
  wall-clock 24-hour window (`24` bars at `1h`, `6` bars at `4h`); volume
  change is relative to the prior bar. The shipped initial-testing frequency
  is `4h`; metric/column names are preserved for schema compatibility.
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
  explicitly listed and enabled in `config/source_trust.yaml` are read. The
  initial-testing config enables four publicly accessible feeds verified to
  return XML on 2027-01-02 (`cointelegraph`, `decrypt`, `bitcoinmagazine`,
  `cryptoslate`); CoinDesk RSS returned HTTP 429 HTML and was excluded. Trust
  tiers are initial placeholders subject to later ablation. Entries without a timezone-aware publish timestamp are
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
  complete history is reachable. In the initial-testing config Reddit is
  disabled but `sources.reddit.mock: true`: `ingest_reddit` emits deterministic
  synthetic fixtures (`platform="reddit_mock"`, `post_id` prefix
  `mock-reddit:`, text marked `[SYNTHETIC MOCK REDDIT - NOT REAL DATA]`) before
  any credential or network access. Mock output is idempotent and is never
  real Reddit data.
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
- **Telegram placeholder:** `sources.telegram` is disabled with
  `mode: public_channel` and no channels. `ingest_telegram` validates inputs
  and returns `[]` without network calls; enabling it with channels raises a
  clear placeholder error. This preserves config/CLI wiring for a later
  approved public-channel design.
- **Hard filter:** matches `kappa = 0` when account age at post time is below
  `tau_age_days` AND audience is below threshold: `followers < tau_followers`
  for X, `karma < tau_karma` for Reddit (Reddit has no follower count). RSS
  news is not account-filtered and missing account fields do not trigger the
  failure condition (`kappa = 1`). Account age uses post publish time, never
  collection time. Configured values are starting points; `tau_age_days`,
  `tau_followers` and `tau_karma` are tuned on labelled training rows as
  described under "Tuning provenance" below. `duplicate_cosine_threshold`
  (`theta`) stays at its configured value because no duplicate-pair annotation
  exists.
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
  verification; Phase 4/5 call the same fit inside each walk-forward
  training fold only. Threshold tuning uses only the labels passed to each
  call, so walk-forward folds tune only on their training-window labels.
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

## Tuning provenance

- **Filter thresholds (`tau_age_days`, `tau_followers`, `tau_karma`).**
  `filtering.tune_thresholds: true` (default) runs
  `tune_hard_filter_thresholds` before hard filtering on the same labelled
  rows used to fit the bot model. The objective is the F1 of
  `kappa == 0` predicting `label == 1` (bot) on those labelled rows; ties
  prefer higher precision, then specificity, then recall, then thresholds
  closest to the configured starting values. Candidate grids live in
  `filtering.tau_age_grid`, `tau_followers_grid` and `tau_karma_grid` and
  always include the configured values, so tuning cannot select a lower F1
  than the configured baseline. Missing labels, fewer than four matched
  labelled rows, or a single labelled class fail visibly. In walk-forward
  evaluation the tuner receives only training-fold labels, so test labels
  never influence thresholds. The `tune-thresholds` CLI/Make stage writes
  `data/results/filter_tuning.json` (including selected and configured
  metrics) for recording chosen values in `config/config.yaml`; it does not
  rewrite the commented YAML silently.
- **Duplicate threshold (`theta`).** Bot labels do not identify near-duplicate
  post pairs, so there is no defensible labelled objective for tuning
  `theta`. It remains at the configured value (`0.85`) and every tuning
  provenance block records `theta.tuned = false` with that reason.
- **Influencer horizon/decay (`h`, `tau`).** With the influencer stream
  enabled, `influencer.tune_on_validation: true` (default) grid-searches
  `influencer.response_horizon_grid` (default `1..6` hours) and
  `influencer.decay_tau_grid` (default `1, 3, 6, 12, 24` hours) inside each
  training fold. The fold's chronological training index is split at
  `models.validation_fraction`: beta is fit only on posts whose response
  window ended by the fit slice's final bar at candidate `h`, while the
  trailing validation slice's target returns select `(h, tau)` by highest
  Pearson correlation between `I_influencer` and next-bar return. Horizons and
  decay are wall-clock hours converted to the configured bar frequency; beta
  uses the first configured bar at or after `t_e + h` hours. Ties
  prefer values closest to configured starting values. Test targets and
  prices after the fit slice never enter beta estimation or selection. Fewer
  than four training bars or missing validation targets fall back to the
  configured values and record the reason. A candidate horizon with no eligible
  beta is skipped rather than winning with an empty all-zero signal. Full-range
  preview feature builds (no fold) always use configured values.
- **Run metadata and report.** Each fold records filter threshold provenance
  in `bot_stats.threshold_tuning` and influencer tuning in
  `influencer_tuning`; `run_metadata.json` adds `tuning.filter_thresholds`
  and `tuning.influencer` with one entry per coin/fold. `report.md` renders a
  "Tuning provenance" section and `report.json` includes the same metadata.
  No tuning artifact is claimed as a research result.

## Assumptions for open inputs (section 20)

| # | Open input | Assumption used now | Owner must confirm |
| --- | --- | --- | --- |
| 1 | Study period / history | Most recent 12 months of configured-frequency data, configurable | yes |
| 2 | Sources and keys | Binance public OHLCV at 4h + four verified public RSS feeds; Reddit official OAuth disabled with labelled mock mode; Telegram disabled placeholder; X only if explicitly approved with key and budget | yes |
| 3 | Influencer list | `config/influencers.yaml` has the inclusion rule; `accounts` is empty until the team populates 10 to 20 real handles (or 20 to 50 if scope changes) | yes |
| 4 | Source trust values | Placeholder values from section 16 in `config/source_trust.yaml`; test by ablation | yes |
| 5 | Bot labels | None collected yet; `data/labels/` is empty. Phase 2 adds `make export-labels` to create a sample for two-annotator hand-labelling; no labels are invented | yes |
| 6 | Hardware | CPU-only baseline; neural models kept small; GPU optional | yes |
| 7 | Deadline / team split | Phases followed in order, one owner per module | yes |
| 8 | App layer | Not needed for the research core | yes |
| 9 | Frequency | Shipped initial testing uses `4h`; master-prompt default `1h` remains supported and tested | yes |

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
  with placeholder trust 0.5 and the four verified public RSS feeds with
  placeholder tier values subject to ablation.
- `sources.reddit.enabled` defaults to `false` and `sources.reddit.mock` to
  `true` in the shipped config: local testing gets labelled synthetic crowd
  fixtures without network calls or credentials. Set `mock: false` only after
  Reddit approval/terms and credentials exist.
- `sources.telegram` defaults to disabled with `mode: public_channel` and an
  empty channel list; no network calls are implemented.
- `config/influencers.yaml` contains no invented handles.
- Reddit/X/Telegram compliance: the active integrations collect only public
  Binance market data and public RSS feeds. Before any real Reddit, X or
  Telegram collection, the team must read current developer terms, apply for
  required access, record the terms date/version here, and provide credentials
  only through environment variables. Missing credentials produce
  `awaiting_credentials`/`disabled` status entries and never crash the CLI/API.

## API keys needed later

| Source | Keys | Status |
| --- | --- | --- |
| Binance | none for public OHLCV; optional `BINANCE_API_KEY`, `BINANCE_API_SECRET` | not set |
| Reddit | `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`, `REDDIT_USER_AGENT` after approval | not set |
| X | `X_BEARER_TOKEN` | not set; stream disabled with zero budget |
| Telegram | `TELEGRAM_BOT_TOKEN` | not set; disabled placeholder |
| News feeds | public RSS needs no key; optional `NEWS_API_KEY` for later APIs | not set |

## Phase 2 verification and blockers

- `make test` (64 tests) and `make lint` pass. Tests cover RSS parsing and
  idempotence, Reddit OAuth/profile caching/429 backoff (no duplicate records),
  Reddit age+karma hard filter, novelty sums, weight formula/engagement
  fallback, FinBERT batching/cache, trust resolution, label export, bot metrics
  and a clearly synthetic end-to-end run producing `filtered_posts.parquet`
  and `scored_posts.parquet`.
- **No real Reddit/X/Telegram data was collected or scored.** The initial
  testing config enables four public RSS feeds (real ingestion smoke-tested on
  2027-01-02; see `docs/integration_testing.md`) and uses clearly labelled
  deterministic Reddit mock fixtures for local testing. Real Reddit
  credentials/approval are absent, X is disabled with zero budget and empty
  `influencers.yaml`, Telegram is a disabled placeholder, `data/labels/bot_labels.csv`
  does not exist, and the optional FinBERT runtime (`--extra dl`) is not
  installed for real scoring. Missing credentials/broken feeds are reported as
  source statuses and do not crash the CLI/API. This is intentional compliance
  with the no-collection-before-approval rule.
- Reddit/X/Telegram developer terms must be read and the date/version recorded
  here before any real collection; Reddit approval should be kept in `docs/`.

## Phase 3 feature and leakage decisions

- **Bar timing and assignment.** Bar `t` covers `[t, t + freq)` (`freq` is
  `1h` or `4h`). A post is assigned to the bar bucket containing its publish
  time (`floor` to configured frequency). Bar `t` may include posts published
  during that bar because the prediction time is the end of the bar
  (`t + freq`); any post with timestamp `>= t + freq` is excluded. Features are
  never computed from future buckets. At the master-prompt `1h` default this
  is identical to the original hourly wording.
- **Stream formulas.** `S = sum(w*s) / (sum(w) + k)` with `w` recomputed from
  its components (`kappa * trust * (1 - bot_prob) * novelty * c` times the
  causal engagement factor) whenever those components are present. When only a
  precomputed `w` column is supplied it is used as-is because the engagement
  snapshot cannot be reconstructed. Empty hours have `S = 0`, `S_plain = 0`,
  `D = 0`, `A = 0`, `missing = true`. `D` is the population weighted standard
  deviation of `s` within the hour. `A = ln(1 + number of distinct cluster_id
  values)` (duplicates collapse to one cluster). `S_plain` is the unweighted,
  unfiltered mean of `s` including hard-filtered/bot-like posts and uses no
  shrinkage. `dS = S(t) - S(t - freq)` is computed on a continuous
  configured-frequency grid even when the requested index skips a bar.
- **Engagement timing.** The engagement factor is `ln(1 + likes + reposts +
  replies)` only when `engagement_collected_at_utc <= t + freq` (prediction
  time). A missing snapshot or a snapshot taken after prediction time falls
  back to factor `1` and does not retroactively change earlier bars. This is
  the documented limitation required by section 15; the synthetic demo uses
  snapshots collected within the bar.
- **Influencer beta.** Posts are bucketed by the start of their publish bar
  `t_e`; the response is `sign(s_e) * ln(close(t_e + h) / close(t_e))` on the
  configured-frequency close series, where the response bar is the first
  configured bar at or after `t_e + h` wall-clock hours. Only posts whose
  response bar satisfies `response_bar <= train_end` and whose two price
  points exist contribute. Shrinkage is
  `mean * n_j / (n_j + lambda)`. `estimate_beta` is fitted per fold with the
  training fold end; the full-range CLI preview must not be used for
  evaluation.
- **Influencer signal.** `I(t) = sum_{buckets <= t} sum_{posts in bucket}
  s_e * beta_j * exp(-(t - bucket)/tau)`, where the bucket is the post's bar
  start and `tau` is in wall-clock hours. Posts in the current bar have decay
  age 0 relative to the bar start (consistent with the bar feature contract).
  When `sources.influencer.enabled` is false, `I_influencer` is null and
  setting C drops the column; all settings still build.
- **Regime cut-offs.** Rolling wall-clock 24-hour log-return population std
  (`24` bars at `1h`, `6` bars at `4h`) and mean return are computed causally.
  `fit_regime` takes the `q` quantile only from
  rows with timestamp `<= train_end`. A bar is `high-vol` if its rolling
  volatility is strictly greater than the training cut-off, otherwise `bull`
  if the rolling mean return is positive, else `bear`. Bars without enough
  history have no regime label and `build_feature_table` fails visibly rather
  than inventing one. Interaction columns are `S_stream * 1[regime = g]`.
- **Settings.** A is market features only. B is A plus `S_plain_news` and
  `S_plain_crowd`. C is A plus `S,dS,D,A,missing` for both streams, plus
  `I_influencer` when enabled, `regime`, and the six `S_*_x_*` interactions.
  The stored hourly table always contains all columns; `settings_abc.py` selects
  and validates each model input setting.
- **Walk-forward.** Expanding training windows with fixed-length test windows
  and `embargo_bars`; every fold enforces
  `max(train) + embargo < min(test)` and there is no random splitting.
- **Leakage acceptance status after Phase 4.** Phase 3 verified train-only
  regime cut-offs and beta plus no-future feature tests; Phase 4 adds
  train-only tests for SVR scaler/validation fitting, ARIMA order/forecast
  selection and bot-label fold cutoffs (see `test_scalers_and_cutoffs_fit_on_train`).
- **Synthetic demo.** `scripts/generate_demo_data.py` writes clearly labelled
  synthetic data only under ignored `data/demo/` using separate `demo*` configs
  and a deterministic lexicon stand-in scorer. It is for local review and must
  never be cited as research evidence.

## Phase 3 verification

- `make test` and `make lint` pass after adding Phase 3 tests. They cover
  stream formulas and empty-hour shrinkage, setting-B plain means, future
  engagement snapshots, finished-window beta estimation, influencer decay and
  causality, train-only regime cut-offs, embargoed walk-forward folds, full
  feature-table schema validation for settings A/B/C, disabled-influencer
  handling and no-future-feature invariance under truncating bars and posts.
- The synthetic demo generator produces 220 labelled demo posts and 621 demo
  hourly feature rows for BTC/ETH/SOL under `data/demo/`. These are synthetic
  fixtures, not research results.
- No real Phase 3 feature table from live Reddit/news/X data exists yet; the
  real `data/processed/hourly_features.parquet` is not generated until Phase 2
  approved sources and FinBERT labels/scores exist.

## Phase 4 model and evaluation decisions

- **Models and baselines.** Phase 4 implements `naive`, `arima`, `xgboost` and
  `svr`. Naive predicts next-bar return `0` and uses the previous completed
  bar direction (`sign(return_lag_1)`) as `p_up` in `{0, 1}`. ARIMA and naive
  are setting-independent, so they are reported once under setting A and the
  skipped setting labels are recorded in metadata. XGBoost and SVR run under
  every selected setting (A, B, C).
- **ARIMA.** Orders `(p, d, q)` are chosen by AIC over a small deterministic
  grid (`d in {0, 1}`, `p, q in {0, 1, 2}`, `p + q <= 2`) fit only on the
  training fold's target returns; the chosen model is refit per fold and
  forecast from the training fold end through the embargo and test timestamps.
  Test features/targets are not passed to fitting. Forecasting several steps
  ahead means the embargo gap is included in the forecast horizon.
- **Training validation slice.** XGBoost early stopping and SVR hyperparameter
  selection use the last chronological `models.validation_fraction` (default
  0.15) of each training fold; no random split touches test data. The final
  SVR scaler and model are then refit on the whole training fold (fit +
  validation slice). XGBoost config now includes `n_estimators` as an upper
  bound (500) with `early_stopping_rounds` deciding the actual tree count.
  SVR uses RBF kernel, standardized inputs, and the configurable small grids
  `models.svr_c_grid` / `models.svr_epsilon_grid`. The same chronological
  validation slice also selects influencer `h`/`tau` on validation correlation
  (see "Tuning provenance"). `p_up` for SVR is the forecast sign. XGBoost fits
  both a squared-error regressor and, when both
  training classes exist, a binary logistic classifier; the classifier's
  positive probability is stored as `p_up` (degenerate single-class training
  falls back to the observed base rate).
- **Fold-causal pipeline.** For settings B/C each fold refits the bot model
  only on labels for posts published before the training bar closes
  (`timestamp_utc < train_end + 1h`), refits regime cut-offs and influencer
  beta using `fold.train_end`, and builds the feature table for that fold.
  FinBERT/lexicon sentiment probabilities are text-only precomputed scores
  reused from `scored_posts.parquet`; credibility weights are recomputed each
  fold from the fold-specific filter output. Duplicate clustering remains the
  Phase 2 deterministic per-stream procedure.
- **Fold selection.** A final partial walk-forward test window may contain
  only bars whose next bar (target) does not exist yet; folds with zero usable
  training or test target rows are logged and skipped rather than raising.
- **Metrics.** `metrics(y_true, y_hat, regime)` returns overall plus `bull`,
  `bear` and `high-vol` rows with `n`, MAE, RMSE, SMAPE and directional
  accuracy. SMAPE is `100 * mean(2|y_hat-y| / (|y| + |y_hat|))` with `0` for
  exact zero pairs; a constant zero forecast therefore has SMAPE 200%.
  Directional accuracy compares `sign(y_hat_return > 0)` with
  `(y_true_return > 0)`. Empty regimes are kept with `n = 0` and null metrics.
- **Outputs.** `train` writes `predictions.parquet`, `metrics.parquet` and
  `run_metadata.json` under `data/results/<run_id>/`. Metadata records run id,
  UTC timestamp, git hash, dirty flag, seed, config snapshot, skipped
  combinations/reasons and per-fold model details. `eval` reads a run's
  `metrics.parquet` and writes a wide per-run summary to
  `evaluation_summary.parquet` and `.csv`. All outputs stay under ignored
  `data/` paths.
- **Missing inputs are visible.** When raw posts, hand labels or scored posts
  are absent, settings B/C are skipped with the reason printed and stored in
  `run_metadata.json`; setting A still runs on market data. If no selected
  combination can run, the CLI fails.
- **Acceptance status.** Real local BTC market data produces Phase 4 results
  for setting A. Real BTC setting B is blocked on approved social/news
  collection, hand-labelled bot data and FinBERT scoring; only the clearly
  labelled synthetic demo (`data/demo/`) runs BTC A/B/C end to end as a smoke
  check. Neither is a research finding, and both stay out of git.
- **Tests.** Phase 4 adds tests for metric values/segmentation, naive and
  ARIMA train-only behavior, SVR scaler/validation-split training-fold
  fitting, regime cut-off and bot-label cutoffs, seed reproducibility, embargo
  in walk-forward folds and an end-to-end synthetic CLI run for XGBoost
  settings A/B/C including saved result files and the eval summary.

## Phase 4 verification

- `make test` and `make lint` pass (82 tests). Tests cover metric values and
  regime segmentation, naive and ARIMA train-only fitting, validation-split
  and SVR scaler training-fold fitting, regime cut-off and bot-label cutoffs,
  seed reproducibility, embargoed walk-forward folds, and an end-to-end CLI
  run on a synthetic fixture producing settings A/B/C XGBoost results files
  and an evaluation summary.
- Local acceptance outputs (ignored by git under `data/results/` and
  `data/demo/results/`): real BTC market data under setting A for all models;
  synthetic demo BTC under settings A, B and C. Real BTC setting B could not
  be run because raw approved news/crowd posts, hand labels and FinBERT scores
  do not exist yet; it is skipped visibly rather than filled with synthetic
  values. The demo run is a smoke check only and never research evidence.

## Phase 5 model, evaluation and report decisions

- **New models.** `lstm`, `gru` and `transformer` are small PyTorch multi-task
  models (Huber loss on standardized next-bar return plus BCE on direction).
  LSTM/GRU use a 24-bar sequence window, configurable 1-2 layers, hidden size
  64, dropout, Adam and early stopping. The Transformer is a 2-layer, 4-head,
  d_model-64 encoder with sinusoidal positional encodings and mean pooling.
  Sequence windows are built from the fold's continuous configured-frequency context ending
  at each target bar; only rows at or before that bar enter the window.
  Feature standardization and return-target standardization are fit on the
  fit slice of the training fold only; the chronological validation slice
  (`models.validation_fraction`) is used only for early stopping. Neural
  models run 5 seeds by default (`models.neural_seeds`, seeds
  `base_seed .. base_seed+4`) and the report shows mean and standard deviation
  across seeds. PyTorch runs on CPU with one intra-op thread for deterministic
  small-model behaviour and predictable CPU usage. The validation slice is
  also used to select the backtest threshold inside each training fold.
- **CredSent-XGB.** `credsent_xgb` is the XGBoost regressor + binary
  classifier on setting-C features, with the same validation-only early
  stopping and training-fold-only settings as Phase 4 XGBoost. It is only run
  under setting C and is skipped with a visible reason under A/B. Because it
  uses the proposed model's full setting-C feature set, its setting-C
  predictions match the `xgboost` setting-C row when the same config is used.
- **Matrix.** Every model except the setting-independent naive/ARIMA baselines
  runs once under each selected setting A/B/C per coin; baselines are reported
  once under A and skipped B/C are recorded in metadata. Neural models expand
  across seeds; other models run with the base seed.
- **Backtest.** Long-or-flat strategy: `position = 1 if p_up > threshold else
  0`. Each row is a forecast made at bar `t` that earns the row's target
  `r(t+1)`. Net return per bar is `position * r(t+1) - (fee + slippage) *
  abs(position_t - position_{t-1})`, with the first bar treated as entering
  from flat, so every entry/exit is charged. Default fee is 0.1% and default
  slippage 0.05%; the slippage sensitivity grid is `[0, 0.0005, 0.001, 0.002]`.
  Threshold is selected from `backtest.threshold_grid` by highest validation
  net return using validation predictions/targets from the training fold; it
  never uses test targets. Report includes net return, Sharpe
  (`mean/std * sqrt(bars_per_year(freq))`, i.e. `sqrt(8760)` at `1h` and
  `sqrt(2190)` at `4h`, using per-bar net returns and sample std), maximum
  drawdown, win rate (share of active bars with positive net return), trade
  count (number of position changes/executions, including entries and exits),
  and buy-and-hold (`sum` of per-bar log returns). Fold-level backtests start
  flat and are combined chronologically.
- **Diebold-Mariano.** Two-sided DM tests use squared-error and absolute-error
  losses, the Harvey-Leybourne-Newbold small-sample correction for forecast
  horizon `h=1`, and Holm step-down adjustment across all comparisons run for
  each loss function (all coins, settings and model pairs). For multi-seed
  neural models, forecasts at each timestamp are averaged across seeds before
  testing. Positive statistic means model 1 has larger loss than model 2;
  swapping models flips the statistic sign and preserves the p-value.
- **Ablations on CredSent-XGB (setting C).** Each variant is documented in
  `run_metadata.json`:
  - `reference`: full CredSent-XGB.
  - `no_hard_filter`: set `kappa = 1` for every post so hard-filtered posts
    receive weight.
  - `uniform_weights`: keep hard-filtered posts out (`kappa = 1`), collapse
    duplicate clusters, then neutralize trust, bot probability, novelty,
    FinBERT confidence and engagement so every retained post has `w = 1`.
  - `no_influencer`: disable the influencer stream and drop `I_influencer`.
  - `no_regime_interactions`: drop all six `S_*_x_*` interaction columns.
  - `merged_streams`: reassign crowd posts to the news source type so setting C
    has one S stream; crowd stream columns are dropped.
  - `no_confidence`: set FinBERT confidence `c = 1` for every post.
  Bot filter diagnostics (selected model, held-out precision/recall/F1) and
  removed-post shares (hard-filtered, duplicate, bot-flagged, any) are recorded
  per coin/fold and summarised in the report.
- **SHAP and feature importance.** XGBoost models save exact TreeSHAP values
  for the return regressor (XGBoost native `pred_contribs`, not an extra
  `shap` dependency) per test row in `shap_values.parquet` and gain
  importance plus mean absolute SHAP in `feature_importance.parquet`; the
  report lists top features. SHAP is for interpretation only and uses test
  features, never labels.
- **Outputs and report.** `train` writes predictions, metrics, backtests,
  feature importance, SHAP values, run metadata (git hash, config snapshot,
  seeds, UTC timestamp) and, with `--ablations`, ablation metrics/backtests.
  `eval` writes per-seed summary and seed mean/std aggregates. `report` reads a
  saved run and writes `report.md`, `report.json`, aggregate tables, DM table
  and backtest/importance/ablation/bot-filter summaries. Reports on synthetic
  demo paths carry a prominent synthetic warning.
- **Missing inputs remain visible.** Without approved raw posts, hand labels
  and stored FinBERT scores, settings B/C, CredSent-XGB and ablations are
  skipped with the reason in `run_metadata.json` and the report. Setting A
  models including neural models run on available real Binance data. No
  synthetic data is mixed into real paths.
- **Setup.** `make setup` installs `dev`, `ml`, `dl` and `api`; neural models
  require PyTorch, FinBERT scoring requires transformers, and the read-only API
  requires FastAPI/uvicorn. CPU execution is sufficient for the small models.

## Phase 5 verification

- `make test` and `make lint` pass, including Phase 5 tests for backtest costs,
  threshold selection, DM symmetry/HLN/Holm, causal sequence windows, neural
  determinism and train-only scalers/target statistics, CredSent-XGB C-only
  enforcement, all six ablation transforms, threshold tuning that ignores test
  targets, and end-to-end synthetic CLI train/eval/report runs for tree and
  neural models.
- Local acceptance outputs (ignored by git):
  - Full synthetic demo matrix (`data/demo/results/phase5-demo-matrix` for
    BTC/ETH/SOL in one run, plus per-coin `phase5-demo-btc`,
    `phase5-demo-eth`, `phase5-demo-sol`): all models (naive, ARIMA, XGBoost,
    SVR, LSTM, GRU, Transformer, CredSent-XGB), all applicable settings A/B/C,
    5 neural seeds, 7 CredSent-XGB ablation variants (reference plus six
    ablations), backtest slippage grid, DM tests (276 pairs), SHAP, and
    reports. These are synthetic smoke checks only and never research
    evidence.
  - Real BTC setting A (`data/results/phase5-btc-real`): available models on
    real Binance data with no synthetic inputs; settings B/C skip visibly and
    remain blocked on approved posts/labels/FinBERT scores as above.
  - Real ETH/SOL setting A (`data/results/phase5-eth-sol-real`): one month of
    real Binance ETH/SOL bars ingested and merged with BTC in
    `market_features.parquet`; naive, ARIMA, XGBoost, SVR, LSTM, GRU and
    Transformer runs with 5 neural seeds, backtests, DM tests, SHAP and report.
    Saved XGBoost artifacts also serve `POST /predict` for ETH and SOL with
    `synthetic_demo=false`. This is pipeline verification only; settings B/C
    remain blocked on approved posts/labels/FinBERT scores.
- Real inputs remain intentionally absent; see "Things not claimed".

## Conformal prediction interval extension

- **Opt-in and leakage-safe.** Split-conformal intervals are disabled by
  default (`intervals.enabled: false`); `--intervals` or the config flag
  enables them without changing existing predictions, metrics or reports when
  off. Inside each walk-forward fold, a chronological
  `intervals.calibration_fraction` slice at the end of the training fold is
  split off before the fitting/validation split. Model fitting, early
  stopping, threshold tuning and calibration are therefore temporally
  disjoint, and test targets never enter calibration or interval widths.
- **Method.** Nonconformity score is the absolute residual
  `|y_true - y_hat|` on calibration rows. Radius is the finite-sample
  split-conformal quantile `ceil((n_cal + 1) * coverage)`, clamped to the
  largest calibration residual when the rank exceeds `n_cal`; intervals are
  symmetric around the point forecast `y_hat ± radius`. Default target
  coverage is `0.90`.
- **Model coverage.** All supported models expose out-of-sample calibration
  forecasts on the fold's calibration slice: naive/ARIMA predict the
  calibration timestamps, XGBoost/SVR/CredSent-XGB predict encoded features,
  and neural models predict causal sequence windows using scalers fit only on
  the fit slice. ARIMA fits on the model-training slice and forecasts both
  calibration and test horizons.
- **Artifacts.** With intervals enabled, runs write
  `interval_predictions.parquet` (per test row lower/upper bounds, width,
  covered flag and target coverage),
  `interval_metrics.parquet` (per seed/segment coverage and mean width),
  `interval_aggregate.csv`/`.parquet` after `eval`/`report`, and interval
  config/method/calibration metadata in `run_metadata.json`. `report` renders
  an overall and per-regime interval table and lists the artifacts.
- **Verification.** `make test` and `make lint` pass (108 tests), including
  finite-sample quantile rank behavior, interval metrics/aggregation,
  calibration-forecast APIs for XGBoost/SVR, leakage isolation from poisoned
  test targets, interval outputs for neural models, and end-to-end CLI
  train/eval/report runs with `--intervals` plus disabled-path assertions.
  On ignored local output
  `data/results/phase5-eth-sol-intervals`, all seven setting-A ETH/SOL models
  produced 10,754 interval prediction rows on real Binance data with
  calibration slice size 63 per fold; empirical coverage was above the 0.90
  target (ETH models around 0.958-0.980, SOL around 0.943-0.954) with interval
  widths around 0.026-0.039 log-return. This is pipeline verification only:
  time-series exchangeability is not guaranteed, so coverage is a diagnostic
  and not a research claim.

## CRSF-Net optional extension decisions

- **Architecture and scope.** `crsf_net` is the master prompt's optional
  two-branch GRU with a regime gate. It runs only under setting C (like
  `credsent_xgb`), so settings A/B are skipped visibly with the reason
  "crsf_net requires setting C". The market branch consumes the setting-A
  market feature columns; the sentiment branch consumes the setting-C stream,
  influencer (when enabled), and regime-interaction columns; the regime column
  is excluded from both branches and passed separately as a categorical code
  (`bear=0`, `bull=1`, `high-vol=2`).
- **Gate and heads.** Each branch is a GRU over the configured 24-bar
  sequence with the shared DL hidden size/layers/dropout and its last hidden
  state `h_market`/`h_sentiment`. A linear layer reads
  `[h_market; h_sentiment; one_hot(regime)]`, passes through a sigmoid to
  produce the per-sample gate `g`, and the fused representation is
  `g * h_market + (1 - g) * h_sentiment`. Shared linear return and direction
  heads are trained with Huber loss on fit-scaled returns plus BCE on
  direction, using chronological validation early stopping and multiple neural
  seeds like the other neural models.
- **Leakage and intervals.** Separate market and sentiment StandardScalers and
  return-target statistics are fit only on the fit slice; validation is used
  only for early stopping. Test and calibration sequences never enter fitting
  or scaling. Calibration forecasts are produced for split-conformal
  intervals when `--intervals` is enabled, using the same fold-local
  calibration slice as other models. Per-fold metadata records branch feature
  counts, architecture, gate configuration and mean gate values on validation
  and test rows.
- **Verification.** `make test` and `make lint` pass (112 tests), including
  CRSF-Net reproducibility, bounded probabilities, branch-shape/regime
  validation, calibration forecasts, setting-C-only skip behavior, and an
  end-to-end synthetic CLI train/report run with intervals. CRSF-Net has not
  run on real data because real settings B/C remain blocked on approved
  posts, labels and FinBERT scores; synthetic results are pipeline checks
  only and not research evidence.

## Phase 6 read-only API decisions

- **Scope and storage.** `src/cryptoverse/api/` is a read-only FastAPI layer
  configured by the same `config/*.yaml` paths as the CLI. It reads stored
  Parquet outputs and saved JSON XGBoost artifacts, never trains inside a
  request and never mutates files. There is no database or background worker.
  `make api` runs uvicorn with `CRYPTOVERSE_CONFIG=$(CONFIG)`; tests create an
  app factory against temporary configs/directories.
- **Endpoints and storage mapping.** `GET /health` reports liveness/version and
  an additive `sources` status map (`binance`, `news`, `reddit`, `influencer`,
  `telegram`) without network calls;
  `GET /coins` lists configured coins and presence flags; `GET /prices` reads
  `market_features.parquet` OHLCV rows; `GET /sentiment` reads stream columns
  (`S`, `dS`, `D`, `A`, `S_plain`, `missing`, or `I_influencer`) from
  `hourly_features.parquet`; `GET /features` prefers `hourly_features.parquet`
  and otherwise falls back to setting-A `market_features.parquet` with
  `complete=false`; `GET /experiments` scans result directories containing
  `run_metadata.json`; `GET /experiments/{run_id}/results` prefers
  `aggregate_metrics.parquet`, then `evaluation_aggregate.parquet`,
  `evaluation_summary.parquet`, and finally `metrics.parquet`;
  `GET /backtest/{run_id}` reads `backtest.parquet`.
- **Response envelope and versions.** Every JSON response (including errors and
  validation failures) carries `model_version` and UTC `last_updated`, with
  matching `X-Model-Version` / `X-Last-Updated` headers. Generic data endpoints
  report the package service version (`cryptoverse-research-<version>`);
  experiment endpoints append the run git hash; `POST /predict` reports the
  exact artifact identifier
  `<run_id>:<model>:<setting>:seed<seed>:fold<fold>`. List responses also carry
  `synthetic_demo`, `total`, `limit` and `offset`; `limit` is `1..1000`
  (default 100), `offset >= 0`. All timestamps require an explicit timezone and
  are normalized to UTC.
- **Validation and errors.** Request schemas and query constraints use
  Pydantic. Invalid coins/streams/ranges/limits/timestamps return `422` unless
  Pydantic rejects first (also `422`); unknown or unsafe run ids return `404`;
  absent stored tables/columns/model artifacts return `503` with a concrete
  reason; rate-limit exhaustion returns `429` with `Retry-After`. Error bodies
  keep the metadata envelope in `detail` form (`detail`, `model_version`,
  `last_updated`). Run ids are restricted to a safe pattern and resolved inside
  the configured results directory to prevent path traversal.
- **Rate limiting.** Fixed-window in-memory limit per client IP configured by
  `api.rate_limit_per_minute` (shipped default `120`). It resets on process
  restart and is per-process only; a production deployment would need a shared
  store or reverse-proxy limit. This is intentional for local research review.
- **Saved model artifacts.** During `train`, every main (non-ablation,
  non-variant) `xgboost` and `credsent_xgb` fold fit exports JSON boosters and
  a manifest under
  `<results_dir>/<run_id>/models/<model>__<setting>__<coin>__seed<seed>__fold<fold>/`:
  `regressor.json`, optional `classifier.json` (absent for a degenerate
  one-class training slice, where the manifest stores `base_rate`),
  `manifest.json` (`artifact_format=cryptoverse-xgboost-v1`, feature names,
  threshold, trained-until timestamp, split metadata). Baselines, SVR, neural
  models and ablation variants are not exported. Existing runs created before
  Phase 6 have no `models/` directory and `/predict` returns `503` until
  retrained; no hidden retraining occurs.
- **Prediction selection and features.** `POST /predict` body is
  `{coin, hour, model?, setting?, run_id?}`. Defaults come from
  `api.default_model` / `api.default_setting` (shipped `xgboost` / `A`);
  `credsent_xgb` is accepted only with setting C. Counterfactual/invalid
  model/setting/timezone input is rejected. The service selects the newest run
  by `created_at_utc`, then highest fold, then highest seed among matching
  manifests. Setting A reads the latest stored `market_features.parquet` row
  at or before `hour`; settings B/C read `hourly_features.parquet`. It encodes
  the stored row with the same `encode_setting_features` contract and the
  manifest's feature names, rejects missing/null features, loads boosters with
  XGBoost (no fitting), and returns `y_hat_return`, `p_up`,
  `threshold`, `position = 1 if p_up > threshold else 0`, the actual
  `feature_timestamp_utc`, `feature_source`, fold/seed and
  `trained_until_utc`. If no stored feature row exists at or before `hour`, it
  returns `503`; it never invents rows. The stored `hourly_features.parquet`
  preview may use full-range regime cut-offs/beta as the CLI warns, so API
  predictions are research-serving smoke checks, not deployment-grade causal
  features.
- **Synthetic transparency and secrets.** Responses include `synthetic_demo`
  via the same `demo` path heuristic as reports plus per-run raw-dir metadata;
  demo artifacts are never labelled real. API requests read no secrets; keys
  stay in `.env` for ingestion/CLI only. The API has no authentication and
  should stay bound to localhost for review.
- **Dependencies and tests.** Added `httpx` to the `dev` extra for FastAPI
  `TestClient`, wired `--extra api` into `make setup`, and documented
  `make api`. Tests cover empty-data errors and metadata/OpenAPI, stored
  prices/sentiment/features filters and pagination, feature fallback, saved
  experiments/results/backtest and synthetic flags, rate limiting, end-to-end
  train artifact export and `/predict` success/invalid/missing cases, plus a
  guard proving requests never call training or mutate stored files.

## Phase 6 verification

- `make test` and `make lint` pass (102 tests), including Phase 6 API tests
  (empty-data errors/metadata/OpenAPI, stored prices/sentiment/features
  filters and pagination, feature fallback, experiments/results/backtest and
  synthetic flags, rate limiting, and end-to-end saved-text/xgboost/credsent_xgb
  artifact export with `/predict` success/default/invalid/missing cases and a
  guard that requests never train or mutate files), plus Phase 5
  artifact-export assertions. The only warnings are PyTorch's unrelated CUDA
  capability notices.
- Local smoke checks on ignored outputs:
  - Real config: `phase6-btc-api` (`xgboost`, setting A, real BTC market data)
    exports artifacts and serves `POST /predict` at `2026-12-31T23:00:00Z`
    with `synthetic_demo=false`; `/prices`, `/features`, `/experiments`,
    `/experiments/phase5-btc-real/results` and
    `/backtest/phase5-btc-real` return stored data. `/sentiment` and setting
    B/C predictions remain `503` because approved real posts/FinBERT scores
    and `hourly_features.parquet` do not exist; the older pre-Phase-6
    `phase5-btc-real` run has no saved models and returns `503` on `/predict`
    until retrained.
  - Demo config: `phase6-demo-api` (`xgboost`, setting A, clearly labelled
    synthetic demo BTC data) exports artifacts and serves `POST /predict` with
    `synthetic_demo=true`; `/prices` and the saved `phase5-demo-matrix`
    results/backtest endpoints return demo data flagged synthetic. These are
    pipeline smoke checks only and never research evidence.

## Engagement limitation and delisted-asset recording

- **Engagement fallback metadata.** Section 15 requires items without a
  usable engagement snapshot to use engagement factor `1` and to record the
  limitation in run metadata. Every fold now computes
  `engagement_snapshot_diagnostics` over its scored posts and stores the
  summary under each fold's `bot_stats.engagement_snapshots`
  (`snapshot_usable`, `snapshot_missing`, `snapshot_after_bar_close`,
  `fallback_to_one`, `fallback_share`, and per-source counts). A snapshot is
  usable only when `engagement_collected_at_utc <= bar_close` where
  `bar_close = floor(timestamp_utc, 1h) + 1h`; missing snapshots and snapshots
  collected after prediction time both trigger the factor-1 fallback.
  `run_metadata.json` aggregates unique per-coin/fold diagnostics under
  `data_limitations.engagement_snapshots` and `report.md` / `report.json`
  surface the same limitation. When only setting A runs, the section records
  `evaluated: false` because no post rows entered the features.
- **Delisted assets.** `data.delisted_coins` is a validated (uppercase,
  unique) configuration list, empty in the shipped real and demo configs
  because the team has not supplied delisted symbols. It is preserved in the
  config snapshot, recorded under `asset_universe.delisted_coins` in
  `run_metadata.json`, and shown in the report instead of silently dropping
  delisted assets. Evaluation still runs only the configured `data.coins`;
  this field records the universe decision for survivorship-bias transparency.
  Tests cover config validation, metadata recording, and report rendering.

## Initial integration testing (2027-01-02)

- **Configuration and frequency.** Shipped `config/config.yaml` uses six coins
  (`BTC`, `ETH`, `SOL`, `BNB`, `XRP`, `DOGE`) on `4h` bars with a 12-month
  history window. Shared helpers in `src/cryptoverse/utils/frequency.py`
  convert wall-clock durations (`vol_window_hours`, response/decay horizons) to
  bars and annualize Sharpe by `sqrt(365 * 24 / freq_hours)`. Artifact and
  schema names remain unchanged, and `1h` behavior is preserved and tested.
- **Source statuses.** `src/cryptoverse/ingest/status.py` reports
  `working`/`disabled`/`awaiting_credentials`/`mock`/`error` per source. CLI
  `ingest`, research `GET /health` and backend `GET /health` expose per-source
  statuses; missing credentials or broken config produce status/error output
  without crashing. Current shipped states: Binance `working`, news `working`,
  Reddit `mock`, X `disabled` (zero budget), Telegram `disabled` placeholder.
- **News integration.** Four public RSS feeds are enabled and feed names are
  stored as `author_id` for attribution/trust. Offline tests cover XML parsing,
  coin extraction/attribution, append-only deduplication, TF-IDF near-duplicate
  clustering/novelty, trust resolution, sentiment scoring through the existing
  pipeline and per-feed failure status. A live public smoke check on 2027-01-02
  fetched real recent items from all four feeds without error.
- **Reddit/X/Telegram compliance.** Reddit mock mode is deterministic,
  explicitly labelled and network-free; the official OAuth path remains
  unchanged. X remains disabled with zero budget and no handles; no paid
  requests are made. Telegram is a disabled no-network placeholder.
- **Verification record.** `docs/integration_testing.md` holds the full
  first-to-last record, commands, test results, live public Binance/RSS smoke
  counts and remaining blockers. Those live smoke items are real public data
  used only to verify plumbing, not research findings.

## Things not claimed

No research findings are claimed. Real bot labels, real FinBERT sentiment
scores, real settings B/C results, real ablations and real ETH/SOL settings
B/C results are not claimed; only clearly labelled synthetic demo runs exercise
the complete Phase 5 matrix. Real BTC/ETH/SOL setting A runs on real Binance
market data are pipeline verification only. All thresholds and model
parameters remain starting guesses from the prompt. Phase 1 verified real
Binance OHLCV ingestion and market feature generation; Phases 2-3 verify the
social/news pipeline only with synthetic fixtures/demo data until approved
real sources, labels and FinBERT dependencies are in place; Phase 4-5 verify
models on real BTC/ETH/SOL setting A and synthetic demo BTC/ETH/SOL A/B/C. The Phase 6 FastAPI layer
only serves stored outputs and saved-model smoke predictions (no production
auth, persistent rate limiting or live data); it is not a deployed service
and adds no research findings. Optional conformal interval coverage on real
setting-A data is a pipeline diagnostic, not evidence of calibrated
uncertainty or improved forecasts. CRSF-Net is implemented and tested only on
labelled synthetic fixtures/demo data; no real CRSF-Net or settings B/C result
is claimed.
