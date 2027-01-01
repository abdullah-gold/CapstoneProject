# Decisions and assumptions

Date: 2027-01-01 (Phase 0, updated for Phases 1-4)

## Scope decisions

- The research backend is a separate package in `research/` (`cryptoverse-research`).
  The existing app backend in `backend/` is left untouched. This matches the
  master prompt: research core first, app layer optional and last.
- Python 3.11 is the target interpreter (`requires-python = ">=3.11,<3.12"`),
  created with `uv` because the system default is Python 3.14.
- Phase 0 completed docs, schemas, scaffold, config and Makefile. Phase 1 added
  Binance hourly OHLCV ingestion and market features. Phase 2 added optional
  news/Reddit/X ingestion, filtering and bot model, FinBERT scoring and
  credibility weights. Phase 3 added stream features, influencer beta/signal,
  regime labelling, the hourly feature table and settings A/B/C; models and
  the API are still pending.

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

## Phase 3 feature and leakage decisions

- **Bar timing and assignment.** Bar `t` covers `[t, t + 1h)`. A post is
  assigned to the hour bucket containing its publish time (`floor` to hour).
  Bar `t` may include posts published during that hour because the prediction
  time is the end of the bar (`t + 1h`); any post with timestamp `>= t + 1h` is
  excluded. Features are never computed from future buckets.
- **Stream formulas.** `S = sum(w*s) / (sum(w) + k)` with `w` recomputed from
  its components (`kappa * trust * (1 - bot_prob) * novelty * c` times the
  causal engagement factor) whenever those components are present. When only a
  precomputed `w` column is supplied it is used as-is because the engagement
  snapshot cannot be reconstructed. Empty hours have `S = 0`, `S_plain = 0`,
  `D = 0`, `A = 0`, `missing = true`. `D` is the population weighted standard
  deviation of `s` within the hour. `A = ln(1 + number of distinct cluster_id
  values)` (duplicates collapse to one cluster). `S_plain` is the unweighted,
  unfiltered mean of `s` including hard-filtered/bot-like posts and uses no
  shrinkage. `dS = S(t) - S(t - 1h)` is computed on a continuous hourly grid
  even when the requested index skips a bar.
- **Engagement timing.** The engagement factor is `ln(1 + likes + reposts +
  replies)` only when `engagement_collected_at_utc <= t + 1h` (prediction
  time). A missing snapshot or a snapshot taken after prediction time falls
  back to factor `1` and does not retroactively change earlier bars. This is
  the documented limitation required by section 15; the synthetic demo uses
  snapshots collected within the bar.
- **Influencer beta.** Posts are bucketed by the start of their publish hour
  `t_e`; the response is `sign(s_e) * ln(close(t_e + h) / close(t_e))` on the
  hourly close series. Only posts whose response bar satisfies `t_e + h <=
  train_end` and whose two price points exist contribute. Shrinkage is
  `mean * n_j / (n_j + lambda)`. `estimate_beta` is fitted per fold with the
  training fold end; the full-range CLI preview must not be used for
  evaluation.
- **Influencer signal.** `I(t) = sum_{buckets <= t} sum_{posts in bucket}
  s_e * beta_j * exp(-(t - bucket)/tau)`, where the bucket is the post's hour
  start. Posts in the current bar have decay age 0 relative to the bar start
  (consistent with the bar feature contract). When
  `sources.influencer.enabled` is false, `I_influencer` is null and setting C
  drops the column; all settings still build.
- **Regime cut-offs.** Rolling 24-hour log-return population std and mean
  return are computed causally. `fit_regime` takes the `q` quantile only from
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
  `svr`. Naive predicts next-hour return `0` and uses the previous completed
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
  `models.svr_c_grid` / `models.svr_epsilon_grid`. `p_up` for SVR is the
  forecast sign. XGBoost fits both a squared-error regressor and, when both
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

## Things not claimed

No research findings are claimed. Real bot labels, real sentiment scores,
real BTC settings B/C results, backtests, Diebold-Mariano tests, ablations,
DL models, CredSent-XGB, report and API behaviour are not claimed yet. All
thresholds and model parameters remain starting guesses from the prompt.
Phase 1 verified real Binance OHLCV ingestion and market feature generation;
Phase 2-3 verify the social/news pipeline only with synthetic fixtures/demo
data until approved real sources, labels and FinBERT dependencies are in
place; Phase 4 verifies models on real BTC setting A and synthetic demo A/B/C.
