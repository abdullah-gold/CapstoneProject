"""Sentiment and spam. DEMO ONLY: keyword rules, not the real models.

Replace `summary` with your sentiment pipeline output (per platform, credibility weighted) and
`classify` with your spam and bot detection. Keep the return shapes.
"""

import random
import re

from . import market
from .errors import ApiError

_SPAM = re.compile(r"guaranteed|risk[- ]?free|\b\d+x\b|dm me|message me|send (btc|eth|usdt)|whatsapp|t\.me/", re.I)
_POS = re.compile(r"bullish|rally|strong|gain|green|moon|buy", re.I)
_NEG = re.compile(r"bearish|dump|crash|weak|loss|red|sell", re.I)


def classify(body: str) -> tuple[str, bool]:
    """Returns (sentiment, flagged_as_spam)."""
    flagged = bool(_SPAM.search(body)) or len(re.findall(r"https?://", body)) >= 2
    score = (1 if _POS.search(body) else 0) - (1 if _NEG.search(body) else 0)
    return ("positive" if score > 0 else "negative" if score < 0 else "neutral"), flagged


def _clamp(x: float, lo: float, hi: float) -> float:
    return min(hi, max(lo, x))


def summary(symbol: str) -> dict:
    asset = market.asset_by_symbol(symbol)
    if not asset:
        raise ApiError(404, "Unknown asset.")
    rng = random.Random(f"sent:{symbol}")
    score = _clamp(asset["change24h"] / 12 + (rng.random() - 0.5) * 0.5, -1, 1)
    return {
        "score": round(score, 2),
        "shift3d": round((rng.random() - 0.5) * 0.4, 2),
        "flaggedPosts": int(rng.random() * 12),
        "platforms": [
            {"platform": p, "score": round(_clamp(score + (rng.random() - 0.5) * 0.5, -1, 1), 2)}
            for p in ("X", "Reddit", "YouTube", "Telegram", "News")
        ],
        "topSources": ["Exchange reports", "Analyst desks", "News outlets"],
    }


def label(score: float) -> str:
    return "positive" if score > 0.15 else "negative" if score < -0.15 else "neutral"
