# Data schemas

This document is the source of truth for the data contract. Matching Pydantic
models live in `src/cryptoverse/schemas.py`. Change both together and record the
reason in `docs/decisions.md`.

## Conventions

- All timestamps are ISO-8601 UTC, timezone-aware. Naive timestamps are rejected
  and aware timestamps are normalized to UTC.
- `timestamp_utc` on a bar is the bar **start** `t`. The bar covers `[t, t + freq)`
  where `freq` is the configured frequency (`1h` or `4h`; shipped initial
  testing uses `4h`).
- Features for bar `t` use only posts and prices with timestamp strictly before
  `t + freq` (information available at the close of bar `t`).
- The target of bar `t` is the return and direction of bar `t + freq` (the next
  bar).
- Coin symbols are uppercase (`BTC`, `ETH`, `SOL`, plus any configured coin).
- Unknown fields are rejected (`extra="forbid"`) so schema drift fails loudly.
- Text fields are stored verbatim and treated strictly as data, never as
  instructions.

## Storage formats

| Dataset | Format | Location | Notes |
| --- | --- | --- | --- |
| `raw_klines` | JSONL | `data/raw/binance/<coin>/<YYYY-MM-DD>.jsonl` | Append-only; daily file by UTC open time |
| `market_features` | Parquet | `data/processed/market_features.parquet` | Phase 1 subset of `hourly_features` |
| `raw_posts` | JSONL | `data/raw/<source>/<YYYY-MM-DD>.jsonl` | Append-only, never edited; `<source>` is `news`, `crowd` or `influencer`, day is UTC publish day |
| `filtered_posts` | Parquet | `data/processed/filtered_posts.parquet` | One row per raw post |
| `scored_posts` | Parquet | `data/processed/scored_posts.parquet` | One row per raw post |
| `hourly_features` | Parquet | `data/processed/hourly_features.parquet` | One row per coin and configured-frequency bar |
| `predictions` | Parquet | `data/results/predictions.parquet` | One row per prediction |

## raw_klines

One JSON object per line, appended to the file for the UTC day of the kline
`open_time`. The raw Binance 12-element kline array is stored verbatim as
`kline`; metadata is kept beside it for traceability.

| Field | Type | Definition |
| --- | --- | --- |
| `source` | string | Always `binance` |
| `symbol` | string | Trading pair, e.g. `BTCUSDT` |
| `interval` | string | Binance interval, e.g. `1h` or `4h` (shipped initial testing uses `4h`) |
| `collected_at_utc` | datetime (UTC) | When the record was fetched |
| `kline` | array | Raw Binance kline: `[open_time_ms, open, high, low, close, volume, close_time_ms, quote_volume, trades, taker_base, taker_quote, ignore]` |

Ingestion skips a kline when its `(symbol, interval, open_time)` is already
present in the target daily file, so reruns are idempotent and existing bytes
are never rewritten. Rows are read back sorted by `open_time` before feature
computation.

## raw_posts

One raw post or article. Columns marked `*` extend the base prompt schema:
collection time is required by section 19, and Reddit/X fields are required by
Part C sections 22-23 and the bot feature list.

| Field | Type | Null | Definition |
| --- | --- | --- | --- |
| `post_id` | string | no | Stable ID from the source; unique across raw files |
| `timestamp_utc` | datetime (UTC) | no | Publish time |
| `source_type` | `news \| crowd \| influencer` | no | Stream the item belongs to |
| `platform` | string | no | Source platform, e.g. `reddit`, `reddit_mock`, `rss`, `x` |
| `coin` | string | no | Mentioned asset, e.g. `BTC` |
| `text` | string | no | Verbatim post or article text |
| `author_id` | string | no | Author or outlet identifier from the source |
| `account_created_utc` | datetime (UTC) | yes | Account creation time if the platform provides it |
| `followers` | integer >= 0 | yes | Follower count (X); absent for Reddit |
| `following` | integer >= 0 | yes | Following count (X) for the follower/following ratio `*` |
| `karma` | integer >= 0 | yes | Reddit author karma `*` |
| `subreddit` | string | yes | Reddit subreddit `*` |
| `engagement` | object | no | `{likes, reposts, replies}` counts as collected |
| `engagement_collected_at_utc` | datetime (UTC) | yes | When `engagement` was snapshotted `*` |
| `lang` | string | no | Language code, English only for v1 |
| `url_or_id` | string | no | Source URL or platform ID |
| `collected_at_utc` | datetime (UTC) | no | When the record was collected `*` |

