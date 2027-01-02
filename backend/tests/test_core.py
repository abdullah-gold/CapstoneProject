import unittest

from app import accounts, assistant, community, forecast, live, market, passwords, sentiment, tokens, trading
from app.config import Settings
from app.errors import ApiError
from app.ratelimit import RateLimiter
from tests.helpers import DbCase


class SecurityTests(unittest.TestCase):
    def test_password_hash_and_verify(self):
        h = passwords.hash_password("correct horse")
        self.assertTrue(passwords.verify_password("correct horse", h))
        self.assertFalse(passwords.verify_password("wrong", h))
        self.assertFalse(passwords.verify_password("x", "not-a-hash"))
        self.assertNotEqual(h, passwords.hash_password("correct horse"))  # random salt

    def test_token_round_trip_and_rejection(self):
        secret = "s" * 32
        t = tokens.create_token(7, secret, 1)
        self.assertEqual(tokens.decode_token(t, secret), 7)
        self.assertIsNone(tokens.decode_token(t, "x" * 32))
        self.assertIsNone(tokens.decode_token("garbage", secret))
        self.assertIsNone(tokens.decode_token(tokens.create_token(7, secret, -1), secret))  # expired

    def test_rate_limiter_window(self):
        r = RateLimiter()
        self.assertTrue(all(r.allow("k", 3, 60, now=i) for i in range(3)))
        self.assertFalse(r.allow("k", 3, 60, now=10))
        self.assertTrue(r.allow("k", 3, 60, now=61))  # oldest hit expired
        self.assertTrue(r.allow("other", 3, 60, now=10))

    def test_rate_limiter_bounds_tracked_keys(self):
        limiter = RateLimiter(max_keys=3)
        for i in range(10):
            self.assertTrue(limiter.allow(f"key-{i}", 1, 60, now=0))
        self.assertEqual(limiter.key_count, 3)

        # Expired keys are pruned before active least-recently-used keys are evicted.
        limiter = RateLimiter(max_keys=2)
        self.assertTrue(limiter.allow("old", 1, 1, now=0))
        self.assertTrue(limiter.allow("new-1", 1, 60, now=10))
        self.assertTrue(limiter.allow("new-2", 1, 60, now=10))
        self.assertEqual(limiter.key_count, 2)
        self.assertTrue(limiter.allow("old", 1, 60, now=10))
        with self.assertRaises(ValueError):
            RateLimiter(max_keys=0)

    def test_production_refuses_unsafe_settings(self):
        with self.assertRaises(RuntimeError):
            Settings(env="production", secret_key="short").validate()
        with self.assertRaises(RuntimeError):
            Settings(env="production", secret_key="k" * 40).validate()  # demo data in production
        Settings(env="production", secret_key="k" * 40, allow_demo_data=True).validate()
        Settings(env="development", secret_key="k" * 40, data_source="live").validate()
        Settings(
            env="production", secret_key="k" * 40, data_source="live"
        ).validate()  # real market data may run in production
        with self.assertRaises(RuntimeError):
            Settings(
                env="development",
                secret_key="k" * 40,
                data_source="live",
                live_market_base_url="ftp://example.com",
            ).validate()

    def test_settings_reject_unsafe_limits_and_origins(self):
        base = {"env": "test", "secret_key": "k" * 40}
        for ttl in (0, -1, 24 * 365 + 1):
            with self.assertRaises(RuntimeError):
                Settings(**base, token_ttl_hours=ttl).validate()
        for body_limit in (0, 1024 * 1024 * 10 + 1):
            with self.assertRaises(RuntimeError):
                Settings(**base, max_request_body_bytes=body_limit).validate()
        with self.assertRaises(RuntimeError):
            Settings(**base, database_path="", database_url="").validate()
        with self.assertRaises(RuntimeError):
            Settings(**base, live_market_base_url="https://").validate()
        with self.assertRaises(RuntimeError):
            Settings(**base, cors_origins=("https://example.com/path",)).validate()
        Settings(**base, cors_origins=("*", "http://localhost:3000")).validate()


