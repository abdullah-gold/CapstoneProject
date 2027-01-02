# Data dictionary

Definitions for derived values and column names used across the research
datasets. File formats and validation constraints are in `docs/schemas.md`.
The code supports `1h` and `4h` bars; the shipped initial-testing config uses
`4h` with six coins (`BTC`, `ETH`, `SOL`, `BNB`, `XRP`, `DOGE`), while `1h`
remains the master-prompt default and is supported. Column names such as
`volatility_24h` and `return_lag_*` are preserved for schema compatibility.

## Time and targets

- `t`: start of a bar on the configured frequency grid (`1h` or `4h`), UTC.
- `r(t) = ln(close(t) / close(t - freq))` for a completed bar; prediction target
  is `target_return = r(t + freq_bar)` (next bar's return).
- `target_direction = 1` if `target_return > 0`, else `0`.
- Bar `t` features only use posts and prices with timestamp before `t + freq`.
  This includes the bar starting at `t`, whose close is known at `t + freq`.
- Bars are first placed on a continuous configured-frequency grid; lags and
  rolling windows do not silently shorten across gaps.

## Market features (setting A)

| Feature | Definition |
| --- | --- |
| `return_lag_k` | Log return `r(t - (k - 1))` in bars; `return_lag_1 = r(t)` is the latest completed bar and `return_lag_24 = r(t - 23)` (24 bars, not necessarily 24 hours at `4h`) |
| `volatility_24h` | Population standard deviation (`ddof=0`) of log returns over the trailing wall-clock 24-hour window (`24` bars at `1h`, `6` bars at `4h`) ending at bar `t` |
| `rsi_14` | Relative Strength Index over 14 bars using Wilder smoothing (`100` in a pure uptrend, `0` in a pure downtrend) |
| `macd` | `EMA_12(close) - EMA_26(close)` |
| `macd_signal` | 9-period EMA of `macd` |
| `macd_hist` | `macd - macd_signal` |
| `volume_change` | `(volume(t) - volume(t - 1)) / volume(t - 1)`; undefined when previous volume is 0 |
| `hour_sin`, `hour_cos` | Cyclic encoding of UTC hour of day |
| `day_of_week_sin`, `day_of_week_cos` | Cyclic encoding of UTC day of week |

Return lags come from `features.return_lags_hours` in `config/config.yaml`.
Warm-up rows and bars missing any OHLCV or feature value are dropped. A bar
whose next bar is missing keeps null `target_return` and `target_direction`
instead of inventing a target. `target_direction` is null whenever
`target_return` is null.

## Filtering and sentiment

| Symbol | Definition |
| --- | --- |
| `kappa` | 1 if post passes the hard filter, else 0. Fails if account age < `tau_age` AND audience proxy < threshold (`followers < tau_followers`, Reddit: `karma < tau_karma`) |
| `cluster_id`, `cluster_size` | TF-IDF cosine near-duplicate cluster at similarity >= `theta` |
| `novelty` | `1 / cluster_size` |
| `bot_prob` | Bot model probability in `[0, 1]` |
| `p_pos`, `p_neu`, `p_neg` | FinBERT probabilities |
| `s` | `p_pos - p_neg` in `[-1, 1]` |
| `c` | `max(p_pos, p_neu, p_neg)` |
| `trust` | Source trust value from `config/source_trust.yaml` |
| `w` | `kappa * trust * (1 - bot_prob) * novelty * c * engagement_factor` |

`engagement` is the snapshot known at prediction time:
- X/other: likes + reposts + replies.
- Reddit: score + number of comments.
- When a snapshot timestamp exists, `engagement_factor = ln(1 + engagement)`;
  if the snapshot has zero engagement this factor (and therefore `w`) is 0.
- When no snapshot exists (RSS news, whose `engagement_collected_at_utc` is
  null), `engagement_factor = 1`, equivalent to the master-prompt note. If only
  a later snapshot exists relative to the prediction time, Phase 3 falls back
  to `1`. Each fold records counts under
  `bot_stats.engagement_snapshots`, and `run_metadata.json` aggregates them
  under `data_limitations.engagement_snapshots`; the report renders the same
  limitation.

## Bot model features

| Feature | Definition |
| --- | --- |
| `account_age_days` | `timestamp_utc - account_created_utc` in days (null when unknown) |
| `followers` | Account audience proxy: `followers` if provided, else `karma` (null when both unknown) |
| `follower_following_ratio` | `followers / following` when `following > 0`; equals `followers` when `following == 0`; null when `following` is unknown |
| `posts_per_hour` | Number of the author's posts in the trailing 24 hours divided by 24, computed causally up to each post |
| `link_count` | Count of `http(s)://` or `www.` URLs in `text` |
| `cashtag_count` | Count of `$TICKER` cashtags in `text` |
| `promo_count` | Count of documented promotional phrases in `bot_model.PROMO_PHRASES` |

`trust` comes from `config/source_trust.yaml`: news by feed tier, crowd by
subreddit value with fallback to `crowd.default`, influencer by
`influencer.default`. All weights are placeholder values until ablated.

## Stream features (per coin and bar, streams `news` and `crowd`)

| Feature | Definition |
| --- | --- |
| `S` | `sum(w * s) / (sum(w) + k)` over posts with timestamp < `t + freq`; 0 when no posts |
| `dS` | `S(t) - S(t - freq)` on the continuous configured-frequency grid |
| `D` | Population weighted standard deviation of `s` within the bar (disagreement) |
| `A` | `ln(1 + number of distinct cluster_id values)` after duplicate collapse (stored as `A_news`, `A_crowd`) |
| `missing` | 1 when no posts are available for that bar (`missing_news`, `missing_crowd`) |
| `S_plain` | Unweighted, unfiltered mean of `s` with no shrinkage, used only in setting B |

## Influencer signal

- `beta_j`: shrunk mean of `sign(s_e) * ln(P(response_bar) / P(t_e))` over
  influencer `j`'s posts whose response window `t_e + h` hours ended inside
  the training window, where `response_bar` is the first configured bar at or
  after `t_e + h` hours:
  `beta_shrunk = beta * n_j / (n_j + lambda)`.
- `I_influencer(t)`: sum over posts bucketed at or before bar `t` of
  `s_e * beta_j(e) * exp(-(t - bucket_e) / tau)`, where `bucket_e` is the start
  of the post's UTC bar and `tau` is in wall-clock hours. Null when influencer
  stream is off.
- Price times for beta use the configured-frequency close at the post's bar
  start and at the response bar; only response bars at or before `train_end`
  count.

## Regime

- `high-vol` if rolling 24-hour volatility (converted to bars for the
  configured frequency) exceeds the 80th percentile of the training window.
- Otherwise `bull` if rolling mean return > 0, else `bear`.
- Cut-offs are fit per fold on training data only.

## Feature settings

- `A`: market features only.
- `B`: `A` + `S_plain_news` + `S_plain_crowd`.
- `C`: `A` + `S`, `dS`, `D`, `A`, `missing` flags for both streams + `I_influencer`
  (when enabled) + `regime` + `S_*_x_*` regime interactions. When the
  influencer stream is disabled, `I_influencer` is null in the table and
  omitted from the setting-C model input columns.

## Evaluation terms

- `y_true_return`, `y_hat_return`: true and predicted next-bar log return.
- `p_up`: model probability of upward direction (for SVR/naive/ARIMA this is
  the forecast sign in `{0, 1}`; for XGBoost it is the classifier probability).
- `MAE`: `mean(|y_hat - y_true|)`.
- `RMSE`: `sqrt(mean((y_hat - y_true)^2))`.
- `SMAPE`: `100 * mean(2 * |y_hat - y_true| / (|y_true| + |y_hat|))`, with 0
  when both values are zero; a zero forecast gives 200% when `y_true != 0`.
- `directional_accuracy`: share of rows where `(y_hat > 0)` equals
  `(y_true > 0)`.
- CRSF-Net gate: `g = sigmoid(W [h_market; h_sentiment; one_hot(regime)] + b)`,
  fused hidden state `g * h_market + (1 - g) * h_sentiment`; regime codes are
  `bear=0`, `bull=1`, `high-vol=2`. Setting-C only; market and sentiment
  branch feature groups are disjoint from the regime gate input.
- Regime segments use the feature-table `regime` label for each test bar.
- Conformal interval: symmetric bounds `y_hat ± q`, where `q` is the
  split-conformal quantile of absolute calibration residuals `|y_true - y_hat|`
  on a chronological calibration slice inside the same training fold (separate
  from model fit/validation). Rank is `ceil((n_cal + 1) * target_coverage)`,
  clamped to the largest residual; `covered` is whether the test target falls
  in `[lower, upper]`. `interval_width = upper - lower`.
- `net return per bar`: `position(t - 1) * r(t) - cost * abs(position(t) - position(t - 1))`.
- Costs: fee `0.001` per trade, default slippage `0.0005`; sensitivity grid
  `[0, 0.0005, 0.001, 0.002]`.
- Sharpe annualization for 24/7 bars uses `sqrt(365 * 24 / freq_hours)`:
  `sqrt(8760)` at `1h` and `sqrt(2190)` at `4h`.

## Tuning provenance

- **Hard-filter thresholds** (`tau_age_days`, `tau_followers`, `tau_karma`):
  selected on the labelled rows available to the current fit (training fold
  only in walk-forward) by maximizing the F1 score of `kappa == 0`
  (hard-filtered post) as a prediction of `label == 1` (bot). Candidate grids
  come from `filtering.tau_*_grid` and always include the configured starting
  values. Ties prefer higher precision, then specificity, then recall, then
  thresholds closer to the configured values, with deterministic grid order as
  the final tie-break. The objective is the F1 of hard rejection against bot
  labels, not a claim that filtered posts are all bots.
- **Duplicate threshold** (`theta = filtering.duplicate_cosine_threshold`):
  kept fixed at the configured value because bot labels do not identify which
  post pairs are near-duplicates; provenance records `theta.tuned = false`
  with that reason rather than inventing duplicate-pair labels.
- **Influencer hyperparameters** (`h = influencer.response_horizon_hours`,
  `tau = influencer.decay_tau_hours`): with the influencer stream enabled,
  each training fold's chronological index is split at
  `models.validation_fraction` into an earlier fit slice and a trailing
  validation slice. Beta is estimated only from posts whose response windows
  finish by the fit slice's final bar. `(h, tau)` are chosen from
  `influencer.response_horizon_grid` (`1..6` by default) and
  `influencer.decay_tau_grid` to maximize Pearson correlation between
  `I_influencer` and validation-slice `target_return`; ties prefer values
  closest to the configured starting values. Candidate horizons with no
  eligible beta are skipped instead of scoring with an empty signal. Fewer
  than four training bars, insufficient validation targets, or no eligible
  beta fall back to configured values and record the reason.
- **Recording:** every fold stores its payload in
  `bot_stats.threshold_tuning` and `influencer_tuning`; run metadata aggregates
  them under `tuning.filter_thresholds` and `tuning.influencer`, and the report
  renders a "Tuning provenance" section with final selected values and
  fallback/disabled notices. `tune-thresholds` writes the standalone hard-filter
  selection to `data/results/filter_tuning.json` for the team to record in
  config; test targets are never passed to either tuner.
