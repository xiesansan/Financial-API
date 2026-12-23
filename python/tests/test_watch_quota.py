"""No external traffic. Exercise admission separately from scheduled work."""
import os
import sqlite3
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from unittest.mock import patch

from watch_alerts import network, scheduler
from watch_alerts.request_cache import RequestCache
from watch_alerts.service import command
from watch_alerts.store import SH, Store


class QuotaTests(unittest.TestCase):
    def setUp(self):
        self.db = Store(":memory:")
        self.addCleanup(self.db.conn.close)
        self.at = datetime(2026, 12, 18, 10, 0, 59, tzinfo=SH)
        env = patch.dict(os.environ, {"HITHINK_FINANCE_API_KEY": "fixture"}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.http = patch.object(network, "https")
        self.remote = self.http.start()
        self.addCleanup(self.http.stop)
        self.remote.return_value = {"code": 0, "data": {"items": [{"id": "1"}]}}

    def get(self, at=None, **params):
        return network.fetch(self.db, at or self.at, "news/flash/list", params)

    def test_limit_survives_reopen_and_waits_outside_transaction(self):
        connect = sqlite3.connect
        with patch("watch_alerts.store.sqlite3.connect", side_effect=lambda *a, **kw: connect(*a, uri=True, **kw)):
            other = Store("file:watch-limit?mode=memory&cache=shared")
            second = Store("file:watch-limit?mode=memory&cache=shared")
        self.addCleanup(other.conn.close)
        self.addCleanup(second.conn.close)
        current = self.at.replace(hour=23, minute=59, second=59, microsecond=600000)

        def advance(seconds):
            nonlocal current
            self.assertFalse(second.conn.in_transaction)
            current += timedelta(seconds=seconds)

        with patch.object(network, "now", side_effect=lambda: current), patch.object(
                network.time, "sleep", side_effect=advance) as sleep:
            for _ in range(5):
                network.reserve_call(other)
            current += timedelta(seconds=.45)
            self.assertEqual(network.reserve_call(second), "calls:2026-12-19")
            sleep.assert_called_once()
            self.assertEqual(other.get("calls:2026-12-18"), 5)
            self.assertEqual(other.get("calls:2026-12-19"), 1)

    def test_rolling_window_concurrent_requests(self):
        sent = []
        def record(*args):
            sent.append(time.monotonic())
            return {"code": 0, "data": {"items": []}}
        self.remote.side_effect = record
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda i: self.get(tag_id=i), range(8)))
        self.assertEqual(len(sent), 8)
        self.assertGreaterEqual(sent[5] - sent[0], 0.99)
        self.assertEqual(command(self.db, {"action": "status"})["calls_today"], 8)

    def test_daily_cap_cache_still_readable_and_params_order_independent(self):
        os.environ["WATCH_DAILY_CALLS"] = "1"
        a = self.get(tag_id=123, seq="0")
        a["items"].clear()
        self.assertEqual(len(self.get(seq="0", tag_id=123)["items"]), 1)
        with self.assertRaises(network.RemoteError):
            self.get(tag_id=124)
        self.remote.assert_called_once()
        r = command(self.db, {"action": "status"})
        self.assertTrue(r["daily_blocked"])
        self.assertEqual(r["market_cache"]["hits"], 1)

    def test_clamps_and_midnight_reset(self):
        os.environ.update(WATCH_DAILY_CALLS="50000", WATCH_QPS="10")
        status = command(self.db, {"action": "status"})
        self.assertEqual((status["qps"], status["daily_limit"]), (5, 10000))
        with self.db.tx():
            self.db.put("calls:2026-12-18", 10000)
        with patch.object(network, "now", return_value=self.at):
            with self.assertRaises(network.RemoteError):
                self.get()
        with patch.object(network, "now", return_value=self.at + timedelta(days=1)):
            self.get()
        self.remote.assert_called_once()

    def test_snapshot_changes_at_minute_boundary(self):
        self.remote.return_value = {"code": 0, "data": {"item": [{}], "timestamp": 123}}
        for delta in [0, 0, 1]:
            network.fetch(self.db, self.at + timedelta(seconds=delta),
                          "a-share/prices/snapshot", {"thscodes": "600519.SH"})
        self.assertEqual(self.remote.call_count, 2)
        os.environ["HITHINK_FINANCE_API_KEY"] = "different-fixture"
        network.fetch(self.db, self.at, "a-share/prices/snapshot", {"thscodes": "600519.SH"})
        self.assertEqual(self.remote.call_count, 3)

    def test_single_flight(self):
        entered = threading.Event()
        release = threading.Event()
        def reply(*args):
            entered.set()
            release.wait(3)
            return {"code": 0, "data": {"items": []}}
        self.remote.side_effect = reply
        with ThreadPoolExecutor(max_workers=4) as pool:
            jobs = [pool.submit(self.get) for _ in range(4)]
            self.assertTrue(entered.wait(2))
            for _ in range(100):
                if self.db.market_cache.stats()["joined"] == 3:
                    break
                time.sleep(.01)
            release.set()
            for job in jobs:
                self.assertEqual(job.result(), {"items": []})
        self.remote.assert_called_once()
        self.assertEqual(self.db.market_cache.stats()["joined"], 3)

    def test_retry_after_error_and_backoff(self):
        self.remote.side_effect = [network.RemoteError("HTTP 429"),
                                   {"code": 0, "data": None},
                                   {"code": 0, "data": {"items": []}}]
        with patch.object(network, "now", return_value=self.at):
            for _ in range(2):
                with self.assertRaises(network.RemoteError):
                    self.get()
            self.remote.assert_called_once()
        with patch.object(network, "now", return_value=self.at + timedelta(seconds=31)):
            with self.assertRaises(network.RemoteError):
                self.get()
            self.assertEqual(self.get(), {"items": []})
        self.assertEqual(self.remote.call_count, 3)

    def test_history_coalesces_overlapping_sets(self):
        self.remote.return_value = {"code": 0, "data": {"item": [
            {"thscode": s, "item": [{"date_ms": 1000}]} for s in ["600519.SH", "000001.SZ"]]}}
        scheduler.history(self.db, self.at, ["600519.SH", "000001.SZ"])
        scheduler.history(self.db, self.at + timedelta(seconds=10), ["000001.SZ"])
        self.remote.assert_called_once()
        scheduler.history(self.db, self.at.replace(hour=15, minute=11), ["000001.SZ"])
        self.assertEqual(self.remote.call_count, 2)

    def test_model_reuses_unchanged_evidence_and_expires(self):
        os.environ.update(WATCH_AI="1", DEEPSEEK_API_KEY="dummy")
        with patch.object(network, "_explain", return_value="ok") as model, patch(
                "watch_alerts.request_cache.monotonic", side_effect=[0, 599, 599, 600]):
            for text in ["one", "one", "two", "one"]:
                self.assertEqual(network.explain(self.db, [text]), "ok")
            self.assertEqual(model.call_count, 3)

    def test_lru(self):
        cache = RequestCache(2)
        for k in ["a", "b", "a", "c", "b"]:
            cache.load(k, 30, lambda: k)
        self.assertEqual(cache.stats()["hits"], 1)
