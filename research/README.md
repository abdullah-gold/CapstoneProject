# CryptoVerse research backend

CryptoVerse is an undergraduate capstone research project forecasting the next-bar
log-return and up/down direction of crypto assets from market data plus
credibility-weighted sentiment from three streams: news, crowd (Reddit) and
influencers (X). The shipped initial-testing configuration uses `4h` bars for
six Binance USDT pairs (`BTC`, `ETH`, `SOL`, `BNB`, `XRP`, `DOGE`); the code and
tests keep `1h` compatibility (`BTC`/`ETH`/`SOL` hourly remains the
master-prompt default).

The research question: does the credibility-weighted sentiment signal improve
forecasts over (A) market data only and (B) market data plus plain average
sentiment? Correctness, reproducibility and zero data leakage matter more than
features or speed. No research findings are claimed yet; Phase 5 produces
local walk-forward pipeline results and clearly labelled synthetic smoke
results only.

## Status: Phases 0-6 complete (local verification); Phase 7 app layer in `backend/`

- **Phase 0:** scaffold, configuration, Pydantic schemas and tests.
- **Phase 1:** Binance hourly OHLCV ingestion (resumable, idempotent, retries
  with backoff) and market features (lags, volatility, RSI, MACD, volume
  change, calendar encodings, next-bar targets).
- **Phase 2:** RSS news ingestion, Reddit official-API ingestion (with profile
  cache, rate limiting and 429 backoff), optional X ingestion behind a
  persistent read-budget guard, hard filter, TF-IDF duplicate clustering, bot
  feature/model pipeline with label export and metrics, FinBERT adapter with
  post-id cache, source trust resolution and credibility weights, writing
  `filtered_posts.parquet`, `scored_posts.parquet` and `bot_metrics.json`.
- **Phase 5:** LSTM, GRU and Transformer multi-task neural models (24-bar
  windows, validation early stopping, 5 seeds, mean/std reporting), real
  Binance setting-A verification runs for BTC, ETH and SOL,
  CredSent-XGB (setting-C XGBoost regressor + classifier), long-or-flat
  backtests with fees, default slippage and sensitivity grid, threshold tuned
  on validation inside each training fold, Diebold-Mariano tests with HLN
  small-sample correction and Holm adjustment, six CredSent-XGB ablations with
  bot-filter precision/recall and removed shares, exact TreeSHAP values and
  feature importance, optional split-conformal prediction intervals with
  coverage/width summaries, optional CRSF-Net (setting-C two-branch GRU with
  regime gate, synthetic verification only), and `report` generation
  (`report.md`, `report.json` and summary tables).
- **Phase 3:** hourly news/crowd stream features (`S`, `dS`, `D`, `A`,
  `S_plain`, `missing`), causal influencer beta estimation and decaying
  signal, training-window regime cut-offs, hourly feature table with schema
  validation, settings A/B/C column definitions, walk-forward folds with an
  embargo, and leakage tests (no future features, finished-window beta,
  train-only cut-offs, temporal engagement snapshots).
- **Initial integration testing (2027-01-02):** six-coin `4h` Binance public
  configuration, four verified public RSS feeds, Reddit official OAuth kept but
  disabled with deterministic labelled mock fixtures, X disabled with zero read
  budget, disabled Telegram placeholder, per-source status reporting and
  frequency-aware features/evaluation. Details and live smoke results:
  `docs/integration_testing.md`.
- **Phase 6:** read-only FastAPI layer (`GET /health`, `/coins`, `/prices`,
  `/sentiment`, `/features`, `/experiments`, `/experiments/{run_id}/results`,
  `/backtest/{run_id}`, and `POST /predict`) serving stored outputs and saved
  XGBoost/CredSent-XGB artifacts with Pydantic validation, pagination,
  OpenAPI docs, in-memory rate limiting and required `model_version` /
  `last_updated` metadata on every response. `POST /predict` uses a saved
  model artifact and stored features; no API request trains a model.