`engagement` columns: `likes`, `reposts`, `replies` (integers >= 0, default 0).
Reddit uses `likes` for post score and `replies` for comment count.

Account age for filtering is `timestamp_utc - account_created_utc`, computed at
post time, never at collection time.

Storage and identity notes:

- Files are partitioned by `source_type` and UTC publish day of
  `timestamp_utc`. A post whose `post_id` is already in that day's file is
  skipped, so reruns are idempotent and existing bytes are never rewritten.
- A single news article or social post mentioning several configured coins is
  stored as one row per coin with the coin in `post_id` (for example
  `rss:<feed>:<entry>:BTC` or `reddit:<id>:ETH`), so each coin stream gets its
  own disclosure/attention counts.
- `author_id` is the RSS feed `name` from `config/source_trust.yaml` for news
  (used for feed-level trust lookup), the Reddit username for crowd, and the X
  handle for influencers. Article bylines are not currently stored.
- `engagement_collected_at_utc` is null for RSS items because feeds do not
  provide an engagement snapshot; Reddit and X store the collection time of
  the counts. Negative Reddit scores are clamped to 0 to satisfy the
  non-negative schema. Deterministic Reddit mock fixtures use
  `platform="reddit_mock"` and `mock-reddit:` post IDs so they cannot be
  mistaken for real Reddit data.
- `lang` is `en` for configured English feeds and Reddit; X posts with a
  language other than `en` are skipped.

## filtered_posts

| Field | Type | Constraint | Definition |
| --- | --- | --- | --- |
| `post_id` | string | FK to `raw_posts` | Post identifier |
| `kappa` | 0 or 1 | | Hard-filter result: 0 means filtered out |
| `cluster_id` | string | | Near-duplicate cluster identifier |
| `cluster_size` | integer | >= 1 | Number of posts in the cluster |
| `novelty` | float | `(0, 1]` | `1 / cluster_size` |
| `bot_prob` | float | `[0, 1]` | Bot model probability |
| `flags` | list[string] | | Reason flags, e.g. `hard_filtered`, `duplicate` |

Tags: hard filter is `kappa = 0` if account age (days) < `tau_age` AND the
account's audience proxy is below threshold (`followers < tau_followers`, or
`karma < tau_karma` for Reddit). News items have no author account and are not
account-filtered; missing account fields do not prove the failure condition, so
`kappa = 1`. Duplicate clustering uses TF-IDF cosine similarity >= `theta`,
connected components, grouped by `(source_type, coin)`; `novelty = 1 /
cluster_size` so novelty sums to 1 within each cluster. Thresholds are fitted on
the labelled sample / training fold, not globally in evaluation.

## scored_posts

| Field | Type | Constraint | Definition |
| --- | --- | --- | --- |
| `post_id` | string | FK to `raw_posts` | Post identifier |
| `p_pos` | float | `[0, 1]` | FinBERT positive probability |
| `p_neu` | float | `[0, 1]` | FinBERT neutral probability |
| `p_neg` | float | `[0, 1]` | FinBERT negative probability |
| `s` | float | `[-1, 1]` | Sentiment `s = p_pos - p_neg` |
| `c` | float | `[0, 1]` | Confidence `c = max(p_pos, p_neu, p_neg)` |
| `trust` | float | `[0, 1]` | Source trust from `config/source_trust.yaml` |
| `w` | float | >= 0 | Credibility weight, see `data_dictionary.md` |

