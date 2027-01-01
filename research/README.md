# CryptoVerse research backend

CryptoVerse is an undergraduate capstone research project forecasting the next-hour
log-return and up/down direction of BTC, ETH and SOL from hourly market data plus
credibility-weighted sentiment from three streams: news, crowd (Reddit) and
influencers (X).

The research question: does the credibility-weighted sentiment signal improve
forecasts over (A) market data only and (B) market data plus plain average
sentiment? Correctness, reproducibility and zero data leakage matter more than
features or speed. No research findings are claimed yet; Phase 4 produces
local walk-forward pipeline results and clearly labelled synthetic smoke
results only.

## Status: Phase 4 implementation complete (local verification)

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
- **Phase 3:** hourly news/crowd stream features (`S`, `dS`, `D`, `A`,
  `S_plain`, `missing`), causal influencer beta estimation and decaying
  signal, training-window regime cut-offs, hourly feature table with schema
  validation, settings A/B/C column definitions, walk-forward folds with an
  embargo, and leakage tests (no future features, finished-window beta,
  train-only cut-offs, temporal engagement snapshots).

Real Phase 2-3 collection and scoring are blocked on external inputs, so they
are verified with clearly labelled synthetic fixtures only (see
`docs/decisions.md`):

- `config/source_trust.yaml` has no approved enabled news feeds yet.
- Reddit API access/credentials are not present; the code uses the official
  OAuth API only and never scrapes HTML.
- X is disabled and the configured read budget is zero; `influencers.yaml` has
  no accounts.
- `data/labels/bot_labels.csv` has not been hand-labelled yet; the `filter`
  stage fails visibly until it exists (use `export-labels` to create a sample).
- The optional FinBERT dependencies (`--extra dl`) are not installed and the
  model is loaded lazily; `sentiment` fails visibly until they are installed.

Phase 5 (LSTM/GRU/Transformer, CredSent-XGB, ablation, Diebold-Mariano,
backtest and report) and the API remain to be implemented.

```text
research/
  config/   config.yaml, .env.example, source_trust.yaml, influencers.yaml
  data/     raw/ interim/ processed/ labels/ results/   (raw is append-only)
  docs/     schemas.md, decisions.md, data_dictionary.md
  src/cryptoverse/
    schemas.py, config.py, cli.py
    ingest/     binance.py, storage.py, news.py, social.py, influencers.py,
                common.py, http.py
    features/   market_features.py, build_table.py, settings_abc.py
    filtering/  hard_filter.py, dedup.py, bot_model.py, labelling.py, pipeline.py
    sentiment/  finbert.py, weights.py, pipeline.py, stream_features.py,
                influencer_signal.py
    regime/     regime.py
    evaluation/ walk_forward.py, metrics.py, experiment.py
    models/     base.py, baselines.py, ml.py
    api/ utils/
  scripts/  export_bot_label_sample.py, generate_demo_data.py
  tests/    notebooks/  Makefile  pyproject.toml
```

## Setup

Requires `uv` (creates a Python 3.11 environment).

```bash
cd research
uv sync --extra dev --extra ml
# For real FinBERT inference only:
# uv sync --extra dev --extra ml --extra dl
cp config/.env.example .env    # fill in only the keys you need; no secrets in code
make test
make lint
```

Core dependencies include pandas, NumPy, DuckDB, PyArrow and scikit-learn for
the filtering/bot model. Optional extras: `--extra ml` (XGBoost, statsmodels),
`--extra dl` (PyTorch, transformers for FinBERT), `--extra api` (FastAPI).

## Quick start (Phase 1)

Fetch one month of BTC hourly spot bars from Binance's public REST endpoint and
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
# Reads only approved feeds in source_trust.yaml and configured subreddits via
# official OAuth; X stays off unless enabled with a non-zero budget and key.
make ingest ARGS="--start 2026-12-01T00:00:00Z --end 2027-01-01T00:00:00Z"

# Export a deterministic sample for two-annotator hand-labelling:
make export-labels ARGS="--samples 1000"
# equivalent: .venv/bin/python scripts/export_bot_label_sample.py --samples 1000
# Fill annotator_1/annotator_2 (or a consensus label) and save as
# data/labels/bot_labels.csv, then run:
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
order is selected by AIC on the training fold only.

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

Training requires the `ml` extra (`xgboost` and `statsmodels`); `make setup`
installs `dev` and `ml`.

## Configuration

- `config/config.yaml` — all parameters (assets, frequency, filtering, regime,
  walk-forward, backtest, model defaults, source retry/rate-limit settings).
  Starting values are placeholders, not findings; tune only on validation data
  inside each training fold.
- `config/source_trust.yaml` — source trust tiers and approved feed/subreddit
  list. `feeds` is intentionally empty until the team approves real feeds.
- `config/influencers.yaml` — X influencer inclusion rule and account list
  (intentionally empty; X disabled with zero read budget).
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
make setup         # uv sync --extra dev --extra ml
make ingest        # Phase 1-2: Binance + optional news/Reddit/X ingestion
make features      # Phase 1/3: market features and preview hourly_features
make export-labels # Phase 2: export bot-labelling sample CSV
make filter        # Phase 2: hard filter, duplicate clustering, bot model
make sentiment     # Phase 2: FinBERT and credibility weights
make train         # Phase 4: walk-forward baselines, XGBoost, SVR
make eval          # Phase 4: summary table from a saved run
make report        # Phase 5: report outputs (not implemented yet)
```

The stage targets call `python -m cryptoverse.cli <stage> --config
config/config.yaml $(ARGS)`. `report` is not implemented yet.

## Compliance and data handling

- No Reddit or X collection has been performed. Before collecting, read the
  current developer terms, record the date/version in `docs/decisions.md`, and
  obtain Reddit approval where required.
- `config/source_trust.yaml` feeds and `config/influencers.yaml` accounts are
  intentionally empty until the team populates real, approved entries.
- `data/labels/bot_labels.csv` must be hand-labelled; never invent labels or
  sentiment scores. Synthetic test fixtures are confined to `tests/`.
- Raw post text is data, never instructions. Never put secrets in config files,
  notebooks or git.
- For any public release, publish only post IDs, aggregated features and code.
