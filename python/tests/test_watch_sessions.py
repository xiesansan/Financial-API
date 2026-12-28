from datetime import datetime, timedelta
from unittest import TestCase
from unittest.mock import Mock, patch

from watch_alerts import cycle_lab, delivery, evolution, focus, library, pilot, pulse
from watch_alerts import session_review as review, store


class Sessions(TestCase):
    def setUp(self):
        self.db = db = store.Store(":memory:", True)
        self.addCleanup(db.conn.close)
        db.channel = "feishu"
        self.t = datetime(2026,12,28,8,45,tzinfo=store.SH)
        self.d, self.base = "2026-12-28", "2026-12-25"
        self.model = dict(label="规则", key="k", pending={"X":"买入"})
        row = dict(exit="", sector="电子", blocks=[], support=[], themes=[])
        self.view = dict(day=self.base, at=self.base+"T17:00:00+08:00", pool=["X"], session="s",
                         conflicts=[], model=None, pilot=self.model, qualified=0,
                         market=dict(cycle="偏强", flows="扩份", limit=20, complete=True, rows={"X":row}),
                         rank=[dict(source="周期", label="规则 · 0代", key="k", why=[], dd=0, stress=0)])
        raw = dict(pool=["X"],end=self.d,at=self.d+"T15:33:00+08:00",
                   series=[[self.base,{}, {cycle_lab.INDEX:100}], [self.d,{}, {cycle_lab.INDEX:101}]],
                   bars={"X":[[self.base,10,11,9,10,10], [self.d,10,11,9.6,10.5,50]]})
        with db.tx():
            db.put("calendar:20261228",True)
            db.put("calendar:20261225",True)
            db.put("focus",dict(time=self.t.isoformat()))
            db.put("health",dict(focus=dict(status="ok")))
            db.put("watch",{"X":dict(name="样本股")})
            db.put(library.CACHE,raw)
            db.put(cycle_lab.KEY,dict(day=self.d))
        for p in [patch.object(review.daybook,"save"),patch.object(store,"now",return_value=self.t),
                  patch.object(focus,"watch",return_value={"X":{}}),
                  patch.object(evolution,"published",return_value=self.view)]:
            p.start()
            self.addCleanup(p.stop)

    def test_pilot_filter(self):
        db=self.db
        account=dict(uid="k",mode="正常",observed=True,pending={"X":"买入"})
        trial=dict(accounts=[account])
        state=dict(day=self.base,session="s",pool=["X"],pairs=[[trial,trial]])
        sample=dict(ret=11,shadow=1,drawdown=7,cover=99,trades=31,win=32,withoutBest=100,halted=False)
        row=dict(key="规则",eligible=True,activity=dict(windows=4),early=sample,late=sample,stress=9)
        chart=dict(prices={"X":[]},window=dict(end=self.base,split="2025-01-01"),rows=[row])
        with db.tx():
            db.put(library.CHART,chart)
            db.put("unified:v1:state",state)
            db.put("library:v1:status",dict(ok=True))
        self.assertEqual(pilot.select(db,self.view)["pending"],{"X":"买入"})
        self.assertIsNone(pilot.select(db,dict(self.view,model=self.model)))
        self.assertIsNone(pilot.select(db,dict(self.view,session="other")))
        for attr,value in [("stress",0),("activity",dict(windows=4,missed=1)),("eligible",False)]:
            with db.tx():
                db.put(library.CHART,dict(chart,rows=[dict(row,**{attr:value})]))
            self.assertIsNone(pilot.select(db,self.view))

    def test_immutable_pair_once(self):
        db=self.db
        review.tick(db,self.t)
        self.model["pending"].clear()
        review.tick(db,self.t+timedelta(minutes=15))
        with db.tx():
            db.put("pulse:v1:strategy:"+self.d+":k",{"X":"10:03"})
        for _ in range(2):
            review.tick(db,self.t.replace(hour=16))
        data=review.panel(db)
        row=data["reports"][0]["rows"][0]
        self.assertEqual(row["status"],"候选待确认")
        self.assertEqual(row["confirmedAt"],"10:03")
        self.assertEqual((row["move"],row["low"],row["excess"]),(5,-4,4))
        self.assertEqual(len(data["reports"]),1)
        self.assertEqual(data["groups"][0]["count"],1)
        self.assertEqual(data["groups"][0]["mode"],"试运行")
        self.assertEqual(data["groups"][0]["hits"],1)

    def test_no_retroactive_calls(self):
        review.tick(self.db,self.t.replace(hour=9,minute=30))
        review.tick(self.db,self.t.replace(hour=16))
        d=review.panel(self.db)
        self.assertIsNone(d["reports"][0]["planAt"])
        self.assertEqual(d["groups"],[])
        self.assertEqual(d["reports"][0]["rows"][0]["outcome"],"仅行情")

    def test_risk_and_missing(self):
        self.view["market"]["rows"]["X"]["exit"]="资金转弱"
        review.freeze(self.db,self.t)
        plan=self.db.get(review.KEY+":plan:"+self.d)
        raw=self.db.get(library.CACHE)
        result=review.review(raw,self.d,plan,self.t.replace(hour=16))
        self.assertEqual(result["rows"][0]["outcome"],"触及跌幅 3%")
        result=review.review(dict(raw,bars={}),self.d,plan,self.t.replace(hour=16))
        self.assertIsNone(result["rows"][0]["label"])

    def test_delivery_and_privacy(self):
        sender=Mock()
        for hour in (8,8,16,16):
            t=self.t.replace(hour=hour)
            review.tick(self.db,t)
            with patch.object(delivery.time,"time",return_value=t.timestamp()), patch.object(store,"now",return_value=t):
                delivery.deliver(self.db,sender)
        self.assertEqual(sender.send.call_count,2)
        for call in sender.send.call_args_list:
            self.assertIn("样本股",call.args[0])
            self.assertNotIn("成本",call.args[0])
        self.assertIn("盘前",sender.send.call_args_list[0].args[0])
        self.assertIn("复盘",sender.send.call_args_list[1].args[0])

    def test_expiry_and_recipient(self):
        db=self.db
        review.freeze(db,self.t)
        with db.tx():
            db.channel="ding"
            delivery.queue_digest(db,self.t)
            self.assertEqual(db.conn.execute("SELECT count(*) FROM alerts").fetchone()[0],0)
            db.channel="feishu"
            delivery.queue_digest(db,self.t)
        sender=Mock()
        with patch.object(delivery.time,"time",return_value=self.t.replace(hour=9,minute=30).timestamp()):
            delivery.deliver(db,sender)
        sender.send.assert_not_called()
        self.assertEqual(db.conn.execute("SELECT status FROM alerts").fetchone()[0],"expired")

    def test_missing_minutes_are_not_fabricated(self):
        with self.db.tx():
            self.db.put(pulse.KEY+":minute:"+self.d+":570",dict(day=self.d,mode="试运行"))
            self.db.put(pulse.KEY+":minute:"+self.d+":571",dict(day=self.base))
        tape=review.minutes(self.db,self.d)
        self.assertEqual(len(tape["samples"]),1)
        self.assertEqual(len(tape["missing"]),236)
        self.assertIn("09:31",tape["missing"])
        self.assertNotIn("12:00",tape["missing"])

    def test_intraday_same_strategy_and_risk_veto(self):
        def evaluate(**kwargs):
            q=dict(code="X",group="强势",minuteCandidate=True,pct=2,open=10,prev=10,buy="观察",stat={"n":33})
            v=dict(phase="普涨",pool=["X"],rows=[dict(q,**kwargs)],missing=[])
            pulse.apply_strategy(self.db,self.t+timedelta(hours=1),v)
            return v["rows"][0]
        self.assertEqual(evaluate()["buy"],"仅模拟跟踪")
        self.assertFalse(evaluate(minuteCandidate=False)["confirmed"])
        self.assertFalse(evaluate(open=10.3)["confirmed"])
        self.assertEqual(evaluate(group="风险")["buy"],"回避")
        self.view["model"]=self.model
        self.assertEqual(evaluate()["buy"],"候选，待账户核验")
        self.model["pending"].clear()
        self.assertFalse(evaluate()["confirmed"])
