# Decisions and assumptions

Date: 2027-01-01 (Phase 0)

## Scope decisions

- The research backend is a separate package in `research/` (`cryptoverse-research`).
  The existing app backend in `backend/` is left untouched. This matches the
  master prompt: research core first, app layer optional and last.
- Python 3.11 is the target interpreter (`requires-python = ">=3.11,<3.12"`),
  created with `uv` because the system default is Python 3.14.
- Phase 0 stops after docs, schemas, scaffold, config and Makefile. No ingestion,
  filtering, models or API endpoints are implemented yet.

## Assumptions for open inputs (section 20)

| # | Open input | Assumption used now | Owner must confirm |
| --- | --- | --- | --- |
| 1 | Study period / history | Most recent 12 months of hourly data, configurable | yes |
| 2 | Sources and keys | Binance public OHLCV + RSS/free news + Reddit official API; X only if a paid key and budget are approved | yes |
| 3 | Influencer list | `config/influencers.yaml` has the inclusion rule; `accounts` is empty until the team populates 10 to 20 real handles (or 20 to 50 if scope changes) | yes |
| 4 | Source trust values | Placeholder values from section 16 in `config/source_trust.yaml`; test by ablation | yes |
| 5 | Bot labels | None collected yet; `data/labels/` is empty. A labelling export script will be added in Phase 2 | yes |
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
- Reddit/X compliance: no collection happens in Phase 0. Before any
  collection, the team must read current developer terms, apply for Reddit
  access where required, and record the terms date/version here.

## API keys needed later

| Source | Keys | Status |
| --- | --- | --- |
| Binance | none for public OHLCV; optional `BINANCE_API_KEY`, `BINANCE_API_SECRET` | not set |
| Reddit | `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`, `REDDIT_USER_AGENT` after approval | not set |
| X | `X_BEARER_TOKEN` | not set; stream disabled |
| News feeds | depends on approved feed; optional `NEWS_API_KEY` | not set |

## Things not claimed

No results, metrics, data, labels or API behaviour are invented in this phase.
All thresholds and parameters are starting guesses from the prompt.
