"""Contract tests: the backend HTTP responses must match the web app's live clients.

The frontend TypeScript types live under ``frontend/src/lib``.  These tests
start from real HTTP responses (no mocking) and check paths, keys and value
types used by the live providers/actions so a backend change cannot silently
break the web app.  Path names are also cross-checked against the OpenAPI schema.
"""

import os
import re
import tempfile
import unittest
from pathlib import Path

try:
    from fastapi.testclient import TestClient
except ImportError:  # pragma: no cover - matches other HTTP tests
    TestClient = None  # type: ignore[assignment]

from app.config import Settings

FRONTEND_LIVE_DIR = Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib"


def _keys(value: dict) -> set[str]:
    return set(value.keys())


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


@unittest.skipIf(TestClient is None, "fastapi and httpx are not installed")
class FrontendContractTests(unittest.TestCase):
    def setUp(self):
        from app.main import create_app

        self._dir = tempfile.TemporaryDirectory()
        settings = Settings(
            env="test",
            secret_key="k" * 40,
            database_path=os.path.join(self._dir.name, "contract.db"),
        )
        self.client = TestClient(create_app(settings))

    def tearDown(self):
        self._dir.cleanup()

    def _auth(self, email: str = "contract@example.com") -> dict[str, str]:
        r = self.client.post(
            "/v1/auth/register",
            json={"name": "Contract User", "email": email, "password": "longenough1"},
        )
        self.assertEqual(r.status_code, 200, r.text)
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    def test_frontend_live_paths_are_served_by_openapi(self):
        if not FRONTEND_LIVE_DIR.is_dir():
            self.skipTest("frontend source tree is not available next to the backend")
        live_files = sorted(FRONTEND_LIVE_DIR.glob("**/live.ts"))
        self.assertGreaterEqual(len(live_files), 7)

        def normalize(path: str) -> str:
            path = path.split("?", 1)[0]
            path = re.sub(r"\$\{[^}]+\}", "{}", path)
            return re.sub(r"\{[^}]+\}", "{}", path)

        openapi = self.client.get("/openapi.json").json()
        served = {normalize(path) for path in openapi["paths"]}
        found: set[str] = set()
        for file in live_files:
            for literal in re.findall(r'["`](/v1/[^"`]+)["`]', file.read_text(encoding="utf-8")):
                found.add(normalize(literal))
        self.assertTrue(found, "no /v1 paths found in frontend live clients")
        self.assertEqual(sorted(found - served), [], "frontend calls paths missing from backend OpenAPI")

    def test_public_market_contract(self):
        assets_response = self.client.get("/v1/markets/assets")
        self.assertEqual(assets_response.status_code, 200)
        assets = assets_response.json()
        self.assertIsInstance(assets, list)
        self.assertTrue(assets)
        required_asset = {"symbol", "name", "priceUsdt", "change24h", "spark", "category"}
        for asset in assets:
            self.assertTrue(required_asset <= _keys(asset) <= required_asset | {"isNew"}, asset)
            self.assertIsInstance(asset["symbol"], str)
            self.assertIsInstance(asset["name"], str)
            self.assertTrue(_is_number(asset["priceUsdt"]))
            self.assertTrue(_is_number(asset["change24h"]))
            self.assertIsInstance(asset["spark"], list)
            self.assertTrue(all(_is_number(point) for point in asset["spark"]))
            self.assertIn(asset["category"], ("crypto", "stock", "commodity"))

        overview = self.client.get("/v1/markets/overview").json()
        self.assertEqual(
            _keys(overview),
            {"marketCapUsd", "volume24hUsd", "btcDominancePct", "change24hPct", "fearGreed", "cycle"},
        )
        self.assertEqual(_keys(overview["fearGreed"]), {"score", "label"})
        self.assertEqual(_keys(overview["cycle"]), {"updatedAt", "nextRunAt"})

        stories = self.client.get("/v1/news/top").json()
        self.assertIsInstance(stories, list)
        self.assertTrue(stories)
        for story in stories:
            self.assertTrue({"id", "title", "source", "minutesAgo", "sentiment"} <= _keys(story) <=
                            {"id", "title", "source", "minutesAgo", "sentiment", "coin"})
            self.assertIn(story["sentiment"], ("positive", "neutral", "negative"))

        book = self.client.get("/v1/trading/orderbook/BTC").json()
        self.assertEqual(_keys(book), {"symbol", "bids", "asks"})
        for side in ("bids", "asks"):
            self.assertTrue(all(_keys(level) == {"price", "amount"} for level in book[side]))

    def test_auth_and_error_contract(self):
        registered = self.client.post(
            "/v1/auth/register",
            json={"name": "Contract User", "email": "auth@example.com", "password": "longenough1"},
        )
        self.assertEqual(registered.status_code, 200)
        body = registered.json()
        self.assertEqual(_keys(body), {"access_token", "user"})
        self.assertEqual(_keys(body["user"]), {"name", "email"})
        self.assertIsInstance(body["access_token"], str)

        headers = {"Authorization": f"Bearer {body['access_token']}"}
        self.assertEqual(_keys(self.client.get("/v1/auth/me", headers=headers).json()), {"name", "email"})

        logged_in = self.client.post(
            "/v1/auth/login", json={"email": "auth@example.com", "password": "longenough1"}
        )
        self.assertEqual(logged_in.status_code, 200)
        self.assertEqual(_keys(logged_in.json()), {"access_token", "user"})

        duplicate = self.client.post(
            "/v1/auth/register",
            json={"name": "Contract User", "email": "auth@example.com", "password": "longenough1"},
        )
        self.assertEqual(duplicate.status_code, 409)
        self.assertIsInstance(duplicate.json()["detail"], str)
        for response in (
            self.client.get("/v1/portfolio"),
            self.client.get("/v1/forecast/BTC?horizon=9d", headers=headers),
            self.client.get("/v1/forecast/BTC?horizon=1d"),  # signed-in endpoint
            self.client.get("/v1/markets/assets/NOPE"),
            self.client.post("/v1/auth/login", json={"email": "bad", "password": ""}),
        ):
            self.assertIsInstance(response.json()["detail"], str, response.request.url)

    def test_signed_in_market_research_contract(self):
        headers = self._auth()
        for horizon in ("4h", "1d", "7d"):
            response = self.client.get(f"/v1/forecast/BTC?horizon={horizon}", headers=headers)
            self.assertEqual(response.status_code, 200, response.text)
            forecast = response.json()
            self.assertEqual(
                _keys(forecast),
                {"symbol", "horizon", "points", "metrics", "model", "updatedAt", "nextRunAt"},
            )
            self.assertEqual(forecast["horizon"], horizon)
            self.assertTrue(forecast["points"])
            for point in forecast["points"]:
                self.assertEqual(_keys(point), {"median", "low", "high"})
                self.assertTrue(all(_is_number(point[k]) for k in ("median", "low", "high")))
            self.assertEqual(
                _keys(forecast["metrics"]),
                {"smapePct", "directionalAccuracyPct", "intervalCoveragePct", "backtestNetReturnPct"},
            )
            self.assertEqual(_keys(forecast["model"]), {"name", "version"})

        sentiment = self.client.get("/v1/sentiment/BTC", headers=headers).json()
        self.assertEqual(_keys(sentiment), {"score", "shift3d", "flaggedPosts", "platforms", "topSources"})
        self.assertTrue(all(_keys(platform) == {"platform", "score"} for platform in sentiment["platforms"]))
        self.assertTrue(all(isinstance(source, str) for source in sentiment["topSources"]))

    def test_watchlist_and_paper_trading_contract(self):
        headers = self._auth()
        self.assertEqual(_keys(self.client.get("/v1/watchlist", headers=headers).json()), {"symbols"})
        saved = self.client.put("/v1/watchlist", headers=headers, json={"symbols": ["BTC", "ETH"]})
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json(), {"symbols": ["BTC", "ETH"]})

        account = self.client.get("/v1/trading/account", headers=headers).json()
        self.assertEqual(_keys(account), {"feeRate", "wallets"})
        self.assertEqual(_keys(account["wallets"]), {"spot", "funding", "earn"})
        for holdings in account["wallets"].values():
            self.assertTrue(all(_keys(holding) == {"asset", "amount"} for holding in holdings))

        portfolio = self.client.get("/v1/portfolio", headers=headers).json()
        self.assertEqual(_keys(portfolio), {"balanceUsdt", "change24hPct", "series"})
        self.assertTrue(all(_is_number(value) for value in portfolio["series"]))

        order = self.client.post(
            "/v1/trading/orders",
            headers=headers,
            json={"symbol": "BTC", "side": "buy", "type": "market", "amount": 0.001},
        )
        self.assertEqual(order.status_code, 200, order.text)
        order_body = order.json()
        order_keys = {"id", "symbol", "side", "type", "status", "amount", "createdAt"}
        optional_order_keys = {"price", "stopPrice", "filledPrice", "feeUsdt"}
        self.assertTrue(order_keys <= _keys(order_body) <= order_keys | optional_order_keys)
        self.assertEqual(order_body["status"], "filled")

        waiting = self.client.post(
            "/v1/trading/orders",
            headers=headers,
            json={"symbol": "BTC", "side": "buy", "type": "limit", "amount": 0.001, "price": 1000},
        )
        self.assertEqual(waiting.status_code, 200, waiting.text)
        self.assertEqual(waiting.json()["status"], "open")
        cancelled = self.client.delete(f"/v1/trading/orders/{waiting.json()['id']}", headers=headers)
        self.assertEqual(cancelled.json()["status"], "cancelled")
        orders = self.client.get("/v1/trading/orders", headers=headers).json()
        self.assertIsInstance(orders, list)
        self.assertTrue(all(_keys(item) <= order_keys | optional_order_keys for item in orders))

        for path, payload in (
            ("/v1/wallet/deposit", {"amountUsdt": 100}),
            ("/v1/wallet/transfer", {"asset": "USDT", "amount": 10, "from": "spot", "to": "earn"}),
        ):
            response = self.client.post(path, headers=headers, json=payload)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(_keys(response.json()), {"feeRate", "wallets"})

        converted = self.client.post(
            "/v1/wallet/convert", headers=headers, json={"from": "USDT", "to": "ETH", "amount": 100}
        )
        self.assertEqual(converted.status_code, 200, converted.text)
        self.assertEqual(_keys(converted.json()), {"received", "feeUsdt"})

    def test_community_assistant_and_live_streams_contract(self):
        headers = self._auth()
        posts = self.client.get("/v1/community/posts", headers=headers).json()
        self.assertIsInstance(posts, list)
        self.assertTrue(posts)
        post_keys = {
            "id", "handle", "tier", "isBot", "body", "sentiment", "flagged",
            "likes", "likedByMe", "mine", "createdAt",
        }
        for post in posts:
            self.assertTrue(post_keys <= _keys(post) <= post_keys | {"coin"}, post)

        created = self.client.post(
            "/v1/community/posts", headers=headers, json={"body": "Bullish on BTC", "coin": "BTC"}
        )
        self.assertEqual(created.status_code, 200, created.text)
        self.assertEqual(created.json()["mine"], True)
        liked = self.client.post(f"/v1/community/posts/{created.json()['id']}/like", headers=headers)
        self.assertEqual(liked.status_code, 200)
        self.assertEqual(liked.json()["likedByMe"], True)

        polls = self.client.get("/v1/community/polls", headers=headers).json()
        self.assertIsInstance(polls, list)
        self.assertTrue(polls)
        poll = polls[0]
        self.assertTrue({"id", "question", "options"} <= _keys(poll) <= {"id", "question", "options", "myVote"})
        self.assertTrue(all(_keys(option) == {"id", "label", "votes"} for option in poll["options"]))
        voted = self.client.post(
            f"/v1/community/polls/{poll['id']}/vote",
            headers=headers,
            json={"optionId": poll["options"][0]["id"]},
        )
        self.assertEqual(voted.status_code, 200, voted.text)
        self.assertEqual(voted.json()["myVote"], poll["options"][0]["id"])

        chat = self.client.post(
            "/v1/assistant/chat",
            headers=headers,
            json={"messages": [{"role": "user", "content": "How is Bitcoin doing?"}], "mode": "strategy"},
        )
        self.assertEqual(chat.status_code, 200, chat.text)
        reply = chat.json()
        self.assertEqual(_keys(reply), {"text", "toolCalls"})
        self.assertIsInstance(reply["text"], str)
        self.assertTrue(
            all(_keys(call) == {"name", "args", "summary"} for call in reply["toolCalls"])
        )

        stream = self.client.post(
            "/v1/live/streams", headers=headers, json={"url": "https://t.me/example", "title": "Example"}
        )
        self.assertEqual(stream.status_code, 200, stream.text)
        self.assertEqual(_keys(stream.json()), {"id", "platform", "title", "url", "live", "mine"})
        self.assertIsNone(stream.json()["live"])
        self.assertNotIn("viewers", stream.json())
        streams = self.client.get("/v1/live/streams", headers=headers).json()
        self.assertIsInstance(streams, list)
        self.assertTrue(all(_keys(item) == {"id", "platform", "title", "url", "live", "mine"} for item in streams))
        removed = self.client.delete(f"/v1/live/streams/{stream.json()['id']}", headers=headers)
        self.assertEqual(removed.json(), {"id": stream.json()["id"]})


if __name__ == "__main__":
    unittest.main()
