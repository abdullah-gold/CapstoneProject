"""HTTP level tests. They need the web dependencies: pip install -r requirements-dev.txt"""

import os
import tempfile
import unittest

try:
    from fastapi.testclient import TestClient
except ImportError:  # pragma: no cover
    TestClient = None

from app.config import Settings
from app.middleware import TOO_LARGE_DETAIL


@unittest.skipIf(TestClient is None, "fastapi and httpx are not installed")
class HttpTests(unittest.TestCase):
    def setUp(self):
        from app.main import create_app

        self._dir = tempfile.TemporaryDirectory()
        s = Settings(env="test", secret_key="k" * 40, database_path=os.path.join(self._dir.name, "t.db"))
        self.client = TestClient(create_app(s))

    def tearDown(self):
        self._dir.cleanup()

    def signup(self, email="a@example.com"):
        r = self.client.post("/v1/auth/register", json={"name": "Test User", "email": email, "password": "longenough1"})
        self.assertEqual(r.status_code, 200, r.text)
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    def test_public_endpoints_and_headers(self):
        r = self.client.get("/v1/markets/assets")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["x-content-type-options"], "nosniff")
        self.assertEqual(r.headers["x-frame-options"], "DENY")
        self.assertEqual(r.headers["referrer-policy"], "no-referrer")
        self.assertEqual(r.headers["permissions-policy"], "camera=(), microphone=(), geolocation=()")
        self.assertEqual(r.headers["cache-control"], "public, max-age=15")
        self.assertEqual(self.client.get("/v1/trading/orderbook/BTC").status_code, 200)
        self.assertEqual(self.client.get("/health").json()["status"], "ok")

    def test_health_reports_per_source_status_without_network_calls(self):
        health = self.client.get("/health").json()
        sources = health["sources"]
        self.assertEqual(set(sources), {"binance", "news", "reddit", "influencer", "telegram"})
        for name, entry in sources.items():
            self.assertEqual(set(entry), {"status", "detail"}, name)
            self.assertEqual(entry["status"], "disabled", name)
            self.assertTrue(entry["detail"], name)
        self.assertIn("demo", sources["binance"]["detail"])
        self.assertIn("disabled", sources["reddit"]["detail"])
        self.assertIn("no paid requests", sources["influencer"]["detail"])
        self.assertIn("no network calls", sources["telegram"]["detail"])

    def test_oversized_request_bodies_are_rejected(self):
        r = self.client.post(
            "/v1/auth/register",
            json={"name": "x" * 1_100_000, "email": "big@example.com", "password": "longenough1"},
        )
        self.assertEqual(r.status_code, 413)
        self.assertEqual(r.json(), {"detail": TOO_LARGE_DETAIL})
        self.assertEqual(r.headers["x-content-type-options"], "nosniff")
        self.assertEqual(r.headers["x-frame-options"], "DENY")

        # Chunked bodies have no Content-Length; the buffered cap still applies.
        chunks = (b"x" * 600_000 for _ in range(2))
        r = self.client.post(
            "/v1/auth/register",
            content=chunks,
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(r.status_code, 413)
        self.assertEqual(r.json(), {"detail": TOO_LARGE_DETAIL})

    def test_private_endpoints_need_a_valid_token(self):
        for path in ("/v1/portfolio", "/v1/forecast/BTC", "/v1/trading/account", "/v1/community/posts", "/v1/live/streams"):
            self.assertEqual(self.client.get(path).status_code, 401, path)
            self.assertEqual(self.client.get(path, headers={"Authorization": "Bearer nope"}).status_code, 401, path)
        r = self.client.get("/v1/portfolio", headers={"Authorization": "Bearer x"})
        self.assertEqual(r.json(), {"detail": "Please sign in again."})
        self.assertEqual(r.headers["cache-control"], "no-store")

    def test_register_login_me(self):
        h = self.signup()
        self.assertEqual(self.client.get("/v1/auth/me", headers=h).json()["email"], "a@example.com")
        r = self.client.post("/v1/auth/login", json={"email": "a@example.com", "password": "wrong-password"})
        self.assertEqual((r.status_code, r.json()["detail"]), (401, "Email or password is incorrect."))
        dup = self.client.post("/v1/auth/register", json={"name": "Test User", "email": "a@example.com", "password": "longenough1"})
        self.assertEqual(dup.status_code, 409)

    def test_login_is_rate_limited(self):
        self.signup()
        codes = [self.client.post("/v1/auth/login", json={"email": "a@example.com", "password": "bad-password"}).status_code for _ in range(7)]
        self.assertEqual(codes[:5], [401] * 5)
        self.assertEqual(codes[5:], [429, 429])

    def test_trading_flow_matches_the_frontend_shapes(self):
        h = self.signup()
        r = self.client.post("/v1/trading/orders", headers=h, json={"symbol": "BTC", "side": "buy", "type": "market", "amount": 0.001})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["status"], "filled")
        self.assertNotIn("price", r.json())  # omitted, not null
        acc = self.client.get("/v1/trading/account", headers=h).json()
        self.assertIn("feeRate", acc)
        r = self.client.post("/v1/wallet/transfer", headers=h, json={"asset": "USDT", "amount": 1000, "from": "spot", "to": "earn"})
        self.assertEqual(r.json()["wallets"]["earn"][0]["amount"], 1000)
        r = self.client.post("/v1/wallet/convert", headers=h, json={"from": "USDT", "to": "ETH", "amount": 10000})
        self.assertEqual(set(r.json()), {"received", "feeUsdt"})
        r = self.client.post("/v1/trading/orders", headers=h, json={"symbol": "BTC", "side": "buy", "type": "market", "amount": 100})
        self.assertEqual(r.status_code, 422)
        self.assertIsInstance(r.json()["detail"], str)

    def test_validation_errors_are_plain_strings(self):
        h = self.signup()
        r = self.client.post("/v1/trading/orders", headers=h, json={"symbol": "btc", "side": "buy", "type": "market", "amount": -1})
        self.assertEqual(r.status_code, 422)
        self.assertIsInstance(r.json()["detail"], str)

    def test_users_cannot_see_each_others_data(self):
        a, b = self.signup("a@example.com"), self.signup("b@example.com")
        self.client.post("/v1/trading/orders", headers=a, json={"symbol": "BTC", "side": "buy", "type": "limit", "amount": 0.001, "price": 1000})
        self.assertEqual(self.client.get("/v1/trading/orders", headers=b).json(), [])
        self.assertEqual(self.client.delete("/v1/trading/orders/ORD-0001", headers=b).status_code, 404)
        s = self.client.post("/v1/live/streams", headers=a, json={"url": "https://t.me/x"}).json()
        self.assertEqual(self.client.delete(f"/v1/live/streams/{s['id']}", headers=b).status_code, 404)

    def test_forecast_assistant_community_live(self):
        h = self.signup()
        f = self.client.get("/v1/forecast/btc?horizon=7d", headers=h).json()
        self.assertEqual(f["horizon"], "7d")
        self.assertEqual(self.client.get("/v1/forecast/BTC?horizon=9d", headers=h).status_code, 422)
        r = self.client.post("/v1/assistant/chat", headers=h, json={"messages": [{"role": "user", "content": "How is Bitcoin doing?"}], "mode": "risk"})
        self.assertIn("toolCalls", r.json())
        p = self.client.post("/v1/community/posts", headers=h, json={"body": "Bullish on BTC", "coin": "BTC"}).json()
        self.assertEqual(self.client.post(f"/v1/community/posts/{p['id']}/like", headers=h).json()["likedByMe"], True)
        bad = self.client.post("/v1/live/streams", headers=h, json={"url": "javascript:alert(1)"})
        self.assertEqual(bad.status_code, 422)

    def test_docs_are_hidden_in_production(self):
        from app.main import create_app

        s = Settings(env="production", secret_key="k" * 40, allow_demo_data=True, database_path=os.path.join(self._dir.name, "p.db"))
        c = TestClient(create_app(s))
        self.assertEqual(c.get("/docs").status_code, 404)
        self.assertEqual(c.get("/openapi.json").status_code, 404)


if __name__ == "__main__":
    unittest.main()