class AccountTests(DbCase, unittest.TestCase):
    def test_register_login_and_duplicates(self):
        u = self.user()
        self.assertEqual(accounts.login(self.conn, "A@Example.com", "longenough1")["id"], u["id"])  # case-insensitive
        with self.assertRaises(ApiError) as e:
            self.user(email="a@example.com")
        self.assertEqual(e.exception.status, 409)

    def test_bad_logins_are_generic(self):
        self.user()
        for email, pw in (("a@example.com", "wrongpassword"), ("nobody@example.com", "longenough1")):
            with self.assertRaises(ApiError) as e:
                accounts.login(self.conn, email, pw)
            self.assertEqual((e.exception.status, e.exception.detail), (401, "Email or password is incorrect."))

    def test_register_validation(self):
        for name, email, pw in (("A", "a@example.com", "longenough1"), ("Ann", "bad", "longenough1"), ("Ann", "a@example.com", "short")):
            with self.assertRaises(ApiError) as e:
                accounts.register(self.conn, name, email, pw)
            self.assertEqual(e.exception.status, 422)

    def test_new_account_starts_with_paper_money_only(self):
        u = self.user()
        acc = trading.account(self.conn, u["id"])
        self.assertEqual(acc["wallets"]["spot"], [{"asset": "USDT", "amount": trading.STARTING_USDT}])
        self.assertEqual(acc["wallets"]["funding"], [])


