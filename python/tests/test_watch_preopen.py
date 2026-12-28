from datetime import datetime, timedelta
from unittest import TestCase

from watch_alerts import library, preopen, store, unified


class Preopen(TestCase):
    def setUp(self):
        self.at = datetime(2026, 12, 28, 9, 29, tzinfo=store.SH)
        self.day = "2026-12-25"
        self.db = {"calendar:20261228": True, "focus": {"time": self.at.isoformat()},
                   "health": {"focus": {"status": "ok"}},
                   library.CACHE: dict(end=self.day, pool=["X"], bars={"X": [[self.day, 10, 11, 9, 10, 1]]})}
        self.row = dict(exit="", blocks=[], support=["强行业"], sector="电子", themes=[])
        self.view = dict(day=self.day, pool=["X"], at=self.day+"T18:00:00+08:00", conflicts=[],
                         market=dict(rows={"X": self.row}, limit=25, complete=True),
                         model=dict(label="策略", pending={"X": "买入"}, lots=["private"]))

    def plan(self):
        return preopen.plan(self.db, self.at, self.view, ["X"])

    def test_candidate_is_conditional_and_separate_from_live_gate(self):
        p = self.plan()
        self.assertTrue(p["confirmed"])
        self.assertEqual(p["strategy"], "策略")
        self.assertEqual(p["rows"][0]["status"], "候选待确认")
        self.assertEqual(p["rows"][0]["levels"], dict(close=10, high=11, low=9))
        self.assertNotIn("private", str(p))
        self.assertIn("等待有效分钟行情", unified.resolve(self.view, None)["X"]["blocks"])

    def test_priority(self):
        self.view["conflicts"] = ["X"]
        self.assertEqual(self.plan()["rows"][0]["status"], "信号冲突")
        self.row["exit"] = "资金减配"
        self.assertEqual(self.plan()["rows"][0]["status"], "风险优先")
        self.row["exit"] = ""
        self.view["model"]["pending"]["X"] = "止损"
        self.assertIn("策略退出 · 止损", self.plan()["rows"][0]["reasons"])

    def test_range_is_a_reference_only(self):
        bars = self.db[library.CACHE]["bars"]["X"]
        bars[:0] = [[f"2026-12-{d}", 10, 12, 8, v, 100] for d,v in enumerate([9, 11, 12, 8], 21)]
        self.assertIn("12.00", self.plan()["rows"][0]["watch"])
        self.row["exit"] = "机构净卖且配置转弱"
        self.assertIn("8.00", self.plan()["rows"][0]["watch"])
        self.assertEqual(self.plan()["rows"][0]["buy"], "回避")

    def test_no_winner_still_lists_risks(self):
        self.view["model"] = None
        self.view["market"]["limit"] = 0
        p = self.plan()
        self.assertIsNone(p["strategy"])
        self.assertEqual(p["rows"][0]["buy"], "暂停开仓")
        self.assertIn("尚无获选策略", p["rows"][0]["reasons"])

    def test_nontrading_days_unknown_and_expiry(self):
        self.assertFalse(preopen.session(self.db, self.day, self.at-timedelta(days=1))["confirmed"])
        self.at += timedelta(minutes=1)
        self.assertIsNone(self.plan())
        self.db["calendar:20261228"] = False
        self.assertIsNone(self.plan()["target"])
        self.db["calendar:20261229"] = True
        self.assertEqual(self.plan()["target"], "2026-12-29")
        del self.db["calendar:20261228"]
        self.at += timedelta(days=1)
        self.assertIsNone(self.plan())

    def test_stale_and_misaligned(self):
        self.db["focus"]["time"] = (self.at-timedelta(days=7)).isoformat()
        self.db[library.CACHE]["bars"]["X"][0][0] = "2026-12-24"
        r = self.plan()["rows"][0]
        self.assertIsNone(r["levels"])
        self.assertEqual(r["status"], "观察")
        self.view["pool"] = ["Y"]
        self.assertIsNone(self.plan())

    def test_previous_snapshot_cannot_claim_session_or_promote_ranking(self):
        u = dict(day=self.day, at=self.view["at"], market=self.view["market"],
                 rows=unified.resolve(self.view, None), rank=[dict(key="r", label="测试", why=[])])
        snapshot = dict(online=True, count=1, day=self.day, time=self.at.isoformat(), pulse={},
                        unified=u, source=self.at.isoformat(), active=None)
        result = preopen.preview(snapshot)
        self.assertIsNone(result["strategy"])
        self.assertEqual(result["rows"][0]["status"], "观察")
        snapshot["active"] = ["r"]
        result = preopen.preview(snapshot)
        self.assertFalse(result["confirmed"])
        self.assertEqual(result["rows"][0]["status"], "候选待确认")
        snapshot["time"] = (self.at+timedelta(minutes=1)).isoformat()
        self.assertIsNone(preopen.preview(snapshot))
