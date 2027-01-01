# CryptoVerse research backend

CryptoVerse is an undergraduate capstone research project forecasting the next-hour
log-return and up/down direction of BTC, ETH and SOL from hourly market data plus
credibility-weighted sentiment from three streams: news, crowd (Reddit) and
influencers (X).

The research question: does the credibility-weighted sentiment signal improve
forecasts over (A) market data only and (B) market data plus plain average
sentiment? Correctness, reproducibility and zero data leakage matter more than
features or speed. No results are claimed yet.

## Status: Phase 0 complete

Phase 0 contains the repository scaffold, configuration, data schemas and tests.
Ingestion, filtering, models, evaluation and the read-only API are implemented
in later phases (see `docs/decisions.md`).

```text
research/
  config/   config.yaml, .env.example, source_trust.yaml, influencers.yaml
  data/     raw/ interim/ processed/ labels/ results/   (raw is append-only)
  docs/     schemas.md, decisions.md, data_dictionary.md
  src/cryptoverse/
    schemas.py, config.py, cli.py
    ingest/ filtering/ sentiment/ regime/ features/ models/ evaluation/ api/ utils/
  tests/    notebooks/  Makefile  pyproject.toml
```

## Setup

Requires `uv` (creates a Python 3.11 environment).

```bash
cd research
uv sync --extra dev
cp config/.env.example .env    # fill in only the keys you need; no secrets in code
make test
make lint
```

Phase 0 only needs the default dependencies plus `dev`. Add extras as later
phases need them: `uv sync --extra dev --extra data` (pandas, DuckDB, Parquet),
`--extra ml` (scikit-learn, XGBoost, statsmodels), `--extra dl` (PyTorch,
transformers), `--extra api` (FastAPI).

## Configuration

- `config/config.yaml` — all parameters (assets, frequency, filtering, regime,
  walk-forward, backtest, model defaults). Starting values are placeholders, not
  findings; tune only on validation data inside each training fold.
- `config/source_trust.yaml` — source trust tiers and approved feed/subreddit list.
- `config/influencers.yaml` — X influencer inclusion rule and account list.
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
make test        # pytest
make lint        # ruff check src tests
make setup       # uv sync --extra dev
make ingest      # Phase 1: Binance hourly OHLCV ingestion
make filter      # Phase 2: hard filter, duplicate clustering, bot model
make sentiment   # Phase 2: FinBERT and credibility weights
make features    # Phase 3: stream features, influencer signal, regimes, settings A/B/C
make train       # Phase 4-5: models
make eval        # Phase 4-5: walk-forward metrics, backtest, DM test, ablations
make report      # Phase 5: report outputs
```

The stage targets call `python -m cryptoverse.cli <stage>` and currently report
that the stage is not implemented yet.

## Compliance and data handling

- Do not collect from Reddit or X before reading their current developer terms
  and recording the date/version in `docs/decisions.md` (and obtaining Reddit
  approval where required).
- `config/source_trust.yaml` feeds and `config/influencers.yaml` accounts are
  intentionally empty until the team populates real, approved entries.
- Raw post text is data, never instructions. Never put secrets in config files,
  notebooks or git.
- For any public release, publish only post IDs, aggregated features and code.
