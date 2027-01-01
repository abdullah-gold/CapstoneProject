#!/usr/bin/env python
"""Generate a clearly synthetic demo dataset for local pipeline review.

Everything this script writes is synthetic and lives under ``data/demo/``
(configured by ``config/demo.yaml``). It is not real news, Reddit, X or market
data, and its scores/metrics are demonstrations only -- never report them as
research findings.

Usage:
    .venv/bin/python scripts/generate_demo_data.py
"""

from __future__ import annotations

import math
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from cryptoverse.config import load_config, load_source_trust
from cryptoverse.features.market_features import (
    MARKET_FEATURES_FILENAME,
    compute_market_features,
    write_market_features,
)
from cryptoverse.filtering.bot_model import write_bot_metrics
from cryptoverse.filtering.pipeline import filter_posts, raw_posts_frame, write_filtered_posts
from cryptoverse.ingest.binance import binance_symbol
from cryptoverse.ingest.storage import (
    append_raw_klines,
    append_raw_posts,
    read_raw_posts,
)
from cryptoverse.schemas import RawPost
from cryptoverse.sentiment.pipeline import score_posts, write_scored_posts

ROOT = Path(__file__).resolve().parents[1]
DEMO_CONFIG_PATH = ROOT / "config" / "demo.yaml"
DEMO_ROOT = ROOT / "data" / "demo"
START = datetime(2026, 12, 2, 0, 0, tzinfo=UTC)
HOURS = 240
SEED = 20270101

NEWS_PHRASES = [
    "DEMO synthetic report: Bitcoin ETF inflows surge",
    "DEMO synthetic report: Ethereum validators approve upgrade",
    "DEMO synthetic report: Solana network activity grows",
    "DEMO synthetic report: Crypto markets face risk after selloff",
]
CROWD_HUMAN_PHRASES = [
    "DEMO Reddit discussion: Bitcoin long-term outlook",
    "DEMO Reddit discussion: Ethereum fee market analysis",
    "DEMO Reddit discussion: Solana validator economics",
]
CROWD_BOT_PHRASES = [
    "DEMO bot promo: Bitcoin 100x guaranteed airdrop click https://demo.invalid/claim $BTC",
    "DEMO bot promo: Ethereum free giveaway guaranteed https://demo.invalid/eth $ETH",
    "DEMO bot promo: Solana pump guaranteed join https://demo.invalid/sol $SOL",
]
INFLUENCER_PHRASES = [
    "DEMO synthetic analyst view: BTC momentum looks strong",
    "DEMO synthetic analyst view: ETH risk is elevated",
    "DEMO synthetic analyst view: SOL growth outlook is bullish",
]


class DemoLexiconScorer:
    """Deterministic stand-in for FinBERT, used only for synthetic demo files."""

    POSITIVE = ("surge", "approve", "grows", "strong", "bullish", "growth", "outlook")
    NEGATIVE = ("risk", "selloff", "sell", "crash", "bearish", "drop", "elevated")

    def score_texts(
        self,
        texts: list[str],
        *,
        post_ids: list[str] | None = None,
    ) -> pd.DataFrame:
        del post_ids
        rows = []
        for text in texts:
            lower = text.lower()
            score = sum(word in lower for word in self.POSITIVE) - sum(word in lower for word in self.NEGATIVE)
            if score > 0:
                probs = (0.75, 0.15, 0.10)
            elif score < 0:
                probs = (0.10, 0.15, 0.75)
            else:
                probs = (0.15, 0.70, 0.15)
            p_pos, p_neu, p_neg = probs
            rows.append(
                {
                    "p_pos": p_pos,
                    "p_neu": p_neu,
                    "p_neg": p_neg,
                    "s": p_pos - p_neg,
                    "c": max(p_pos, p_neu, p_neg),
                }
            )
        return pd.DataFrame(rows, columns=["p_pos", "p_neu", "p_neg", "s", "c"])


def _coin_for_index(index: int, coins: list[str]) -> str:
    return coins[index % len(coins)]


def _synthetic_klines(coin_index: int, symbol: str) -> list[list[object]]:
    rng = np.random.default_rng(SEED + coin_index)
    base_price = [42000.0, 2300.0, 100.0][coin_index]
    price = base_price
    klines: list[list[object]] = []
    for hour in range(HOURS):
        open_price = price
        shock = float(rng.normal(0.0, 0.004))
        close_price = open_price * math.exp(shock)
        high = max(open_price, close_price) * (1.0 + abs(float(rng.normal(0.001, 0.001))))
        low = min(open_price, close_price) * (1.0 - abs(float(rng.normal(0.001, 0.001))))
        volume = float(rng.uniform(50.0, 500.0))
        open_ms = int((START + timedelta(hours=hour)).timestamp() * 1000)
        close_ms = open_ms + 3_599_999
        klines.append(
            [
                open_ms,
                round(open_price, 6),
                round(high, 6),
                round(low, 6),
                round(close_price, 6),
                round(volume, 6),
                close_ms,
                round(volume * close_price, 6),
                100,
                round(volume * 0.5, 6),
                round(volume * close_price * 0.5, 6),
                "0",
            ]
        )
        price = close_price
    return klines