Validation enforces `s = p_pos - p_neg` and `c = max(...)` within `1e-6`.

## hourly_features

One row per coin and configured-frequency bar (`1h` or `4h`; artifact and
schema names are kept for contract compatibility). Market features are setting
A; `S_plain_*` is setting B; weighted stream features, influencer signal,
regime and interactions are setting C.

Phase 1 writes the market subset to `market_features.parquet`: keys, OHLCV,
the six `return_lag_*` columns, volatility, RSI, MACD, volume change, calendar
encodings, `target_return` and `target_direction`. The output is computed on a
continuous configured-frequency grid; warm-up rows (bar counts, e.g. the first
33 bars for default settings) and rows at missing bars are dropped.
`volatility_24h` uses the wall-clock 24-hour window converted to bars (`6` at
`4h`). `target_return` (and therefore `target_direction`) is null when the next
bar is unavailable, including the latest bar. No price or volume gaps are
filled with invented values.

| Group | Fields |
| --- | --- |
| Keys | `timestamp_utc`, `coin` |
| OHLCV | `open`, `high`, `low`, `close` (> 0), `volume` (>= 0) |
| Returns | `return_lag_1`, `return_lag_2`, `return_lag_3`, `return_lag_6`, `return_lag_12`, `return_lag_24` |
| Volatility / momentum | `volatility_24h` (>= 0), `rsi_14` in `[0, 100]`, `macd`, `macd_signal`, `macd_hist`, `volume_change` |
| Calendar | `hour_sin`, `hour_cos`, `day_of_week_sin`, `day_of_week_cos` in `[-1, 1]` |
| News stream C | `S_news` in `[-1, 1]`, `dS_news` in `[-2, 2]`, `D_news` >= 0, `A_news` >= 0, `missing_news` (bool) |
| Crowd stream C | `S_crowd` in `[-1, 1]`, `dS_crowd` in `[-2, 2]`, `D_crowd` >= 0, `A_crowd` >= 0, `missing_crowd` (bool) |
| Setting B | `S_plain_news`, `S_plain_crowd` in `[-1, 1]` |
| Influencer | `I_influencer` (float or null; null when the stream is disabled) |
| Regime | `regime`: `bull \| bear \| high-vol` |
| Interactions | `S_news_x_bull`, `S_news_x_bear`, `S_news_x_high_vol`, `S_crowd_x_bull`, `S_crowd_x_bear`, `S_crowd_x_high_vol` in `[-1, 1]` |
| Target | `target_return` (float or null), `target_direction` (0/1 or null) |

`target_direction` is validated as `1 if target_return > 0 else 0` when both are
present. Targets are null for the last bar (no next bar yet).

## predictions

| Field | Type | Definition |
| --- | --- | --- |
| `run_id` | string | Run identifier linking to metadata |
| `model` | string | Model name, e.g. `naive`, `arima`, `xgboost`, `lstm`, `transformer`, `credsent_xgb`, `crsf_net` |
| `setting` | `A \| B \| C` | Input setting |
| `coin` | string | Asset symbol |
| `fold` | integer >= 0 | Walk-forward fold index |
| `timestamp_utc` | datetime (UTC) | Feature bar `t` (decision time at close of bar `t`) |
| `y_true_return` | float | Target `r(t + 1)` |
| `y_hat_return` | float | Predicted return |
| `p_up` | float in `[0, 1]` | Predicted probability that `y(t + 1) = 1` |
| `y_true_direction` | 0 or 1 | Target direction |
| `seed` | integer | Run seed |

## interval_predictions

Written to `data/results/<run_id>/interval_predictions.parquet` only when
intervals are enabled (`--intervals` or `intervals.enabled: true`). One row per
test prediction with split-conformal bounds.

