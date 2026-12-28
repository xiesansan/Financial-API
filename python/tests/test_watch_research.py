"""Portfolio research isolation, timestamps and evidence selection."""
from datetime import timedelta, datetime
import os
from unittest import TestCase
from unittest.mock import patch

from watch_alerts import research as r, broker
from watch_alerts.store import SH, Store


T = datetime(2026, 12, 24, 10, 2, tzinfo=SH)
CODE = "600000.SH"


def snapshot(t, symbol=CODE):
    return {"timestamp":int(t.timestamp()*1000),
            "item":[dict(thscode=symbol, last_price=11, prev_price=10, volume=100, turnover=1100,
                         price_change_ratio_pct=10, high_price=12, low_price=9)]}


def holding(t):
    return {"status":"ok","ts":t.timestamp(),"asof":str(t)[:19],
            "positions":[{"symbol":CODE,"name":"样本","code":"600000","shares":100}]}


class Reports(TestCase):
    def setUp(self):
        self.db=Store(":memory:")
        self.addCleanup(self.db.conn.close)
        self.at=T
        self.calls=[]
        for mock in (patch.dict(os.environ,WATCH_LIVE="1"),patch.object(r,"now",lambda:self.at),
                     patch.object(r.network,"fetch",self.fetch),
                     patch.object(broker,"load",return_value={"quotes":True,"feishu":True})):
            mock.start()
            self.addCleanup(mock.stop)
        with self.db.tx():
            self.db.put("calendar:20261224", True)
            self.db.put(broker.KEY,holding(T))
            r.remember(self.db,holding(T))

    def fetch(self,db,at,path,params):
        self.calls.append((path,params))
        if "index" in path:
            return snapshot(at,r.INDEX)
        if "snapshot" in path:
            return snapshot(at)
        if "notice" in path:
            return {"items":[dict(title="样本减持",date="2026-12-23"),
                             dict(title="未来",date="2026-12-25")]}
        return {"items":[dict(title="样本减持",publish_time_ms=int(T.timestamp()*1000)),
                         dict(title="错误",publish_time_ms=None)]}

    def report(self):
        r.tick(self.db,self.at)
        return r.panel(self.db)["reports"][0]

    def test_intraday_once_private(self):
        self.db.notify=True
        self.db.channel="feishu"
        report=self.report()
        row=report["rows"][0]
        self.assertEqual((row["diff"],row["drop"],row["impact"],row["amplitude"]),(0,8.33,100,30))
        self.assertEqual([(e["kind"],e["tag"]) for e in row["events"]],[("公告","减持")])
        self.report()
        self.assertEqual(len(self.calls),4)
        r.request(self.db)
        self.report()
        self.assertEqual(len(self.calls),6)
        self.assertRaises(ValueError,r.request,self.db)
        self.assertNotIn("shares",str(self.calls))
        a=list(self.db.conn.execute("select body,status from alerts"))
        self.assertEqual(len(a),1)
        self.assertEqual(a[0]["status"],"pending")
        self.assertNotIn(CODE,a[0]["body"])
        self.assertNotIn("样本",a[0]["body"])
        self.assertIsNone(self.db.get("watch"))
        self.assertIsNone(self.db.get("account"))

    def test_time_alignment(self):
        for t in (T-timedelta(minutes=4),T+timedelta(seconds=1),T-timedelta(days=1)):
            self.assertEqual(r.batch(snapshot(t),T),{})
        self.assertEqual(r.batch(snapshot(T),T.replace(hour=16)),{})
        q=r.batch(snapshot(T),T)[CODE]
        other=dict(q,batch=T.timestamp()-60)
        self.assertIsNone(r.movement(q,other,10)["diff"])
        self.assertIsNone(r.movement(q,other,None)["impact"])

    def test_confirmed_quantities_support_price_impact(self):
        with self.db.tx():
            self.db.put(broker.KEY,dict(holding(T),status="quantities"))
        self.assertEqual(self.report()["rows"][0]["impact"],100)

    def test_overnight_watch(self):
        self.at=T.replace(hour=8,minute=55)
        with self.db.tx():
            r.remember(self.db,holding(T-timedelta(days=1)))
        early=self.report()
        self.assertEqual(early["stage"],"盘前")
        self.assertEqual(len(self.calls),2)
        self.assertNotIn("price",early["rows"][0])
        self.assertTrue(all("news/" in p for p,_ in self.calls))

    def test_close_and_settlement(self):
        close=T.replace(hour=15)
        self.at=close+timedelta(minutes=35)
        with self.db.tx():
            r.remember(self.db,holding(close))
            self.db.put(broker.KEY,{"status":"settlement"})
        row=self.report()["rows"][0]
        self.assertEqual(row["impact"],100)
        self.assertEqual(self.db.conn.execute("select count(*) from alerts").fetchone()[0],0)
        self.at=T.replace(hour=21)
        with self.db.tx():
            r.remember(self.db,holding(T-timedelta(days=1)))
        self.assertIsNone(self.report()["rows"][0]["impact"])

    def test_no_old_or_empty_basis(self):
        for t in [T-timedelta(days=8),T+timedelta(days=1)]:
            with self.db.tx():
                r.remember(self.db,holding(t))
            r.tick(self.db,T)
            self.assertRaises(ValueError,r.request,self.db)
        with self.db.tx():
            r.remember(self.db,holding(T)|{"positions":[]})
        r.tick(self.db,T)
        self.assertFalse(self.calls)

    def test_gaps_and_disabled(self):
        with patch.dict(os.environ,WATCH_LIVE="0"):
            r.tick(self.db,T)
            self.assertRaises(ValueError,r.request,self.db)
        self.assertEqual(self.calls,[])
        with patch.object(r.network,"fetch",side_effect=ValueError("private")):
            report=self.report()
        self.assertEqual(len(report["gaps"]),4)
        self.assertNotIn("private",str(report))
        self.assertNotIn("impact",report["rows"][0])

    def test_update_during_report(self):
        def update(*_):
            with self.db.tx():
                r.remember(self.db,holding(T+timedelta(minutes=5)))
            return {"items":[]}
        with patch.object(r.network,"fetch",side_effect=update):
            r.tick(self.db,T)
        self.assertFalse(r.panel(self.db)["reports"])

    def test_untrusted_publication_data(self):
        self.assertFalse(r.link("javascript:evil"))
        self.assertFalse(r.link("https://10jqka.com.cn.invalid/x"))
        self.assertFalse(r.link(r"https://invalid.example\.sse.com.cn/a"))
        self.assertTrue(r.link("https://www.sse.com.cn/a"))
        self.assertEqual(r.link("http://news.10jqka.com.cn/a"),"https://news.10jqka.com.cn/a")
        self.assertEqual(r.stories([{"title":"old","date":"2026-12-19"}],"公告",T),[])
        self.assertEqual(r.stories([{"title":"new","publish_time_ms":int(T.timestamp()*1000)+1}],"新闻",T),[])

    def test_preclose_quantity_does_not_carry_across_close(self):
        latest=T.replace(hour=14,minute=59)
        self.at=latest+timedelta(minutes=2)
        with self.db.tx():
            self.db.put(broker.KEY,holding(latest))
            r.remember(self.db,holding(latest))
        r.request(self.db)
        self.assertIsNone(self.report()["rows"][0]["impact"])
