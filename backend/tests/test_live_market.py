"""Tests for the live Binance market-data source (network calls are mocked)."""

import os
import tempfile
import unittest
from unittest.mock import patch

try:
    from fastapi.testclient import TestClient
except ImportError:  # pragma: no cover
    TestClient = None  # type: ignore[assignment]

from app import live_market, market, prices
from app.config import Settings
from app.errors import ApiError


def _klines():
    # 30 hourly bars; closes rise from 100 to 129. closes[-25] is 105.
    return [
        [i * 3_600_000, "0", "0", "0", str(100 + i), "0", 0, "0", 0, "0", "0", "0"]
        for i in range(30)
    ]


def _fake_get_json(self, path, params):
    if path == "/api/v3/klines":
        return _klines()
    if path == "/api/v3/depth":
        return {
            "bids": [[f"{100 - i}", f"{i + 1}"] for i in range(8)],
            "asks": [[f"{101 + i}", f"{i + 1}"] for i in range(8)],
        }
    raise AssertionError(f"unexpected path {path}")


class LiveMarketUnitTests(unittest.TestCase):
    def tearDown(self):
        market.set_live_provider(None)

    def test_assets_spark_change_and_cache(self):
        calls = []

        def fake(self, path, params):
            calls.append((path, params))
            return _fake_get_json(self, path, params)

        with patch.object(live_market.LiveMarket, "_get_json", fake):
            provider = live_market.LiveMarket("https://example.invalid", cache_seconds=60)
            first = provider.assets()
            second = provider.assets()
        self.assertEqual([a["symbol"] for a in first], [s for s, _ in live_market.LIVE_ASSETS])
        self.assertNotIn("NEWX", [a["symbol"] for a in first])
        btc = next(a for a in first if a["symbol"] == "BTC")
        self.assertEqual(btc["priceUsdt"], 129.0)
        self.assertAlmostEqual(btc["change24h"], (129.0 / 105.0 - 1) * 100, places=4)
        self.assertEqual(len(btc["spark"]), 30)
        self.assertEqual(first, second)
        self.assertEqual(len(calls), len(live_market.LIVE_ASSETS) - 1)  # USDT is the quote unit

    def test_order_book_mapping(self):
        with patch.object(live_market.LiveMarket, "_get_json", _fake_get_json):
            provider = live_market.LiveMarket("https://example.invalid")
            book = provider.order_book("BTC")
            self.assertIsNotNone(book)
            self.assertEqual(len(book["bids"]), 8)
            self.assertEqual(book["bids"][0], {"price": 100.0, "amount": 1.0})
            self.assertEqual(book["asks"][0], {"price": 101.0, "amount": 1.0})
            self.assertIsNone(provider.order_book("USDT"))
            self.assertIsNone(provider.order_book("NEWX"))

    def test_upstream_failure_is_503_not_demo_fallback(self):
        def broken(self, path, params):
            raise OSError("offline")

        with patch.object(live_market.LiveMarket, "_get_json", broken):
            provider = live_market.LiveMarket("https://example.invalid")
            with self.assertRaises(ApiError) as exc:
                provider.asset("BTC")
            self.assertEqual(exc.exception.status, 503)

    def test_snapshot_uses_live_source_label(self):
        with patch.object(live_market.LiveMarket, "_get_json", _fake_get_json):
            market.set_live_provider(live_market.LiveMarket("https://example.invalid"))
            snap = prices.snapshot(["BTC", "ETH"], demo=False)
        self.assertEqual((snap["source"], snap["demo"]), ("live", False))
        self.assertEqual([p["symbol"] for p in snap["prices"]], ["BTC", "ETH"])
        self.assertEqual(snap["prices"][0]["priceUsdt"], 129.0)


