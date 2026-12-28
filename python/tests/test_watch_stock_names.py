"""Exercise name lookup through chat, with a private in-memory ledger and fake quotes."""
import os
import unittest
from unittest.mock import patch

from watch_alerts import delivery, network, service
from watch_alerts.store import Store, now


def stock(symbol, name, asset="a-share"):
    return {"thscode": symbol, "name": name, "asset_type": asset}


class StockNameTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"WATCH_LIVE": "1", "HITHINK_FINANCE_API_KEY": "fixture",
                                      "WATCH_FEISHU": "1"}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.db = Store(":memory:", notify=True)
        self.addCleanup(self.db.conn.close)
        http = patch.object(network, "https")
        self.http = http.start()
        self.addCleanup(http.stop)

    def reply(self, text, mid="test"):
        return service.chat(self.db, text, mid)

    def results(self, *rows):
        self.http.return_value = {"code": 0, "data": {"item": list(rows)}}

    def test_watch_name_and_cached_partial(self):
        self.results(stock("600519.SH", "贵州茅台"), stock("600519.SH", "贵州茅台"))
        self.assertIn("贵州茅台（600519.SH）", self.reply("关注茅台 1300"))
        self.assertIn("贵州茅台", self.reply("状态"))
        self.reply("关注 茅台")
        self.assertEqual(self.http.call_count, 1)
        url = self.http.call_args.args[1]
        self.assertIn("/api/meta/tickers/search?", url)
        self.assertIn("asset_type=a-share", url)
        self.assertNotIn("1300", url)
        self.assertEqual(self.db.get("watch"), {"600519.SH": {"name": "贵州茅台", "risk": 130000}})

    def test_disambiguation_reaches_outbox_without_writing_watch_or_preview(self):
        self.results(stock("601318.SH", "中国平安"), stock("000001.SZ", "平安银行"))
        self.db.enqueue("fs:1", "关注 平安")
        delivery.process(self.db, now())
        reply = service.command(self.db, {"action": "alerts"})[0]["body"]
        self.assertIn("中国平安（601318.SH）", reply)
        self.assertIn("平安银行（000001.SZ）", reply)
        self.assertIn("候选", self.reply("已买 平安 100 10"))
        self.assertIsNone(self.db.get("watch"))
        self.assertIsNone(self.db.conn.execute("SELECT 1 FROM state WHERE k LIKE 'preview:%'").fetchone())

    def test_exact_before_partial_and_unrelated_markets_filtered(self):
        self.results(stock("002594.SZ", "比亚迪"), stock("600001.SH", "比亚迪测试"),
                     stock("830001.BJ", "比亚迪"), stock("000001.SH", "比亚迪", "a-share-index"),
                     stock(None, "比亚迪"))
        self.assertIn("002594.SZ", self.reply("关注 比亚迪"))
        self.results(stock("830001.BJ", "北交测试"), stock("600000.SH", "北交测试", "fund-etf"))
        self.assertIn("没有找到", self.reply("关注 北交测试"))
        self.assertEqual(list(self.db.get("watch")), ["002594.SZ"])

    def test_fullwidth_and_analysis_without_watch(self):
        self.http.side_effect = [{"code": 0, "data": {"item": rows}} for rows in
                                 ([], [stock("000725.SZ", "京东方Ａ")])]
        with patch.object(service.today, "refresh", return_value=({}, [])):
            reply = self.reply("解读 京东方a 风险")
            self.assertIn("京东方Ａ", reply)
            self.assertIn("000725.SZ · 风险", reply)
            self.assertIn("000725.SZ", self.reply("分析京东方Ａ"))
        self.assertIsNone(self.db.get("watch"))

    def test_offline_known_names_and_legacy_codes(self):
        os.environ["WATCH_LIVE"] = "0"
        self.assertIn("600519.SH", self.reply("关注 600519.sh"))
        self.assertIn("开启", self.reply("关注 贵州茅台"))
        service.command(self.db, {"action": "watch", "symbol": "600519.SH", "name": "本地名称"})
        self.assertIn("600519.SH", self.reply("分析 本地名称"))
        service.command(self.db, {"action": "watch", "symbol": "000001.SZ", "name": "本地名称"})
        self.assertIn("候选", self.reply("关注 本地名称"))
        self.http.assert_not_called()

    def test_trade_requires_full_name_and_confirmation(self):
        self.results(stock("300750.SZ", "宁德时代"))
        initial = service.command(self.db, {"action": "preview", "kind": "snapshot", "cash": 50000,
                                            "positions": [], "complete": True, "ref": "init"})
        self.reply("确认 " + initial["token"])
        self.assertIn("完整股票名称", self.reply("已买 宁德 100 200 5"))
        preview = self.reply("已买宁德时代 100 200 5", "buy")
        self.assertIn("宁德时代（300750.SZ）", preview)
        self.assertEqual(self.db.get("account")["positions"], {})
        self.reply("确认 " + preview.split()[-1])
        self.assertIn("宁德时代", self.reply("持仓"))
        sell = self.reply("已卖 宁德时代 100 220", "sell")
        self.assertIn("300750.SZ", sell)
        self.assertEqual(self.db.get("account")["positions"]["300750.SZ"]["shares"], 100)
        self.reply("确认 " + sell.split()[-1])
        self.assertEqual(self.db.get("account")["positions"], {})

    def test_trade_does_not_trust_conflicting_manual_label(self):
        service.command(self.db, {"action": "watch", "symbol": "000001.SZ", "name": "贵州茅台"})
        self.results(stock("600519.SH", "贵州茅台"))
        self.assertIn("不一致", self.reply("已买 贵州茅台 100 1000"))
        self.assertIsNone(self.db.conn.execute("SELECT 1 FROM state WHERE k LIKE 'preview:%'").fetchone())

    def test_lookup_failure_is_safe_and_retryable(self):
        self.http.side_effect = TimeoutError("private error")
        reply = self.reply("关注 贵州茅台")
        self.assertIn("暂不可用", reply)
        self.assertNotIn("private", reply)
        self.assertIsNone(self.db.get("watch"))
        self.http.side_effect = None
        self.results(stock("600519.SH", "贵州茅台"))
        self.assertIn("600519.SH", self.reply("关注 贵州茅台"))