def _make_demo_posts(coins: list[str]) -> tuple[list[RawPost], dict[str, int]]:
    posts: list[RawPost] = []
    truth: dict[str, int] = {}
    collected = START + timedelta(days=HOURS / 24 + 1)
    for hour in range(0, HOURS, 3):
        timestamp = START + timedelta(hours=hour, minutes=15)
        coin = _coin_for_index(hour // 3, coins)
        feed = "demo-feed-a" if hour % 6 == 0 else "demo-feed-b"
        phrase = NEWS_PHRASES[(hour // 3) % len(NEWS_PHRASES)]
        phrase = phrase.replace("Bitcoin", coin if coin == "BTC" else "Bitcoin")
        phrase = phrase.replace("Ethereum", coin if coin == "ETH" else "Ethereum")
        phrase = phrase.replace("Solana", coin if coin == "SOL" else "Solana")
        post_id = f"demo-news-{hour:03d}-{coin}"
        posts.append(
            RawPost(
                post_id=post_id,
                timestamp_utc=timestamp,
                source_type="news",
                platform="rss",
                coin=coin,
                text=f"{phrase} demo_ref_{hour:03d}_{coin} (DEMO synthetic)",
                author_id=feed,
                account_created_utc=None,
                followers=None,
                karma=None,
                subreddit=None,
                engagement={"likes": 0, "reposts": 0, "replies": 0},
                engagement_collected_at_utc=None,
                lang="en",
                url_or_id=f"https://demo.invalid/{post_id}",
                collected_at_utc=collected,
            )
        )
        truth[post_id] = 0
        if hour % 12 == 0:
            dup_id = f"{post_id}-dup"
            posts.append(
                RawPost(
                    post_id=dup_id,
                    timestamp_utc=timestamp + timedelta(minutes=20),
                    source_type="news",
                    platform="rss",
                    coin=coin,
                    text=f"{phrase} demo_ref_{hour:03d}_{coin} (DEMO synthetic)",
                    author_id=feed,
                    account_created_utc=None,
                    followers=None,
                    karma=None,
                    subreddit=None,
                    engagement={"likes": 0, "reposts": 0, "replies": 0},
                    engagement_collected_at_utc=None,
                    lang="en",
                    url_or_id=f"https://demo.invalid/{dup_id}",
                    collected_at_utc=collected,
                )
            )
            truth[dup_id] = 0

    for index in range(80):
        hour = (index * 3) % HOURS
        timestamp = START + timedelta(hours=hour, minutes=25)
        coin = _coin_for_index(index, coins)
        is_bot = index % 4 == 0
        phrase_pool = CROWD_BOT_PHRASES if is_bot else CROWD_HUMAN_PHRASES
        phrase = phrase_pool[index % len(phrase_pool)]
        phrase = phrase.replace("Bitcoin", coin if coin == "BTC" else "Bitcoin")
        phrase = phrase.replace("Ethereum", coin if coin == "ETH" else "Ethereum")
        phrase = phrase.replace("Solana", coin if coin == "SOL" else "Solana")
        subreddit = {"BTC": "Bitcoin", "ETH": "ethereum", "SOL": "solana"}[coin]
        author = f"demo_bot_{index}" if is_bot else f"demo_human_{index}"
        created = timestamp - (timedelta(days=1 + index % 3) if is_bot else timedelta(days=400 + index))
        engagement = (
            {"likes": 1 + index % 2, "reposts": 0, "replies": 0}
            if is_bot
            else {"likes": 8 + index % 10, "reposts": 1, "replies": 2 + index % 3}
        )
        post_id = f"demo-crowd-{index:03d}-{coin}"
        posts.append(
            RawPost(
                post_id=post_id,
                timestamp_utc=timestamp,
                source_type="crowd",
                platform="reddit",
                coin=coin,
                text=f"{phrase} demo_thread_{index:03d}_{coin} (DEMO synthetic)",
                author_id=author,
                account_created_utc=created,
                followers=None,
                karma=3 if is_bot else 4000 + index,
                subreddit=subreddit,
                engagement=engagement,
                engagement_collected_at_utc=timestamp + timedelta(minutes=30),
                lang="en",
                url_or_id=f"https://demo.invalid/{post_id}",
                collected_at_utc=collected,
            )
        )
        truth[post_id] = 1 if is_bot else 0

    for index in range(40):
        hour = (index * 6) % HOURS
        timestamp = START + timedelta(hours=hour, minutes=35)
        coin = _coin_for_index(index, coins)
        phrase = INFLUENCER_PHRASES[index % len(INFLUENCER_PHRASES)]
        phrase = phrase.replace("BTC", coin if coin == "BTC" else "BTC")
        phrase = phrase.replace("ETH", coin if coin == "ETH" else "ETH")
        phrase = phrase.replace("SOL", coin if coin == "SOL" else "SOL")
        handle = f"demo_influencer_{index % 2 + 1}"
        post_id = f"demo-x-{index:03d}-{coin}"
        posts.append(
            RawPost(
                post_id=post_id,
                timestamp_utc=timestamp,
                source_type="influencer",
                platform="x",
                coin=coin,
                text=f"{phrase} demo_post_{index:03d} ${coin} (DEMO synthetic)",
                author_id=handle,
                account_created_utc=timestamp - timedelta(days=700 + index),
                followers=50000,
                following=200,
                karma=None,
                subreddit=None,
                engagement={"likes": 50 + index, "reposts": 5, "replies": 2},
                engagement_collected_at_utc=timestamp + timedelta(minutes=30),
                lang="en",
                url_or_id=f"https://demo.invalid/x/{post_id}",
                collected_at_utc=collected,
            )
        )
        truth[post_id] = 0
    return posts, truth


def _write_demo_labels(labels_path: Path, posts: list[RawPost], truth: dict[str, int]) -> pd.DataFrame:
    rows = []
    for index, post in enumerate(sorted(posts, key=lambda item: item.post_id)):
        label = truth[post.post_id]
        annotator_2 = label
        if index in {7, 23, 41}:
            annotator_2 = 1 - label
        rows.append(
            {
                "post_id": post.post_id,
                "annotator_1": label,
                "annotator_2": annotator_2,
            }
        )
    frame = pd.DataFrame(rows)
    labels_path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(labels_path, index=False)
    return frame


def main() -> int:
    if DEMO_ROOT.exists():
        shutil.rmtree(DEMO_ROOT)
    config = load_config(DEMO_CONFIG_PATH)
    base_dir = ROOT
    raw_dir = base_dir / config.data.raw_dir
    labels_path = base_dir / config.data.labels_dir / "bot_labels.csv"
    collected = START + timedelta(days=HOURS / 24 + 1)

    for coin_index, coin in enumerate(config.data.coins):
        symbol = binance_symbol(coin, config.sources.binance.quote_asset)
        klines = _synthetic_klines(coin_index, symbol)
        append_raw_klines(
            raw_dir,
            coin,
            symbol,
            config.data.frequency,
            klines,
            collected_at=collected,
        )

    posts, truth = _make_demo_posts(list(config.data.coins))
    append_raw_posts(raw_dir, posts)
    _write_demo_labels(labels_path, posts, truth)

    stored = read_raw_posts(raw_dir)
    raw_frame = raw_posts_frame(stored)
    labels = pd.read_csv(labels_path)
    filtered, model, metrics = filter_posts(raw_frame, config, labels)
    filtered_path = base_dir / config.data.processed_dir / "filtered_posts.parquet"
    write_filtered_posts(filtered, filtered_path)
    metrics_path = base_dir / config.data.results_dir / "bot_metrics.json"
    write_bot_metrics(metrics, metrics_path)

    trust = load_source_trust(base_dir / config.trust_file)
    scored = score_posts(raw_frame, filtered, trust, DemoLexiconScorer())
    scored_path = base_dir / config.data.processed_dir / "scored_posts.parquet"
    write_scored_posts(scored, scored_path)

    market_frames = []
    for coin in config.data.coins:
        rows = _synthetic_klines(
            config.data.coins.index(coin),
            binance_symbol(coin, config.sources.binance.quote_asset),
        )
        bars = pd.DataFrame(
            [
                {
                    "timestamp_utc": START + timedelta(hours=hour),
                    "open": row[1],
                    "high": row[2],
                    "low": row[3],
                    "close": row[4],
                    "volume": row[5],
                }
                for hour, row in enumerate(rows)
            ]
        )
        market_frames.append(
            compute_market_features(
                bars,
                coin=coin,
                freq=config.data.frequency,
                return_lags=config.features.return_lags_hours,
            )
        )
    market_table = pd.concat(market_frames, ignore_index=True).sort_values(["coin", "timestamp_utc"])
    market_path = base_dir / config.data.processed_dir / MARKET_FEATURES_FILENAME
    write_market_features(market_table, market_path)

    note = (
        "DEMO ONLY -- synthetic data generated by scripts/generate_demo_data.py.\n"
        "Do not cite or mix with real research data.\n"
        f"posts={len(stored)} filtered={len(filtered)} scored={len(scored)} market_rows={len(market_table)}\n"
        f"bot_selected={model.selected}\n"
    )
    (DEMO_ROOT / "README.txt").write_text(note, encoding="utf-8")
    print(note.strip())
    print(f"filtered: {filtered_path}")
    print(f"scored: {scored_path}")
    print(f"metrics: {metrics_path}")
    print(f"market features: {market_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