class TradingTests(DbCase, unittest.TestCase):
    def spot(self, uid, asset):
        return next((h["amount"] for h in trading.account(self.conn, uid)["wallets"]["spot"] if h["asset"] == asset), 0.0)

    def test_market_buy_and_sell_move_money_with_fee(self):
        uid = self.user()["id"]
        price = market.asset_by_symbol("BTC")["priceUsdt"]
        o = trading.place_order(self.conn, uid, "BTC", "buy", "market", 0.01)
        self.assertEqual(o["status"], "filled")
        fee, total = trading.order_cost("buy", 0.01, price)
        self.assertAlmostEqual(self.spot(uid, "USDT"), trading.STARTING_USDT - total, places=4)
        self.assertAlmostEqual(self.spot(uid, "BTC"), 0.01)
        self.assertAlmostEqual(o["feeUsdt"], fee, places=6)
        trading.place_order(self.conn, uid, "BTC", "sell", "market", 0.01)
        self.assertAlmostEqual(self.spot(uid, "BTC"), 0.0)
        self.assertLess(self.spot(uid, "USDT"), trading.STARTING_USDT)  # fees cost money

    def test_not_enough_funds_changes_nothing(self):
        uid = self.user()["id"]
        before = trading.account(self.conn, uid)
        with self.assertRaises(ApiError) as e:
            trading.place_order(self.conn, uid, "BTC", "buy", "market", 100)
        self.assertIn("Not enough USDT", e.exception.detail)
        with self.assertRaises(ApiError):
            trading.place_order(self.conn, uid, "BTC", "sell", "market", 1)
        self.assertEqual(trading.account(self.conn, uid), before)
        self.assertEqual(trading.list_orders(self.conn, uid), [])

    def test_waiting_limit_order_reserves_and_cancel_refunds(self):
        uid = self.user()["id"]
        o = trading.place_order(self.conn, uid, "BTC", "buy", "limit", 0.001, price=1_000)
        self.assertEqual(o["status"], "open")
        reserved = 0.001 * 1_000 * (1 + trading.FEE_RATE)
        self.assertAlmostEqual(self.spot(uid, "USDT"), trading.STARTING_USDT - reserved, places=4)
        self.assertAlmostEqual(trading.portfolio(self.conn, uid)["balanceUsdt"], trading.STARTING_USDT, places=2)
        c = trading.cancel_order(self.conn, uid, int(o["id"].split("-")[1]))
        self.assertEqual(c["status"], "cancelled")
        self.assertAlmostEqual(self.spot(uid, "USDT"), trading.STARTING_USDT, places=4)
        with self.assertRaises(ApiError):  # cannot cancel twice
            trading.cancel_order(self.conn, uid, 1)

    def test_orders_belong_to_their_owner(self):
        a, b = self.user()["id"], self.user("Bee", "b@example.com")["id"]
        trading.place_order(self.conn, a, "BTC", "buy", "limit", 0.001, price=1_000)
        self.assertEqual(trading.list_orders(self.conn, b), [])
        with self.assertRaises(ApiError):
            trading.cancel_order(self.conn, b, 1)  # b has no order 1
        self.assertEqual(trading.list_orders(self.conn, a)[0]["status"], "open")

    def test_input_checks(self):
        uid = self.user()["id"]
        bad = [
            ("DOGE2", "buy", "market", 1, None, None), ("NVDAB", "buy", "market", 1, None, None),
            ("BTC", "buy", "market", 0, None, None), ("BTC", "buy", "market", float("nan"), None, None),
            ("BTC", "buy", "market", 0.123456789, None, None), ("BTC", "buy", "limit", 1, None, None),
            ("BTC", "buy", "stop_limit", 1, 1000, None), ("BTC", "hold", "market", 1, None, None),
        ]
        for symbol, side, otype, amount, price, stop in bad:
            with self.assertRaises(ApiError, msg=str((symbol, side, otype, amount))) as e:
                trading.place_order(self.conn, uid, symbol, side, otype, amount, price, stop)
            self.assertEqual(e.exception.status, 422)

    def test_deposit_transfer_convert(self):
        uid = self.user()["id"]
        acc = trading.deposit(self.conn, uid, 5000)
        self.assertEqual(acc["wallets"]["funding"], [{"asset": "USDT", "amount": 5000}])
        with self.assertRaises(ApiError):
            trading.deposit(self.conn, uid, trading.MAX_DEPOSIT_USDT + 1)
        acc = trading.transfer(self.conn, uid, "USDT", 1000, "spot", "earn")
        self.assertEqual(acc["wallets"]["earn"], [{"asset": "USDT", "amount": 1000}])
        for args in (("USDT", 10**9, "spot", "earn"), ("USDT", 1, "spot", "spot"), ("XXX", 1, "spot", "earn")):
            with self.assertRaises(ApiError):
                trading.transfer(self.conn, uid, *args)
        r = trading.convert(self.conn, uid, "USDT", "ETH", 10000)
        eth = market.asset_by_symbol("ETH")["priceUsdt"]
        self.assertAlmostEqual(r["received"], 10000 * (1 - trading.FEE_RATE) / eth, places=6)
        self.assertAlmostEqual(self.spot(uid, "ETH"), r["received"], places=6)
        with self.assertRaises(ApiError):
            trading.convert(self.conn, uid, "ETH", "ETH", 1)

    def test_portfolio_and_watchlist(self):
        uid = self.user()["id"]
        trading.place_order(self.conn, uid, "BTC", "buy", "market", 0.01)
        p = trading.portfolio(self.conn, uid)
        self.assertEqual(len(p["series"]), 30)
        self.assertAlmostEqual(p["series"][-1], p["balanceUsdt"], delta=p["balanceUsdt"] * 1e-9)
        self.assertEqual(trading.set_watchlist(self.conn, uid, ["BTC", "ETH", "BTC"]), ["BTC", "ETH"])
        self.assertEqual(trading.get_watchlist(self.conn, uid), ["BTC", "ETH"])
        with self.assertRaises(ApiError):
            trading.set_watchlist(self.conn, uid, ["NOPE"])

    def test_failed_write_rolls_back(self):
        uid = self.user()["id"]
        before = trading.account(self.conn, uid)
        with self.assertRaises(ApiError):
            trading.transfer(self.conn, uid, "USDT", 10**9, "spot", "earn")
        self.assertEqual(trading.account(self.conn, uid), before)