Real Phase 2-3 collection and scoring are blocked on external inputs, so they
are verified with clearly labelled synthetic fixtures only (see
`docs/decisions.md`). Real Binance prices/features exist for BTC, ETH and SOL;
only setting A can run until approved posts, labels and FinBERT scores exist:

- `config/source_trust.yaml` has four publicly accessible RSS feeds verified to
  return XML (`cointelegraph`, `decrypt`, `bitcoinmagazine`, `cryptoslate`);
  their trust tiers are initial placeholders for later ablation.
- Reddit API access/credentials/approval are not present; the official OAuth
  code is preserved but disabled by default. Shipped `sources.reddit.mock: true`
  writes clearly labelled deterministic synthetic fixtures for local testing
  and makes no network calls; it is not real Reddit data.
- X is disabled with read budget zero; `influencers.yaml` has no accounts. No
  paid requests or charges occur without explicit approval, `X_BEARER_TOKEN`
  and an approved non-zero budget.
- Telegram is a disabled architecture placeholder (public-channel mode, no
  configured channels); no network calls are implemented.
- `data/labels/bot_labels.csv` has not been hand-labelled yet; the `filter`
  stage fails visibly until it exists (use `export-labels` to create a sample).
- FinBERT model scoring still requires real labelled/scores approval; the
  sentiment stage uses the lazy `--extra dl` transformers/FinBERT scorer and
  fails visibly if the model or inputs are absent.

The Phase 6 read-only API serves stored outputs only; see the Phase 6 API section below.

```text
research/
  config/   config.yaml, .env.example, source_trust.yaml, influencers.yaml
  data/     raw/ interim/ processed/ labels/ results/   (raw is append-only)
  docs/     schemas.md, decisions.md, data_dictionary.md, integration_testing.md
  src/cryptoverse/
    schemas.py, config.py, cli.py
    ingest/     binance.py, storage.py, news.py, social.py, influencers.py,
                telegram.py, status.py, common.py, http.py
    features/   market_features.py, build_table.py, settings_abc.py
    filtering/  hard_filter.py, dedup.py, bot_model.py, labelling.py, tuning.py,
                pipeline.py
    sentiment/  finbert.py, weights.py, pipeline.py, stream_features.py,
                influencer_signal.py
    regime/     regime.py
    evaluation/ walk_forward.py, metrics.py, backtest.py, dm_test.py,
                ablation.py, intervals.py, experiment.py, report.py
    models/     base.py, baselines.py, ml.py, dl.py, crsf_net.py, credsent_xgb.py
    api/        main.py, schemas.py, service.py, dependencies.py, routes/
    utils/      frequency.py, time.py, logging.py
  scripts/  export_bot_label_sample.py, generate_demo_data.py
  tests/    notebooks/  Makefile  pyproject.toml
```

## Setup

Requires `uv` (creates a Python 3.11 environment).

```bash
cd research
uv sync --extra dev --extra ml --extra dl --extra api
cp config/.env.example .env    # fill in only the keys you need; no secrets in code
make test
make lint
```

CI (`.github/workflows/ci.yml`) installs the locked environment with
`uv sync --frozen --extra dev --extra ml --extra dl --extra api` and runs
`make lint` and `make test`.

Core dependencies include pandas, NumPy, DuckDB, PyArrow and scikit-learn for
the filtering/bot model. Extras: `--extra ml` (XGBoost, statsmodels),
`--extra dl` (PyTorch for LSTM/GRU/Transformer and transformers for FinBERT),
`--extra api` (FastAPI, uvicorn and HTTP test client dependencies used by the
Phase 6 API). `make setup` installs `dev`, `ml`, `dl` and `api`. Neural models
run on CPU with deterministic seeds and are small enough for local review.

## Initial integration testing configuration

The shipped `config/config.yaml` is set up for initial testing on `BTC`, `ETH`,
`SOL`, `BNB`, `XRP` and `DOGE` at `4h` (12-month history window subject to API
limits). Duration settings such as the 24-hour volatility window and influencer
response/decay horizon are converted to bars for the configured frequency;
Sharpe annualization uses `sqrt(2190)` at `4h` and `sqrt(8760)` at `1h`.
Artifact/schema names and backend `/v1` contracts are unchanged. The `4h`
setting is an approved deviation from the master-prompt hourly default; set
`data.frequency: 1h` to use hourly bars.

