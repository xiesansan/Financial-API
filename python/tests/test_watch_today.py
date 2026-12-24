"""The day boundary for reports is Shanghai midnight, not the VM's local clock."""
import os
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from watch_alerts import market, network, scheduler, service
from watch_alerts.store import SH, Store


class TodayTest(unittest.TestCase):
    symbol = "600519.SH"

    def setUp(self):
        self.db = Store(":memory:")
        self.addCleanup(self.db.conn.close)
        self.at = datetime(2026, 12, 24, 10, 15, 30, tzinfo=SH)
        env = patch.dict(os.environ, {}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        with self.db.tx():
            self.db.put("calendar:20261224", True)

    def snapshot(self, at, symbol=None, pct=2):
        return {"timestamp": market.millis(at), "item": [
            dict(thscode=symbol or self.symbol, last_price=102, prev_price=100, price_change_ratio_pct=pct,
                 open_price=101, high_price=105, low_price=99, volume=120000, turnover=12000000)]}

    def report(self, at=None, **kw):
        with patch.object(service, "now", return_value=at or self.at):
            return service.command(self.db, {"action": "analyze", "symbol": self.symbol, **kw})

    def test_live_unwatched_is_read_only_and_refreshes_each_source(self):
        os.environ["WATCH_LIVE"] = "1"

        def fetch(db, at, path, params):
            if path == "a-share/prices/snapshot":
                return self.snapshot(at)
            if path == "a-share-index/prices/snapshot":
                return self.snapshot(at, "000001.SH", 0.5)
            if "notice" in path:
                return {"items": [{"title": "今日公告", "date": "2026-12-24"}]}
            return {"items": [{"title": "昨日报道", "publish_time_ms": market.millis(at - timedelta(days=1))}]}

        with patch.object(network, "fetch", side_effect=fetch) as request:
            report = self.report(focus="当天")
        self.assertEqual(request.call_count, 4)
        for term in ["2026-12-24", "10:15:30", "102.00 元", "+2.00%", "今开 101.00",
                     "99.00–105.00", "振幅 6.00%", "成交额 1200.00 万元", "+1.50 个百分点", "今日公告"]:
            self.assertIn(term, report["text"])
        self.assertNotIn("昨日报道", str(report))
        self.assertEqual(self.db.get("watch", {}), {})
        for key in ("quote:", "signal:", "seed:notice", "history:"):
            self.assertIsNone(self.db.get(key + self.symbol))
        self.assertFalse(self.db.conn.execute("SELECT 1 FROM alerts").fetchone())

    def test_only_today_publications_and_quotes_reach_model(self):
        midnight = self.at.replace(hour=0, minute=0, second=0)
        with self.db.tx():
            market.ingest(self.db, "timeline", [
                {"id": i, "title": title, "publish_time_ms": ts}
                for i, (title, ts) in enumerate([
                    ("凌晨新闻", market.millis(midnight)), ("昨日新闻", market.millis(midnight) - 1),
                    ("未发布", market.millis(self.at) + 1), ("时间未知", None)], 1)
            ], [self.symbol], self.at)
            market.ingest(self.db, "notice", [{"seq": 1, "date": "2026-12-23", "title": "昨天公告"}],
                          [self.symbol], self.at)
            yesterday = self.at - timedelta(days=1)
            market.quotes(self.db, self.snapshot(yesterday), [self.symbol], yesterday)
        with patch.object(network, "explain", return_value="摘要") as model:
            report = self.report(ai=True)
        self.assertIn("00:00", report["text"])
        self.assertEqual([e["title"] for e in report["events"]], ["凌晨新闻"])
        self.assertIn("凌晨新闻", str(model.call_args))
        for term in ("昨日新闻", "昨天公告", "未发布", "时间未知", "102.00 元", "MA20"):
            self.assertNotIn(term, str(report) + str(model.call_args))

    def test_midnight_no_history_fallback_and_no_empty_model_call(self):
        with self.db.tx():
            market.quotes(self.db, self.snapshot(self.at), [self.symbol], self.at)
            self.db.put("bars:" + self.symbol, [{"close_price": 888}] * 24)
        with patch.object(network, "explain") as model:
            report = self.report(self.at.replace(day=25, hour=0), ai=True)
            model.assert_not_called()
        self.assertIn("盘前", report["text"])
        self.assertNotIn("102.00", report["text"])
        self.assertNotIn("888", report["text"])
        self.assertIn("今日休市", self.report(self.at.replace(day=26))["text"])

    def test_newly_ingested_old_or_undated_headlines_are_not_pushed(self):
        with self.db.tx():
            market.ingest(self.db, "notice", [], [self.symbol], self.at)
            market.ingest(self.db, "notice", [
                {"seq": 1, "title": "历史公告", "date": "2026-12-23"},
                {"seq": 2, "title": "无日期公告"},
                {"seq": 3, "title": "当天公告", "date": "2026-12-24"},
            ], [self.symbol], self.at)
        alerts = service.command(self.db, {"action": "alerts"})
        self.assertEqual(len(alerts), 1)
        self.assertIn("当天公告", alerts[0]["body"])

    def test_premarket_brief_skips_model_without_today_evidence(self):
        os.environ["WATCH_AI_BRIEF"] = "1"
        service.command(self.db, {"action": "watch", "symbol": self.symbol})
        with self.db.tx():
            self.db.put("history:" + self.symbol, scheduler.history_version(self.at))
            self.db.put("quote:" + self.symbol, {"batch": self.at.timestamp() - 86400, "price": 9999})
        scheduler.prices(self.db, self.at.replace(hour=8, minute=45))
        self.assertIsNone(self.db.get("brief_job"))
        text = service.command(self.db, {"action": "alerts"})[0]["body"]
        self.assertIn("盘前", text)
        self.assertNotIn("99.99", text)

    def test_old_same_day_sample_label_and_mismatched_index(self):
        with self.db.tx():
            market.quotes(self.db, self.snapshot(self.at), [self.symbol], self.at)
            earlier = self.at - timedelta(minutes=1)
            market.quotes(self.db, self.snapshot(earlier, "000001.SH"), ["000001.SH"], earlier, True)
        self.assertNotIn("相对上证", self.report()["text"])
        self.assertIn("延迟", self.report(self.at + timedelta(minutes=4))["text"])
        self.assertIn("午间休市", self.report(self.at.replace(hour=12))["text"])
        self.assertIn("未确认收盘价", self.report(self.at.replace(hour=16))["text"])

    def test_partial_failure_and_no_future_quote(self):
        os.environ["WATCH_LIVE"] = "1"
        with patch.object(network, "fetch", side_effect=network.RemoteError("private")):
            text = self.report()["text"]
        self.assertIn("未能刷新", text)
        self.assertNotIn("private", text)
        data = {"行情": self.snapshot(self.at + timedelta(minutes=1))}
        with patch.object(service.today, "refresh", return_value=(data, [])):
            self.assertIn("暂无今日有效行情", self.report()["text"])

    def test_close_brief_uses_post_close_snapshot_not_intraday_watch_state(self):
        close = self.at.replace(hour=15, minute=30)
        service.command(self.db, {"action": "watch", "symbol": self.symbol})
        with self.db.tx():
            self.db.put("history:" + self.symbol, scheduler.history_version(close))
            self.db.put("quote:" + self.symbol, {"batch": self.at.timestamp(), "price": 9999})
        with patch.object(network, "fetch", return_value=self.snapshot(close)), \
                patch.object(scheduler, "now", return_value=close):
            scheduler.prices(self.db, close)
        line = self.db.conn.execute("SELECT body FROM alerts WHERE kind='盘后回顾'").fetchone()[0]
        self.assertIn("盘后快照", line)
        self.assertIn("102.00", line)
        self.assertNotIn("99.99", line)
        self.assertEqual(self.db.get("quote:" + self.symbol)["price"], 9999)