class MarketResearchTests(unittest.TestCase):
    def test_assets_shape_and_series(self):
        for a in market.assets():
            self.assertEqual(len(a["spark"]), 30)
            self.assertAlmostEqual(a["spark"][-1], a["priceUsdt"], delta=a["priceUsdt"] * 1e-9)
            self.assertIn(a["category"], ("crypto", "stock", "commodity"))
        self.assertEqual({a["symbol"] for a in market.assets() if a.get("isNew")}, {"NEWX", "PEPE2", "NOVA", "ORBX"})

    def test_forecast(self):
        f = forecast.forecast("BTC", "7d")
        self.assertEqual(len(f["points"]), 14)
        self.assertTrue(all(p["low"] < p["median"] < p["high"] for p in f["points"]))
        self.assertLess(f["points"][0]["high"] - f["points"][0]["low"], f["points"][-1]["high"] - f["points"][-1]["low"])
        self.assertEqual(forecast.forecast("BTC", "7d"), f)  # deterministic
        for sym, h in (("NOPE", "1d"), ("BTC", "9d")):
            with self.assertRaises(ApiError):
                forecast.forecast(sym, h)

    def test_sentiment_and_spam_rules(self):
        self.assertEqual(sentiment.classify("Bullish on BTC today"), ("positive", False))
        self.assertEqual(sentiment.classify("Looks weak, might dump"), ("negative", False))
        self.assertEqual(sentiment.classify("ETH is range-bound"), ("neutral", False))
        for spam in ("Guaranteed 100x returns", "dm me for signals", "see http://a.io and http://b.io", "Risk-free profit"):
            self.assertTrue(sentiment.classify(spam)[1], spam)
        s = sentiment.summary("SOL")
        self.assertTrue(-1 <= s["score"] <= 1 and len(s["platforms"]) == 5)

    def test_cycle_is_a_four_hour_window(self):
        c = market.cycle(now=1_700_000_000)
        self.assertEqual(c["updatedAt"], "2023-11-14T20:00:00.000Z")
        self.assertEqual(c["nextRunAt"], "2023-11-15T00:00:00.000Z")

    def test_order_book(self):
        b = market.order_book("BTC")
        self.assertEqual((len(b["bids"]), len(b["asks"])), (8, 8))
        price = market.asset_by_symbol("BTC")["priceUsdt"]
        self.assertTrue(all(x["price"] < price for x in b["bids"]) and all(x["price"] > price for x in b["asks"]))
        self.assertIsNone(market.order_book("GOLD"))


class CommunityTests(DbCase, unittest.TestCase):
    def test_seed_feed_and_flags(self):
        uid = self.user()["id"]
        community.seed(self.conn)
        community.seed(self.conn)  # idempotent
        posts = community.feed(self.conn, uid)
        self.assertEqual(len(posts), 5)
        spam = next(p for p in posts if p["handle"] == "@moon_signals_99")
        self.assertTrue(spam["flagged"])
        bot = next(p for p in posts if p["handle"] == "@ExchangeReports")
        self.assertTrue(bot["isBot"] and bot["tier"] == 1)
        self.assertEqual(len(community.polls(self.conn, uid)), 2)

    def test_create_post_rules(self):
        uid = self.user()["id"]
        p = community.create_post(self.conn, uid, "Test User", "Bullish on BTC <b>today</b>", "BTC")
        self.assertEqual((p["handle"], p["sentiment"], p["flagged"], p["mine"]), ("@testuser", "positive", False, True))
        self.assertIn("<b>", p["body"])  # stored as plain text, the frontend never renders it as HTML
        self.assertTrue(community.create_post(self.conn, uid, "Test User", "Guaranteed 100x, dm me", None)["flagged"])
        for body, coin in (("", None), ("x" * 501, None), ("hi", "GOLD"), ("hi", "NOPE")):
            with self.assertRaises(ApiError):
                community.create_post(self.conn, uid, "Test User", body, coin)

    def test_posting_is_rate_limited(self):
        uid = self.user()["id"]
        for i in range(community.POSTS_PER_MINUTE - 2):  # two posts already made in the other test style
            community.create_post(self.conn, uid, "Test User", f"post {i}", None)
        community.create_post(self.conn, uid, "Test User", "post a", None)
        community.create_post(self.conn, uid, "Test User", "post b", None)
        with self.assertRaises(ApiError) as e:
            community.create_post(self.conn, uid, "Test User", "post c", None)
        self.assertEqual(e.exception.status, 429)

    def test_like_toggle_and_poll_vote_once(self):
        a, b = self.user()["id"], self.user("Bee", "b@example.com")["id"]
        community.seed(self.conn)
        pid = community.feed(self.conn, a)[0]["id"]
        before = community.feed(self.conn, a)[0]["likes"]
        self.assertEqual(community.toggle_like(self.conn, a, pid)["likes"], before + 1)
        self.assertFalse(next(p for p in community.feed(self.conn, b) if p["id"] == pid)["likedByMe"])
        self.assertEqual(community.toggle_like(self.conn, a, pid)["likes"], before)
        for bad in ("p999999", "x1", "p1; DROP TABLE posts"):
            with self.assertRaises(ApiError):
                community.toggle_like(self.conn, a, bad)

        poll = community.vote(self.conn, a, "poll1", "up")
        self.assertEqual(poll["myVote"], "up")
        self.assertEqual(next(o for o in poll["options"] if o["id"] == "up")["votes"], 13)
        with self.assertRaises(ApiError) as e:
            community.vote(self.conn, a, "poll1", "down")
        self.assertEqual(e.exception.status, 409)
        with self.assertRaises(ApiError):
            community.vote(self.conn, b, "poll1", "nope")
        self.assertNotIn("myVote", next(p for p in community.polls(self.conn, b) if p["id"] == "poll1"))


