"""Assistant. DEMO ONLY: a scripted template that reads the demo tools. Not a language model.

Replace `chat` with your model call. Keep it read-only: give the model data tools (market, forecast,
sentiment) and never a tool that can place orders or move funds. Return {"text", "toolCalls"}.
"""

import re

from . import forecast, market, sentiment
from .errors import ApiError

MODES = ("strategy", "risk", "sentiment")
_LABEL = {"strategy": "Strategy", "risk": "Risk", "sentiment": "Sentiment"}


def _usdt(v: float) -> str:
    return f"{v:,.0f} USDT" if v >= 1000 else f"{v:,.2f} USDT" if v >= 1 else f"{v:.6g} USDT"


def _pct(v: float) -> str:
    return f"{'+' if v >= 0 else ''}{v:.2f}%"


def _score(v: float) -> str:
    return f"{'+' if v >= 0 else ''}{v:.2f}"


def chat(messages: list[dict], mode: str) -> dict:
    if mode not in MODES:
        raise ApiError(422, "Unknown mode.")
    if not messages or messages[-1]["role"] != "user":
        raise ApiError(422, "Please send a message.")
    text = messages[-1]["content"]
    coins = [a for a in market.assets() if a["category"] == "crypto"]
    coin = next(
        (a for a in coins if re.search(rf"\b{re.escape(a['symbol'])}\b|\b{re.escape(a['name'])}\b", text, re.I)), None
    )
    return _coin_reply(coin, mode) if coin else _market_reply(coins, mode)


def _coin_reply(asset: dict, mode: str) -> dict:
    f = forecast.forecast(asset["symbol"], "1d")
    s = sentiment.summary(asset["symbol"])
    last = f["points"][-1]
    median_pct = (last["median"] / asset["priceUsdt"] - 1) * 100
    half = (last["high"] - last["low"]) / 2 / last["median"] * 100
    mood = sentiment.label(s["score"])
    plats = sorted(s["platforms"], key=lambda p: p["score"], reverse=True)
    risk = "Low" if half < 2 else "Medium" if half < 5 else "High"
    if mode == "risk":
        verdict = f"Risk level {risk}. The 1-day 80% range is about ±{half:.1f}%."
    elif mode == "sentiment":
        verdict = f"Sentiment is {mood} ({_score(s['score'])}). Strongest on {plats[0]['platform']}, weakest on {plats[-1]['platform']}."
    elif mood == "positive" and median_pct > 0:
        verdict = "Cautiously positive. Sentiment and the median forecast point the same way."
    elif mood == "negative" and median_pct < 0:
        verdict = "Cautiously negative. Sentiment and the median forecast point the same way."
    else:
        verdict = "Mixed signals. Sentiment and the forecast do not agree."
    findings = [
        f"Price {_usdt(asset['priceUsdt'])}, {_pct(asset['change24h'])} in the last 24h.",
        f"1-day forecast median {_pct(median_pct)}, 80% range {_usdt(last['low'])} to {_usdt(last['high'])}.",
        f"Sentiment {_score(s['score'])} ({mood}), 3-day shift {_score(s['shift3d'])}. {s['flaggedPosts']} flagged posts were ignored.",
        f"Forecast error (SMAPE) {f['metrics']['smapePct']:.2f}% and range coverage {f['metrics']['intervalCoveragePct']:.1f}% (demo values).",
    ]
    if mode == "risk":
        findings.insert(0, findings.pop(1))
    if mode == "sentiment":
        findings.insert(0, findings.pop(2))
    risks = [
        f"The real move can be larger than the median. The range is about ±{half:.1f}%.",
        "Forecasts refresh every 4 hours.",
        "Demo mode: these numbers are simulated, not model output.",
    ]
    body = (
        f"Verdict ({_LABEL[mode]}): {verdict}\n\nFindings:\n" + "\n".join(f"- {x}" for x in findings)
        + "\n\nRisks:\n" + "\n".join(f"- {x}" for x in risks) + "\n\nThis is analysis, not financial advice."
    )
    sym = asset["symbol"]
    return {
        "text": body,
        "toolCalls": [
            {"name": "get_market", "args": sym, "summary": "price and 24h change"},
            {"name": "get_forecast", "args": f"{sym}, 1d", "summary": "median, 80% range, metrics"},
            {"name": "get_sentiment", "args": sym, "summary": "score, shift, flagged posts, platforms"},
        ],
    }


def _market_reply(coins: list[dict], mode: str) -> dict:
    o = market.overview()
    ranked = sorted(coins, key=lambda a: a["change24h"], reverse=True)
    up, down = ranked[0], ranked[-1]
    fg = o["fearGreed"]
    body = "\n".join(
        [
            f"Verdict ({_LABEL[mode]}): Market mood is {fg['label'].lower()} ({fg['score']}/100).",
            "",
            "Findings:",
            f"- Fear and Greed index {fg['score']} ({fg['label']}). Bitcoin dominance {o['btcDominancePct']:.1f}%.",
            f"- Top gainer in 24h: {up['name']} {_pct(up['change24h'])}. Top loser: {down['name']} {_pct(down['change24h'])}.",
            "",
            "Risks:",
            "- Demo mode: these numbers are simulated.",
            "- Name a coin for a forecast and sentiment check, for example “How is Bitcoin doing?”.",
            "",
            "This is analysis, not financial advice.",
        ]
    )
    return {
        "text": body,
        "toolCalls": [
            {"name": "get_market_overview", "args": "", "summary": "Fear and Greed, dominance"},
            {"name": "get_top_movers", "args": "24h", "summary": "biggest gainer and loser"},
        ],
    }