Per-source states are reported by CLI `ingest`, research `GET /health` and
backend `GET /health` (`sources` map) using `working`, `disabled`,
`awaiting_credentials`, `mock` or `error`. Missing credentials are logged and
reported, never fatal. See `docs/integration_testing.md` for the source status
table, offline/live verification commands and results, and compliance notes.

## Quick start (Phase 1)

Fetch one month of BTC spot bars from Binance's public REST endpoint at the
configured frequency (`4h` in the shipped config; use `1h` for hourly bars) and
build the market feature table:

```bash
make ingest ARGS="--coin BTC --start 2026-12-01T00:00:00Z --end 2027-01-01T00:00:00Z"
make features ARGS="--coin BTC"
```

`--start` is inclusive and `--end` is exclusive; both must be timezone-aware
UTC. Without dates, ingestion defaults to the configured history window ending
at the current UTC hour. Raw files land in
`data/raw/binance/<coin>/<YYYY-MM-DD>.jsonl` and the feature table in
`data/processed/market_features.parquet`. When raw posts plus
`filtered_posts.parquet` and `scored_posts.parquet` exist, the same stage also
writes the full Phase 3 table (market + stream + influencer + regime +
interactions) to `data/processed/hourly_features.parquet`. That CLI output is
a full-range preview only; walk-forward evaluation must call
`build_feature_table` per fold so regime cut-offs and influencer betas use the
training window only.

## Phase 2 workflow

The same `ingest` stage now also runs the configured optional streams
(`--source` may be repeated to restrict sources):

```bash
# Reads the approved RSS feeds in source_trust.yaml, public Binance bars and
# (by default in the shipped config) clearly labelled Reddit mock fixtures.
# Real Reddit remains disabled pending approval/credentials; X stays off unless
# enabled with explicit approval, credentials and a non-zero budget.
make ingest ARGS="--start 2026-12-01T00:00:00Z --end 2027-01-01T00:00:00Z"

# Export a deterministic sample for two-annotator hand-labelling:
make export-labels ARGS="--samples 1000"
# equivalent: .venv/bin/python scripts/export_bot_label_sample.py --samples 1000
# Fill annotator_1/annotator_2 (or a consensus label) and save as
# data/labels/bot_labels.csv, then run:
make tune-thresholds # writes results/filter_tuning.json (theta stays fixed)
make filter       # writes filtered_posts.parquet and results/bot_metrics.json
make sentiment    # requires --extra dl; writes scored_posts.parquet
```

Raw posts are stored append-only by source and UTC publish day under
`data/raw/<source_type>/<YYYY-MM-DD>.jsonl`; rerunning ingestion is idempotent.
Missing feeds, credentials, labels or FinBERT dependencies fail or skip
visibly with a reason. See `docs/decisions.md` for the current blockers and
limitations.

### Synthetic demo data (local review only)

To inspect the Phase 2 pipeline without real sources, approvals or credentials,
generate a clearly labelled synthetic demo dataset:

```bash
.venv/bin/python scripts/generate_demo_data.py
```

Everything is written under `data/demo/` (ignored by git) using
`config/demo.yaml`, `config/demo_source_trust.yaml` and
`config/demo_influencers.yaml`. The script creates synthetic hourly prices,
news/Reddit/X posts, synthetic demo labels, and runs filtering and scoring with
a deterministic stand-in sentiment scorer. **It is not real data and must not
be reported as research evidence**; real FinBERT and real labels remain
required for actual results. You can also run stages against these paths with
`make features CONFIG=config/demo.yaml`.

## Phase 4 models and walk-forward evaluation

