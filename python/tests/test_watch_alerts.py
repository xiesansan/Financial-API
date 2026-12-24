"""Offline unit/integration tests. No credentials, network providers or on-disk portfolio."""
import http.client
import json
import os
import threading
import unittest
from datetime import datetime, timedelta
from unittest.mock import Mock, patch

from watch_alerts import delivery, ding, market, network, scheduler
from watch_alerts.__main__ import ThreadingHTTPServer, handler
from watch_alerts.service import command
from watch_alerts.store import SH, Store, now


class MonitorTest(unittest.TestCase):
    s = "600519.SH"

    def setUp(self):
        self.db = Store(":memory:")
        self.addCleanup(self.db.conn.close)
        self.t = now().replace(hour=10, minute=0, second=0, microsecond=0)
        self.env = patch.dict(os.environ, {}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.cmd("watch", symbol=self.s, name="测试公司", risk=18, target=20, sector="制造")
        self.cmd("limits", stock_pct=20, sector_pct=35, cash_pct=10, max_add=3000)

    def cmd(self, action, **kw):
        return command(self.db, dict(action=action, **kw))

    def snapshot(self):
        req = self.cmd("preview", ref="init", kind="snapshot", complete=True, cash=82000,
                       positions=[dict(symbol=self.s, shares=1000, cost=18)])
        self.cmd("confirm", token=req["token"])

    def tick(self, minute, price, vol=None):
        at = self.t + timedelta(minutes=minute)
        v = vol if vol is not None else minute + 100
        data = {"timestamp": market.millis(at), "item": [
            {"thscode": self.s, "last_price": price, "volume": v, "turnover": v * 20}]}
        with self.db.tx():
            market.quotes(self.db, data, [self.s], at)

    def events(self, kind):
        return [r for r in self.cmd("alerts") if r["kind"] == kind]

    def test_confirm_version_duplicate_and_math(self):
        self.snapshot()
        self.assertEqual(self.cmd("portfolio")["cash"], 8200000)
        trade = dict(ref="buy", kind="buy", shares=200, price=20, fee=5, symbol=self.s)
        preview = self.cmd("preview", **trade)
        competing = self.cmd("preview", kind="deposit", ref="dep", amount=50)
        self.assertEqual(self.cmd("portfolio")["version"], 1)
        self.assertEqual(preview["after"]["cash"], 7799500)
        r = self.cmd("confirm", token=preview["token"])
        self.assertEqual(r["positions"][self.s]["basis"], 2200500)
        for stale in [preview, competing]:
            with self.assertRaises(ValueError):
                self.cmd("confirm", token=stale["token"])
        with self.assertRaises(ValueError):
            self.cmd("preview", **trade)
        sale = self.cmd("preview", ref="s", kind="sell", shares=400, price=20, fee=5, symbol=self.s)
        r = self.cmd("confirm", token=sale["token"])
        self.assertEqual(r["realized"], 66000)
        self.assertEqual(r["positions"][self.s]["basis"], 1467000)

    def test_incomplete_negative_invalid_and_expired(self):
        self.snapshot()
        for req in [dict(kind="snapshot", positions=[], complete=True, cash=10),
                    dict(kind="withdraw", amount=999999), dict(kind="deposit", amount="NaN"),
                    dict(kind="sell", shares=1001, symbol=self.s, price=1)]:
            with self.assertRaises(ValueError):
                self.cmd("preview", ref="bad", **req)
        token = self.cmd("preview", ref="ok", kind="withdraw", amount=1)["token"]
        with patch("watch_alerts.portfolio.now", return_value=now() + timedelta(minutes=6)):
            with self.assertRaises(ValueError):
                self.cmd("confirm", token=token)
        self.assertEqual(len(self.cmd("ledger")), 1)

    def test_csv_and_reconcile(self):
        req = dict(kind="snapshot", cash=8000, complete=True, ref="csv",
                   csv="symbol,shares,cost\n000001.SZ,200,12.10\n")
        token = self.cmd("preview", **req)["token"]
        r = self.cmd("confirm", token=token)
        self.assertEqual(r["positions"]["000001.SZ"]["average_cost_yuan"], "12.1000")
        check = self.cmd("preview", kind="reconcile", verified=True, ref="checked")
        self.assertEqual(self.cmd("confirm", token=check["token"])["cash"], 800000)
        with self.assertRaises(ValueError):
            self.cmd("preview", **dict(req, ref="wrong", csv=req["csv"] * 2))

    def test_on_demand_is_read_only(self):
        os.environ["WATCH_LIVE"] = "1"
        with patch("watch_alerts.service.now", return_value=datetime(2026, 12, 24, 10, tzinfo=SH)), \
                patch.object(network, "fetch", return_value={}) as fetch:
            for _ in range(2):
                self.cmd("analyze", symbol="000001.SZ")
            paths = {call.args[2] for call in fetch.call_args_list}
            self.assertIn("a-share/prices/snapshot", paths)
            self.assertNotIn("a-share/prices/historical-batch", paths)
        self.assertEqual(self.cmd("list")["monitored"], [self.s])

    def test_offline_preview_does_not_queue_for_later(self):
        self.snapshot()
        self.db.notify = True
        sender = Mock()
        delivery.deliver(self.db, sender)
        sender.send.assert_not_called()

    def test_brief_optional_async_and_public_only(self):
        self.snapshot()
        os.environ["WATCH_AI_BRIEF"] = "1"
        t = datetime(2026, 12, 24, 8, 45, tzinfo=SH)
        with self.db.tx():
            self.db.put("calendar:" + t.strftime("%Y%m%d"), True)
            self.db.put("history:" + self.s, t.strftime("%Y%m%d"))
            market.ingest(self.db, "notice", [{"seq": 1, "title": "今晨公告", "date": "2026-12-24"}],
                          [self.s], t)
        with patch.object(network, "explain", return_value="摘要") as model:
            scheduler.prices(self.db, t)
            self.assertEqual(len(self.events("盘前简报")), 1)
            model.assert_not_called()
            scheduler.brief_analysis(self.db, t)
            scheduler.brief_analysis(self.db, t)
            model.assert_called_once()
            self.assertIn("今晨公告", str(model.call_args))
            self.assertNotIn("82000", str(model.call_args))
            self.assertEqual(len(self.events("简报补充")), 1)

    def test_position_limit_risk_and_debounce(self):
        self.snapshot()
        for i, price in enumerate([19, 21, 22, 18, 17, 17]):
            self.tick(i, price)
        self.assertEqual(len(self.events("仓位变化")), 1)
        self.assertEqual(len(self.events("机会观察")), 1)
        self.assertEqual(len(self.events("风险线")), 1)
        self.assertNotIn("新增空间", self.events("风险线")[0]["body"])
        self.assertIn("暂停新增", self.events("风险线")[0]["body"])
        self.assertEqual(len(self.cmd("ledger")), 1)

    def test_stale_and_same_trade_do_not_confirm(self):
        self.tick(0, 20)
        self.tick(1, 20, 100)
        self.tick(2, 20)
        self.assertFalse(self.events("机会观察"))
        with self.db.tx(), self.assertRaises(ValueError):
            market.quotes(self.db, {"timestamp": market.millis(self.t)}, [self.s],
                          self.t + timedelta(minutes=4))
        self.tick(3, 20)
        self.assertEqual(len(self.events("机会观察")), 1)

    def test_news_seed_filter_and_duplicate(self):
        with self.db.tx():
            for i, title in enumerate(["测试公司原文", "不相关", "测试公司调价", "测试公司调价"]):
                market.ingest(self.db, "flash21107", [dict(id=i + 1, title=title,
                              create_time_ms=market.millis(self.t))], [self.s], self.t)
        self.assertEqual(len(self.events("消息预警")), 1)
        self.assertIn("待核实", self.events("消息预警")[0]["body"])

    def test_schedule_and_history(self):
        self.snapshot()
        db = self.db
        t = self.t
        def fixture(store, at, path, params):
            if "calendar" in path:
                return {"item": [{"date": t.strftime("%Y%m%d")}]}
            if "historical" in path:
                return {"item": [dict(thscode=self.s, item=[
                    dict(date_ms=market.millis(t - timedelta(days=i)), close_price=10, high_price=11)
                    for i in range(21, -1, -1)])]}
            return {"timestamp": market.millis(at), "item": [
                dict(thscode=s, last_price=20, prev_price=10, volume=5, turnover=100)
                for s in params["thscodes"].split(",")]}
        with patch.object(network, "fetch", side_effect=fixture) as fetch, patch.object(
                scheduler, "now", return_value=t):
            for i in range(20):
                scheduler.prices(db, t + timedelta(seconds=i * 30))
            self.assertEqual(fetch.call_count, 22)
            scheduler.prices(db, t.replace(hour=12))
            self.assertEqual(fetch.call_count, 22)
        self.assertNotIn("MA20", self.cmd("analyze", symbol=self.s)["text"])
        self.assertEqual(len(db.get("bars:" + self.s)), 21)
        self.assertEqual(db.get("index:000001.SH")["price"], 2000)
        self.assertFalse(market.trading(t.replace(hour=14, minute=57)))
        self.assertEqual([i[1] for i in scheduler.news_jobs([self.s], True)], [5,30,30,5,10])

    def test_daily_cutoff(self):
        with patch.object(network, "resolve_api_key", return_value="dummy"), patch.object(
                network, "https", return_value={"code": 4001, "message": "daily_limited"}) as http:
            for _ in range(2):
                with self.assertRaises(network.RemoteError):
                    network.fetch(self.db, self.t, "example", {})
            self.assertEqual(http.call_count, 1)

    def test_ding_private_only_and_pending(self):
        os.environ.update(DING_USER_ID="me", DING_CORP_ID="org", DING_ROBOT_CODE="bot")
        self.db.notify = True
        msg = dict(conversationType="1", msgtype="text", senderCorpId="org", senderStaffId="me",
                   robotCode="bot", msgId="1", text={"content": "状态"})
        for m in [dict(msg, senderStaffId="other", msgId="2"), dict(msg, conversationType="2", msgId="3"), msg, msg]:
            ding.receive(self.db, m)
        for _ in range(3):
            delivery.process(self.db, self.t)
        sender = Mock()
        delivery.deliver(self.db, sender)
        delivery.deliver(self.db, sender)
        self.assertEqual(sender.send.call_count, 1)
        self.assertEqual(self.events("回复")[0]["status"], "accepted")

    def test_ai_cap_and_privacy(self):
        self.snapshot()
        self.t = datetime(2026, 12, 24, 10, tzinfo=SH)
        self.tick(0, 19)
        os.environ.update(WATCH_AI="1", DEEPSEEK_API_KEY="dummy", WATCH_MONTHLY_YUAN="0")
        with patch.object(network, "https") as post, patch("watch_alerts.service.now", return_value=self.t):
            self.cmd("analyze", symbol=self.s, ai=True)
            post.assert_not_called()
            os.environ["WATCH_MONTHLY_YUAN"] = "1"
            post.return_value = dict(usage=dict(prompt_tokens=1000, completion_tokens=100),
                choices=[dict(finish_reason="stop", message=dict(content='{"analysis":"test","refs":[1]}'))])
            text = self.cmd("analyze", symbol=self.s, ai=True)["text"]
            self.assertIn("test", text)
            self.assertNotIn("82000", str(post.call_args))
            self.assertEqual(self.cmd("status")["model_estimate_yuan"], 0.0028)

    def test_local_http(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), handler(self.db, "private")) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                for token, expected in [("bad", 401), ("private", 200)]:
                    c = http.client.HTTPConnection(*server.server_address, timeout=3)
                    c.request("POST", "/command", '{"action":"status"}', {"Authorization": "Bearer " + token})
                    response = c.getresponse()
                    self.assertEqual(response.status, expected)
                    self.assertTrue(json.loads(response.read()))
                    c.close()
            finally:
                server.shutdown()
                thread.join()