@unittest.skipIf(TestClient is None, "fastapi and httpx are not installed")
class LiveHttpTests(unittest.TestCase):
    def setUp(self):
        from app.main import create_app

        self._dir = tempfile.TemporaryDirectory()
        self.settings = Settings(
            env="test",
            secret_key="k" * 40,
            database_path=os.path.join(self._dir.name, "live.db"),
            data_source="live",
            ws_price_interval_seconds=60,
            live_market_cache_seconds=60,
        )
        self.patch = patch.object(live_market.LiveMarket, "_get_json", _fake_get_json)
        self.patch.start()
        self.client = TestClient(create_app(self.settings))

    def tearDown(self):
        self.patch.stop()
        market.set_live_provider(None)
        self._dir.cleanup()

    def signup(self, email="live@example.com"):
        r = self.client.post(
            "/v1/auth/register",
            json={"name": "Live User", "email": email, "password": "longenough1"},
        )
        self.assertEqual(r.status_code, 200, r.text)
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    def test_public_live_market_and_webhook_prices(self):
        assets = self.client.get("/v1/markets/assets")
        self.assertEqual(assets.status_code, 200)
        self.assertEqual(len(assets.json()), len(live_market.LIVE_ASSETS))
        book = self.client.get("/v1/trading/orderbook/BTC")
        self.assertEqual(book.status_code, 200)
        self.assertEqual(book.json()["bids"][0]["price"], 100.0)
        health = self.client.get("/health").json()
        self.assertEqual(health["dataSource"], "live")
        self.assertEqual(health["sources"]["binance"]["status"], "working")
        self.assertIn("no API key", health["sources"]["binance"]["detail"])
        self.assertEqual(health["sources"]["influencer"]["status"], "disabled")
        self.assertEqual(health["sources"]["telegram"]["status"], "disabled")

        with self.client.websocket_connect("/v1/ws/prices?symbols=BTC") as ws:
            first = ws.receive_json()
            self.assertEqual((first["type"], first["source"], first["demo"]), ("prices", "live", False))
            self.assertEqual(first["prices"][0]["symbol"], "BTC")
            self.assertEqual(first["prices"][0]["priceUsdt"], 129.0)

    def test_demo_only_endpoints_return_503_in_live_mode(self):
        self.assertEqual(self.client.get("/v1/markets/overview").status_code, 503)
        self.assertEqual(self.client.get("/v1/news/top").status_code, 503)
        headers = self.signup()
        self.assertEqual(self.client.get("/v1/forecast/BTC", headers=headers).status_code, 503)
        self.assertEqual(self.client.get("/v1/sentiment/BTC", headers=headers).status_code, 503)
        chat = self.client.post(
            "/v1/assistant/chat",
            headers=headers,
            json={"mode": "risk", "messages": [{"role": "user", "content": "How is BTC?"}]},
        )
        self.assertEqual(chat.status_code, 503)

    def test_paper_trading_uses_live_price(self):
        headers = self.signup()
        order = self.client.post(
            "/v1/trading/orders",
            headers=headers,
            json={"symbol": "BTC", "side": "buy", "type": "market", "amount": 0.001},
        )
        self.assertEqual(order.status_code, 200, order.text)
        body = order.json()
        self.assertEqual((body["status"], body["filledPrice"]), ("filled", 129.0))
        self.assertAlmostEqual(body["feeUsdt"], 0.001 * 129.0 * 0.001, places=9)
        account = self.client.get("/v1/trading/account", headers=headers).json()
        self.assertEqual(account["wallets"]["spot"][0]["asset"], "USDT")

    def test_live_upstream_failure_returns_503(self):
        def broken(self, path, params):
            raise OSError("offline")

        with patch.object(live_market.LiveMarket, "_get_json", broken):
            market.set_live_provider(live_market.LiveMarket("https://example.invalid"))
            r = self.client.get("/v1/markets/assets")
        self.assertEqual(r.status_code, 503)
        self.assertIsInstance(r.json()["detail"], str)
        self.assertIn("unavailable", r.json()["detail"])


if __name__ == "__main__":
    unittest.main()