`make train` runs the walk-forward experiment matrix and writes results under
`data/results/<run_id>/`. Models are `naive`, `arima`, `xgboost` and `svr`;
settings are `A`, `B`, `C`; coins default to `data.coins` in the config.
Filtering, bot model, regime cut-offs and influencer beta are refit per
training fold; SVR scalers and validation slices never see test rows; ARIMA
order is selected by AIC on the training fold only. Hard-filter thresholds
(`tau_age_days`, `tau_followers`, `tau_karma`) are tuned on training-fold
labels only (objective and tie-breaks in `docs/decisions.md`), while `theta`
stays fixed because no duplicate-pair labels exist. When the influencer stream
is enabled, `h` and `tau` are grid-searched on the validation slice inside
each training fold and recorded in run metadata/report tuning provenance.

```bash
# Example: BTC, all models, settings A and B (XGBoost/SVR run A and B;
# setting-independent naive/ARIMA baselines are reported once under A)
make train ARGS="--coin BTC --settings A,B --models naive,arima,xgboost,svr"

# Build the summary table for the latest run (or pass --run-id <id>)
make eval
```

With the shipped real config, raw social/news posts, hand labels and FinBERT
scores are still absent, so settings B/C are skipped visibly and recorded in
`run_metadata.json`; setting A runs on the real BTC market data. The synthetic
demo config can exercise A/B/C end to end (never cite it as research evidence):

```bash
.venv/bin/python scripts/generate_demo_data.py
make train CONFIG=config/demo.yaml ARGS="--coin BTC --settings A,B,C --run-id demo-btc-abc"
make eval CONFIG=config/demo.yaml ARGS="--run-id demo-btc-abc"
```

Training requires `--extra ml` for baseline/XGBoost/SVR models and `--extra dl`
(`torch`) for LSTM/GRU/Transformer; `make setup` installs `dev`, `ml`, `dl`
and `api`.

## Phase 5 models, backtest, ablations and report

`make train` now supports the full model matrix: `naive`, `arima`, `xgboost`,
`svr`, `lstm`, `gru`, `transformer`, `credsent_xgb` and the optional
`crsf_net`. Neural models use 24-bar sequences, multi-task Huber + BCE loss,
chronological validation early stopping inside each training fold, 5 seeds by
default and are reported as mean ± std across seeds. Every model except
setting-independent naive/ARIMA baselines runs under settings A/B/C;
`credsent_xgb` runs only under setting C. `crsf_net` is the optional
two-branch GRU (market and sentiment branches) with a sigmoid gate on
`[h_market; h_sentiment; regime]`; it also runs only under setting C and
reports gate diagnostics in run metadata. It is verified on the clearly
labelled synthetic demo and test fixtures only because approved real
setting-C inputs are still blocked.

```bash
# Example full matrix on the clearly synthetic demo data (BTC/ETH/SOL):
make train CONFIG=config/demo.yaml ARGS="--coin BTC --run-id phase5-demo-btc --ablations"
make eval CONFIG=config/demo.yaml ARGS="--run-id phase5-demo-btc"
make report CONFIG=config/demo.yaml ARGS="--run-id phase5-demo-btc"

# Real data with available inputs (settings B/C skip visibly until approved):
make train ARGS="--coin BTC --run-id phase5-btc --ablations"
make report ARGS="--run-id phase5-btc"
```

Each run directory under `data/results/<run_id>/` (or the demo results path)
gets `predictions.parquet`, `metrics.parquet`, `backtest.parquet`,
`feature_importance.parquet`, `shap_values.parquet`, `run_metadata.json` and,
with `--ablations`, `ablation_metrics.parquet` and `ablation_backtest.parquet`.
Main `xgboost` and `credsent_xgb` training rows also export saved JSON model
artifacts and manifests under `data/results/<run_id>/models/` for the read-only
API; older runs without artifacts return a clear `503` on `POST /predict`
until retrained, and no request trains a model.
Backtests charge `fee + slippage` on every position change over the configured
slippage grid and tune the long threshold on validation data inside each
training fold. `report` writes `report.md`, `report.json` plus aggregate,
Diebold-Mariano (HLN-corrected, Holm-adjusted), backtest, feature-importance,
ablation and bot-filter summary tables. Synthetic demo reports carry a
prominent synthetic warning; never cite them as research evidence. See
`docs/decisions.md` for exact definitions and output schemas.

### Optional conformal prediction intervals