| Field | Type | Definition |
| --- | --- | --- |
| `run_id`, `model`, `setting`, `coin`, `seed`, `fold` | as in `predictions` | Identification columns |
| `timestamp_utc` | datetime (UTC) | Feature bar `t` |
| `regime` | `bull \| bear \| high-vol` | Test-bar regime label for segmentation |
| `y_true_return`, `y_hat_return` | float | Same targets/point forecasts as `predictions` |
| `lower_return`, `upper_return` | float | Symmetric conformal bounds `y_hat ± radius` |
| `interval_width` | float >= 0 | `upper_return - lower_return` |
| `covered` | boolean | Whether `lower_return <= y_true_return <= upper_return` |
| `target_coverage` | float in `(0, 1)` | Configured `intervals.coverage` |

`interval_metrics.parquet` has one row per model/setting/coin/seed and segment
(`overall`, `bull`, `bear`, `high-vol`) with `n`, empirical `coverage` and
`mean_width`. `interval_aggregate.csv`/`.parquet` averages `n`, `coverage` and
`mean_width` across seeds and includes `n_seeds` plus `_mean`/`_std` columns.
The conformal radius uses absolute residuals on that fold's chronological
calibration slice with finite-sample rank `ceil((n + 1) * coverage)` (clamped
to the largest calibration residual when the rank exceeds `n`).

## Leakage contract

These rules are enforced by tests from Phase 1 for market features and from
Phase 3 for stream features:

1. Features at bar `t` never use data with timestamp >= `t + freq` (configured bar frequency).
2. Scalers, thresholds, regime cut-offs, `beta_j`, ARIMA orders and bot-model
   training are fit on the training fold only.
3. Shifting future inputs must not change already computed past features.
4. In every fold, `max(train timestamp) + embargo < min(test timestamp)`.
5. Recomputing features from raw data truncated at `t` gives identical values
   for bar `t`.
6. Engagement uses only snapshots taken at or before prediction time; missing
   snapshots use engagement factor 1 and record the limitation.
7. Conformal calibration uses a chronological slice inside each training fold
   that is disjoint from model fitting/validation and never uses test targets.

## metrics

One row per run/model/setting/coin/seed and `segment` (`overall`, `bull`,
`bear`, `high-vol`). Written to `data/results/<run_id>/metrics.parquet`.

| Field | Type | Definition |
| --- | --- | --- |
| `run_id` | string | Run identifier linking to metadata |
| `model` | string | `naive`, `arima`, `svr`, `xgboost` (later `credsent_xgb` etc.) |
| `setting` | `A \| B \| C` | Input setting |
| `coin` | string | Asset symbol |
| `seed` | integer | Run seed |
| `segment` | string | `overall`, `bull`, `bear` or `high-vol` |
| `n` | integer >= 0 | Number of test predictions in the segment |
| `mae` | float or null | Mean absolute error of return forecast |
| `rmse` | float or null | Root mean squared error of return forecast |
| `smape` | float or null | Symmetric MAPE in percent (see data dictionary) |
| `directional_accuracy` | float or null | Sign agreement between forecast and actual return |

Empty segments retain `n = 0` with null metrics. `run_metadata.json` stores
run id, creation time, git state, seed, model/setting/coin selections, config
snapshot, skipped combinations with reasons, and per-fold details.

## API response envelope

Read-only API responses (`src/cryptoverse/api/schemas.py`) wrap stored rows with:

| Field | Type | Definition |
| --- | --- | --- |
| `model_version` | string | Serving/run/artifact version identifier |
| `last_updated` | datetime (UTC) | Timestamp of the served data/artifact or response |
| `synthetic_demo` | boolean | True when demo paths/run metadata identify synthetic data (data, experiment and prediction endpoints) |
| `items` | array | Page of records (list endpoints) |
| `total` | integer >= 0 | Total matching records before pagination |
| `limit` | integer 1..1000 | Requested page size |
| `offset` | integer >= 0 | Requested page offset |

Errors keep `model_version`, `last_updated` and a `detail` field. Endpoint-specific
payloads (`coin`, `stream`, `source`, `complete`, run metadata summary, prediction
fields) are documented in the OpenAPI schema at `/openapi.json` and `/docs`.
