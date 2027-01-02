"""Phase 7 app-layer tests: PostgreSQL/TimescaleDB-ready DB, WebSocket prices, auth/trading."""

import os
import sqlite3
import tempfile
import unittest
from urllib.parse import urlparse

try:
    from fastapi.testclient import TestClient
    from starlette.websockets import WebSocketDisconnect
except ImportError:  # pragma: no cover
    TestClient = None  # type: ignore[assignment]
    WebSocketDisconnect = None  # type: ignore[assignment]

from app import accounts, community, db, live, market, prices, trading
from app.config import Settings
from app.errors import ApiError


class PriceStreamUnitTests(unittest.TestCase):
    def test_parse_symbols_defaults_and_normalizes(self):
        self.assertIn("BTC", prices.parse_symbols(None))
        self.assertEqual(prices.parse_symbols("btc, ETH,btc"), ["BTC", "ETH"])
        self.assertEqual(prices.parse_symbols(["SOL", "sol"]), ["SOL"])
        for bad in ("", ",", "NOPE", ["BTC", "NOPE"], [f"BTC{i}" for i in range(prices.MAX_SYMBOLS + 1)]):
            with self.assertRaises(ApiError) as exc:
                prices.parse_symbols(bad)
            self.assertEqual(exc.exception.status, 422)

    def test_snapshot_labels_source_and_uses_current_prices(self):
        snap = prices.snapshot(["BTC", "ETH"], demo=True)
        self.assertEqual(snap["type"], "prices")
        self.assertEqual((snap["source"], snap["demo"]), ("demo", True))
        self.assertEqual([p["symbol"] for p in snap["prices"]], ["BTC", "ETH"])
        self.assertEqual(snap["prices"][0]["priceUsdt"], market.asset_by_symbol("BTC")["priceUsdt"])
        self.assertFalse(prices.snapshot(["BTC"], demo=False)["demo"])
        self.assertTrue(snap["updatedAt"].endswith("Z"))


class SettingsPhase7Tests(unittest.TestCase):
    def test_database_target_and_validation(self):
        self.assertEqual(Settings(database_path="x.db").database_target, "x.db")
        self.assertEqual(
            Settings(database_url="postgresql://u:p@localhost/db").database_target,
            "postgresql://u:p@localhost/db",
        )
        with self.assertRaises(RuntimeError):
            Settings(env="test", secret_key="k" * 40, database_url="sqlite:///x.db").validate()
        with self.assertRaises(RuntimeError):
            Settings(env="test", secret_key="k" * 40, ws_price_interval_seconds=0).validate()
        Settings(env="test", secret_key="k" * 40, database_url="postgres://u@localhost/db").validate()

    def test_env_parsing_for_phase7_settings(self):
        keys = (
            "DATABASE_URL",
            "WS_PRICE_INTERVAL_SECONDS",
            "CORS_ORIGINS",
            "MAX_REQUEST_BODY_BYTES",
            "TOKEN_TTL_HOURS",
        )
        old = {k: os.environ.get(k) for k in keys}
        try:
            os.environ["DATABASE_URL"] = "postgresql://u@localhost/db"
            os.environ["WS_PRICE_INTERVAL_SECONDS"] = "2.5"
            os.environ["CORS_ORIGINS"] = " https://app.example.com/ , http://localhost:3000 "
            os.environ["MAX_REQUEST_BODY_BYTES"] = "250000"
            os.environ["TOKEN_TTL_HOURS"] = "24"
            s = Settings.from_env()
            self.assertEqual(s.database_url, "postgresql://u@localhost/db")
            self.assertEqual(s.ws_price_interval_seconds, 2.5)
            self.assertEqual(s.cors_origins, ("https://app.example.com", "http://localhost:3000"))
            self.assertEqual(s.max_request_body_bytes, 250000)
            self.assertEqual(s.token_ttl_hours, 24)
            os.environ["WS_PRICE_INTERVAL_SECONDS"] = "bad"
            with self.assertRaises(RuntimeError):
                Settings.from_env()
            os.environ["WS_PRICE_INTERVAL_SECONDS"] = "nan"
            with self.assertRaises(RuntimeError):
                Settings.from_env()
            os.environ["WS_PRICE_INTERVAL_SECONDS"] = "2.5"
            os.environ["TOKEN_TTL_HOURS"] = "not-an-int"
            with self.assertRaises(RuntimeError):
                Settings.from_env()
        finally:
            for key, value in old.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