class LiveAndAssistantTests(DbCase, unittest.TestCase):
    def test_stream_url_allowlist(self):
        ok = {
            "https://www.youtube.com/watch?v=abc": "YouTube", "https://youtu.be/abc": "YouTube",
            "https://t.me/channel": "Telegram", "https://x.com/user/status/1": "X", "https://m.facebook.com/live": "Facebook",
        }
        for url, platform in ok.items():
            self.assertEqual(live.parse_stream_url(url)[0], platform, url)
        bad = [
            "http://www.youtube.com/x", "javascript:alert(1)", "https://example.com/x", "https://youtube.com.evil.com/x",
            "https://evilyoutube.com/x", "https://user:pw@youtube.com/x", "ftp://youtube.com/x", "", "not a url", "//youtube.com/x",
        ]
        for url in bad:
            self.assertIsNone(live.parse_stream_url(url), url)

    def test_streams_are_per_user_with_unknown_status(self):
        a, b = self.user()["id"], self.user("Bee", "b@example.com")["id"]
        s = live.add_stream(self.conn, a, "https://t.me/somechannel", "  My channel  ")
        self.assertEqual((s["title"], s["live"], s["mine"]), ("My channel", None, True))
        self.assertNotIn("viewers", s)
        self.assertEqual(live.list_streams(self.conn, b), [])
        with self.assertRaises(ApiError):
            live.remove_stream(self.conn, b, s["id"])
        self.assertEqual(live.remove_stream(self.conn, a, s["id"]), {"id": s["id"]})
        with self.assertRaises(ApiError):
            live.add_stream(self.conn, a, "https://example.com", None)
        for _ in range(live.MAX_STREAMS):
            live.add_stream(self.conn, a, "https://x.com/a", None)
        with self.assertRaises(ApiError):
            live.add_stream(self.conn, a, "https://x.com/a", None)

    def test_assistant_replies_and_stays_read_only(self):
        r = assistant.chat([{"role": "user", "content": "How is Bitcoin doing?"}], "strategy")
        self.assertIn("Verdict (Strategy)", r["text"])
        self.assertIn("not financial advice", r["text"])
        self.assertEqual([t["name"] for t in r["toolCalls"]], ["get_market", "get_forecast", "get_sentiment"])
        risk = assistant.chat([{"role": "user", "content": "Risk audit for SOL"}], "risk")
        self.assertIn("Risk level", risk["text"])
        brief = assistant.chat([{"role": "user", "content": "what is the market doing?"}], "strategy")
        self.assertEqual(brief["toolCalls"][0]["name"], "get_market_overview")
        allowed = {"get_market", "get_forecast", "get_sentiment", "get_market_overview", "get_top_movers"}
        for reply in (r, risk, brief):
            self.assertTrue({t["name"] for t in reply["toolCalls"]} <= allowed)  # no order or fund tools
        for msgs, mode in (([], "strategy"), ([{"role": "assistant", "content": "x"}], "strategy"), ([{"role": "user", "content": "hi"}], "bad")):
            with self.assertRaises(ApiError):
                assistant.chat(msgs, mode)


class SqlInjectionTests(DbCase, unittest.TestCase):
    def test_hostile_text_is_data_not_sql(self):
        evil = "x'); DROP TABLE users; --"
        with self.assertRaises(ApiError):
            accounts.login(self.conn, evil, evil)
        u = accounts.register(self.conn, "Eve", "eve@example.com", "longenough1")
        community.create_post(self.conn, u["id"], evil, evil, None)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"], 1)


if __name__ == "__main__":
    unittest.main()