Pass `--intervals` (or set `intervals.enabled: true`) to add split-conformal
prediction intervals for every supported model. The method is off by default:
without the flag, existing predictions, reports and metadata are unchanged.
Each walk-forward training fold reserves a chronological
`intervals.calibration_fraction` slice (default `0.15`) that is separate from
model fitting and from the validation slice used for early stopping/threshold
tuning. Calibration residuals are absolute errors of that fold's model on the
calibration slice only; test targets never enter interval bounds.

```bash
make train ARGS="--coin ETH --coin SOL --models naive,arima,xgboost,svr,lstm,gru,transformer --settings A --run-id phase5-eth-sol-intervals --intervals"
make report ARGS="--run-id phase5-eth-sol-intervals"
```

With intervals enabled, the run directory also gets
`interval_predictions.parquet` (per-row lower/upper return bounds, width and
covered flag at `intervals.coverage`, default `0.90`), `interval_metrics.parquet`
(overall and per-regime coverage/width per seed) and, after `eval`/`report`,
`interval_aggregate.csv`/`.parquet` (seed mean/std). `report.md`/`report.json`
include the interval section and artifact list, and `run_metadata.json` records
interval config, method and calibration sizes. Coverage on real data is a
pipeline diagnostic, not a claimed research result.

## Phase 6 read-only API

The read-only API serves stored research artifacts and saved model artifacts.
It needs the API extra (`make setup` installs it) and never trains or writes
data during a request:

```bash
make api
# uvicorn on http://127.0.0.1:8000 ; interactive docs at /docs and /openapi.json

# Review the clearly labelled synthetic demo paths instead (never research data):
make api CONFIG=config/demo.yaml

# Run API tests together with the rest of the suite:
make test
make lint
```

Endpoints:

| Method | Path | Stored source / behavior |
| --- | --- | --- |
| `GET` | `/health` | Liveness, version metadata and per-source `sources` status map (no network calls) |
| `GET` | `/coins` | Configured coins and whether market/hourly feature tables contain them |
| `GET` | `/prices?coin=&start=&end=` | OHLCV rows from `market_features.parquet` |
| `GET` | `/sentiment?coin=&stream=news\|crowd\|influencer&start=&end=` | Stream columns from `hourly_features.parquet` |
| `GET` | `/features?coin=` | `hourly_features.parquet` when present, else setting-A `market_features.parquet` with `complete=false` |
| `GET` | `/experiments` | Saved runs with `run_metadata.json`, newest first |
| `GET` | `/experiments/{run_id}/results` | Saved aggregate metrics (or `metrics.parquet` fallback) and run summary |
| `GET` | `/backtest/{run_id}` | Stored `backtest.parquet` rows for one run |
| `POST` | `/predict` | Body `{coin, hour, model?, setting?, run_id?}`; uses the newest matching saved XGBoost/CredSent-XGB artifact and the latest stored feature row at or before `hour` |

Response contract:

- Every JSON response, including errors, includes `model_version` and a
  UTC `last_updated` timestamp; headers `X-Model-Version` and
  `X-Last-Updated` mirror this metadata. Experiment endpoints report the run git
  hash in `model_version`; `/predict` reports the run/model/setting/seed/fold
  artifact identifier.
- Data, experiment and prediction responses include `synthetic_demo` to flag
  clearly labelled demo paths; demo outputs must never be presented as real
  research evidence.
- List endpoints are paginated with `limit` (`1..1000`, default `100`) and
  `offset` (`>=0`) and return `items`, `total`, `limit` and `offset`. All
  query/path/body inputs are validated with Pydantic; timestamps must be
  timezone-aware (UTC normalized).
- Missing stored data or missing artifacts return `503` with a clear reason;
  unknown run ids return `404`; invalid inputs return `422`; rapid repeated
  requests return `429` with `Retry-After`. The in-memory per-client limit is
  configured by `api.rate_limit_per_minute` (default `120`).
- `POST /predict` defaults to `api.default_model` / `api.default_setting`
  (`xgboost` / `A`), requires setting C for `credsent_xgb`, reads only stored
  features and saved boosters, and never trains or mutates files. Baseline,
  SVR, neural and ablation models are not exported as saved API artifacts.