class SqliteMigrationTests(unittest.TestCase):
    def test_init_is_idempotent_and_creates_migration_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "app.db")
            info = db.init(path)
            self.assertEqual((info.dialect, info.timescale), ("sqlite", False))
            db.init(path)
            conn = db.connect(path)
            try:
                versions = [r["version"] for r in conn.execute("SELECT version FROM schema_migrations").fetchall()]
                self.assertEqual(versions, ["001_init"])
                self.assertEqual(conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"], 0)
            finally:
                conn.close()

    def test_legacy_sqlite_schema_is_upgraded(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "legacy.db")
            raw = sqlite3.connect(path)
            raw.executescript(
                """
                CREATE TABLE orders(
                  user_id INTEGER NOT NULL, n INTEGER NOT NULL, symbol TEXT NOT NULL,
                  side TEXT NOT NULL, type TEXT NOT NULL, status TEXT NOT NULL,
                  amount REAL NOT NULL, price REAL, stop_price REAL, filled_price REAL,
                  fee_bdt REAL, reserve_asset TEXT, reserve_amount REAL, created_at TEXT NOT NULL,
                  PRIMARY KEY(user_id, n));
                CREATE TABLE polls(id TEXT PRIMARY KEY, question TEXT NOT NULL);
                CREATE TABLE poll_options(
                  poll_id TEXT NOT NULL, id TEXT NOT NULL, label TEXT NOT NULL,
                  votes INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(poll_id, id));
                """
            )
            raw.execute("INSERT INTO polls(id, question) VALUES('poll1', 'Q?')")
            raw.execute("INSERT INTO polls(id, question) VALUES('poll2', 'Q2?')")
            raw.execute("INSERT INTO poll_options(poll_id, id, label, votes) VALUES('poll1', 'a', 'A', 1)")
            raw.execute("INSERT INTO poll_options(poll_id, id, label, votes) VALUES('poll1', 'b', 'B', 2)")
            raw.commit()
            raw.close()

            db.init(path)
            conn = db.connect(path)
            try:
                order_cols = {r["name"] for r in conn.execute("PRAGMA table_info(orders)").fetchall()}
                self.assertIn("fee_usdt", order_cols)
                self.assertNotIn("fee_bdt", order_cols)
                poll_cols = {r["name"] for r in conn.execute("PRAGMA table_info(polls)").fetchall()}
                option_cols = {r["name"] for r in conn.execute("PRAGMA table_info(poll_options)").fetchall()}
                self.assertIn("position", poll_cols)
                self.assertIn("position", option_cols)
                options = conn.execute(
                    "SELECT id FROM poll_options WHERE poll_id='poll1' ORDER BY position, id"
                ).fetchall()
                self.assertEqual([r["id"] for r in options], ["a", "b"])
            finally:
                conn.close()


@unittest.skipIf(TestClient is None, "fastapi and httpx are not installed")
class WebSocketTests(unittest.TestCase):
    def setUp(self):
        from app.main import create_app

        self._dir = tempfile.TemporaryDirectory()
        self.settings = Settings(
            env="test",
            secret_key="k" * 40,
            database_path=os.path.join(self._dir.name, "t.db"),
            ws_price_interval_seconds=60,
        )
        self.client = TestClient(create_app(self.settings))

    def tearDown(self):
        self._dir.cleanup()

    def test_snapshot_ping_subscribe_and_errors(self):
        with self.client.websocket_connect("/v1/ws/prices?symbols=btc,ETH,btc") as ws:
            first = ws.receive_json()
            self.assertEqual(first["type"], "prices")
            self.assertEqual((first["source"], first["demo"]), ("demo", True))
            self.assertEqual([p["symbol"] for p in first["prices"]], ["BTC", "ETH"])
            self.assertEqual(first["prices"][0]["priceUsdt"], market.asset_by_symbol("BTC")["priceUsdt"])

            ws.send_json({"type": "ping"})
            self.assertEqual(ws.receive_json()["type"], "pong")

            ws.send_json({"type": "subscribe", "symbols": ["SOL"]})
            subscribed = ws.receive_json()
            self.assertEqual([p["symbol"] for p in subscribed["prices"]], ["SOL"])

            ws.send_text("not json")
            self.assertEqual(ws.receive_json()["type"], "error")

            ws.send_json({"type": "subscribe", "symbols": ["NOPE"]})
            error = ws.receive_json()
            self.assertEqual(error["type"], "error")
            self.assertIn("Unknown asset", error["detail"])

            ws.send_json({"type": "whatever"})
            self.assertEqual(ws.receive_json()["type"], "error")

    def test_invalid_initial_symbol_closes_with_policy_violation(self):
        with self.client.websocket_connect("/v1/ws/prices?symbols=NOPE") as ws:
            self.assertEqual(ws.receive_json()["type"], "error")
            with self.assertRaises(WebSocketDisconnect) as exc:
                ws.receive_json()
            self.assertEqual(exc.exception.code, 1008)

    def test_default_subscription_is_crypto_assets(self):
        with self.client.websocket_connect("/v1/ws/prices") as ws:
            symbols = [p["symbol"] for p in ws.receive_json()["prices"]]
            self.assertEqual(symbols, market.crypto_symbols())


@unittest.skipIf(TestClient is None, "fastapi and httpx are not installed")
class WebSocketIntervalTests(unittest.TestCase):
    def test_server_pushes_periodic_updates(self):
        from app.main import create_app

        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(
                env="test",
                secret_key="k" * 40,
                database_path=os.path.join(tmp, "t.db"),
                ws_price_interval_seconds=0.1,
            )
            client = TestClient(create_app(settings))
            with client.websocket_connect("/v1/ws/prices?symbols=BTC") as ws:
                first = ws.receive_json()
                second = ws.receive_json()
                self.assertEqual(first["type"], "prices")
                self.assertEqual(second["type"], "prices")
                self.assertEqual(second["prices"][0]["symbol"], "BTC")


@unittest.skipUnless(os.environ.get("TEST_DATABASE_URL"), "set TEST_DATABASE_URL to run PostgreSQL tests")
class PostgresTests(unittest.TestCase):
    def setUp(self):
        self.url = os.environ["TEST_DATABASE_URL"]
        dbname = urlparse(self.url).path.lstrip("/")
        if "test" not in dbname.lower():
            raise RuntimeError("TEST_DATABASE_URL must point to a disposable database named *test*.")
        try:
            import psycopg
        except ImportError:  # pragma: no cover
            self.skipTest("psycopg is not installed")
        admin = psycopg.connect(self.url, autocommit=True)
        try:
            admin.execute("DROP SCHEMA public CASCADE")
            admin.execute("CREATE SCHEMA public")
        finally:
            admin.close()
        self.info = db.init(self.url)
        self.assertEqual(self.info.dialect, "postgresql")
        self.conn = db.connect(self.url)

    def tearDown(self):
        self.conn.close()

    def test_auth_trading_community_and_live_on_postgres(self):
        u = accounts.register(self.conn, "Test User", "a@example.com", "longenough1")
        self.assertEqual(accounts.login(self.conn, "A@Example.com", "longenough1")["id"], u["id"])
        with self.assertRaises(ApiError) as dup:
            accounts.register(self.conn, "Other", "a@example.com", "longenough1")
        self.assertEqual(dup.exception.status, 409)

        self.assertEqual(trading.account(self.conn, u["id"])["wallets"]["spot"][0]["asset"], "USDT")
        order = trading.place_order(self.conn, u["id"], "BTC", "buy", "market", 0.01)
        self.assertEqual(order["status"], "filled")
        self.assertIn("feeUsdt", order)
        waiting = trading.place_order(self.conn, u["id"], "BTC", "buy", "limit", 0.001, price=1000)
        self.assertEqual(waiting["status"], "open")
        n = int(waiting["id"].split("-")[1])
        self.assertEqual(trading.cancel_order(self.conn, u["id"], n)["status"], "cancelled")
        self.assertEqual(trading.deposit(self.conn, u["id"], 5000)["wallets"]["funding"][0]["amount"], 5000)
        self.assertEqual(
            trading.transfer(self.conn, u["id"], "USDT", 1000, "spot", "earn")["wallets"]["earn"][0]["amount"], 1000
        )
        self.assertIn("feeUsdt", trading.convert(self.conn, u["id"], "USDT", "ETH", 10000))
        self.assertEqual(trading.set_watchlist(self.conn, u["id"], ["BTC", "ETH", "BTC"]), ["BTC", "ETH"])

        before = trading.account(self.conn, u["id"])
        with self.assertRaises(ApiError):
            trading.transfer(self.conn, u["id"], "USDT", 10**9, "spot", "earn")
        self.assertEqual(trading.account(self.conn, u["id"]), before)

        community.seed(self.conn)
        self.assertEqual([p["id"] for p in community.polls(self.conn, u["id"])], ["poll1", "poll2"])
        vote = community.vote(self.conn, u["id"], "poll1", "up")
        self.assertEqual(vote["myVote"], "up")
        self.assertEqual([o["id"] for o in vote["options"]], ["up", "down", "flat"])
        with self.assertRaises(ApiError) as again:
            community.vote(self.conn, u["id"], "poll1", "down")
        self.assertEqual(again.exception.status, 409)
        post = community.create_post(self.conn, u["id"], "Test User", "Bullish on BTC", "BTC")
        self.assertEqual((post["handle"], post["sentiment"]), ("@testuser", "positive"))
        stream = live.add_stream(self.conn, u["id"], "https://t.me/x", "X")
        self.assertEqual(live.remove_stream(self.conn, u["id"], stream["id"]), {"id": stream["id"]})
        tick_table = self.conn.execute("SELECT to_regclass('public.price_ticks') AS name").fetchone()["name"]
        self.assertEqual(tick_table, "price_ticks")

    def test_http_app_uses_postgres(self):
        from app.main import create_app

        settings = Settings(
            env="test",
            secret_key="k" * 40,
            database_url=self.url,
            seed_demo_content=False,
            ws_price_interval_seconds=60,
        )
        client = TestClient(create_app(settings))
        health = client.get("/health").json()
        self.assertEqual((health["database"], health["timescale"]), ("postgresql", self.info.timescale))
        r = client.post(
            "/v1/auth/register",
            json={"name": "Test User", "email": "http@example.com", "password": "longenough1"},
        )
        self.assertEqual(r.status_code, 200, r.text)
        headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
        order = client.post(
            "/v1/trading/orders",
            headers=headers,
            json={"symbol": "BTC", "side": "buy", "type": "market", "amount": 0.001},
        )
        self.assertEqual(order.status_code, 200, order.text)
        self.assertEqual(order.json()["status"], "filled")
        self.assertIn("feeUsdt", order.json())


if __name__ == "__main__":
    unittest.main()