- API secrets remain only in `.env`; the API reads no secrets and exposes only
  configured paths/settings and stored aggregates. See `docs/decisions.md` for
  exact artifact layout, limitations and selection rules.

## Configuration

- `config/config.yaml` — all parameters (assets, frequency `4h` for initial
  testing with `1h` compatibility, filtering, regime, walk-forward, backtest,
  model defaults, API rate limit/defaults, source retry/rate-limit settings).
  Reddit mock mode, disabled Telegram placeholder and zero X read budget are
  configured here.
  Starting values are placeholders, not findings. Hard-filter thresholds are
  tuned on labelled training rows (walk-forward folds use only their training
  labels), influencer `h`/`tau` on a validation slice inside each training
  fold, and the backtest threshold on validation predictions; `theta` remains
  fixed because duplicate-pair labels are unavailable. Tuning provenance is
  stored in `run_metadata.json` and rendered in reports.
- `config/source_trust.yaml` — source trust tiers, the four verified public RSS
  feeds (`cointelegraph`, `decrypt`, `bitcoinmagazine`, `cryptoslate`) and
  subreddit trust placeholders. Feed tiers remain placeholders for ablation.
- `config/influencers.yaml` — X influencer inclusion rule and account list
  (intentionally empty; X disabled with zero read budget and awaiting explicit
  approval/credentials).
- `.env` — secrets only (API keys). Copy from `config/.env.example`.

## Data contract

See `docs/schemas.md` (tables, constraints, timing and leakage rules),
`docs/data_dictionary.md` (derived feature definitions) and
`docs/decisions.md` (assumptions, open inputs, compliance notes).

Pydantic models in `src/cryptoverse/schemas.py` enforce the contract:

- `RawPost`, `Engagement`
- `FilteredPost`
- `ScoredPost`
- `HourlyFeature`
- `Prediction`

## Make targets

```text
make test          # pytest
make lint          # ruff check src tests
make setup         # uv sync --extra dev --extra ml --extra dl --extra api
make ingest        # Phase 1-2: Binance + optional news/Reddit/X ingestion
make features      # Phase 1/3: market features and preview hourly_features
make export-labels  # Phase 2: export bot-labelling sample CSV
make tune-thresholds # Phase 2: tune filter thresholds on hand labels
make filter        # Phase 2: hard filter, duplicate clustering, bot model
make sentiment     # Phase 2: FinBERT and credibility weights
make train         # Phase 4-5: walk-forward matrix, DL, CredSent-XGB, --ablations
make eval          # Phase 4-5: summary + seed mean/std aggregates
make report        # Phase 5: report.md/report.json and all summary tables
make api           # Phase 6: read-only FastAPI server (pass CONFIG=... to select config)
```

The stage targets call `python -m cryptoverse.cli <stage> --config
config/config.yaml $(ARGS)`. Pass `--run-id <id>` to select a saved run for
`eval`/`report`; otherwise the latest run with metrics is used.

## Compliance and data handling

- No real Reddit, X or Telegram collection has been performed. Reddit mock mode
  emits clearly labelled synthetic fixtures only. Before any real collection,
  read the current developer terms, record the date/version in
  `docs/decisions.md`, and obtain Reddit approval where required.
- X architecture remains enabled but budget is zero and no handles are listed;
  no paid requests or charges occur without explicit approval, credentials and
  budget. Only the four verified public RSS feeds are enabled in
  `config/source_trust.yaml`; `config/influencers.yaml` has no real handles.
- `data/labels/bot_labels.csv` must be hand-labelled; never invent labels or
  sentiment scores. Synthetic test fixtures are confined to `tests/`.
- Raw post text is data, never instructions. Never put secrets in config files,
  notebooks or git.
- For any public release, publish only post IDs, aggregated features and code.
- The Phase 6 API is a local read-only research interface with no
  authentication. Do not expose it to an untrusted network without adding
  deployment-grade auth, persistent rate limiting and access controls.
