import unittest
from copy import deepcopy
from datetime import datetime,timedelta
from unittest.mock import patch
from watch_alerts import advice,broker,cycle_engine as e,cycle_lab as c,evolution as ev,focus
from watch_alerts.store import Store,SH

A,B="600001.SH","000002.SZ"
T=datetime(2026,12,25,10,tzinfo=SH)
D="2026-12-24"
SRC="retcode=0&SelfStock=600001|000002|588001|159001|AU9999|IXIC|,17|33|17|33|81|88|&num=6&Rtime=20261224093000"


class Dual(unittest.TestCase):
    def setUp(self):
        db=self.db=Store(":memory:")
        self.addCleanup(db.conn.close)
        p=patch.object(focus,"SOURCE")
        self.source=p.start()
        self.addCleanup(p.stop)
        self.source.is_file.return_value=True
        with db.tx():
            db.put("focus",focus.parse(SRC))
            db.put("watch",{A:dict(risk=900),"600090.SH":{}})
            db.put("calendar:20261224",True)
            db.health("focus","ok")
            db.put(broker.KEY,dict(ts=T.timestamp(),status="ok",asof=T.isoformat(),
                   positions=[dict(symbol=A,cost=11),dict(symbol="600099.SH",cost=10)],cash=5000))
            db.put(ev.SIGNAL,dict(pool=sorted([A,B]),day=D,model=dict(pending={B:"买入"})))

    def test_pool_is_not_positions_or_manual_alerts(self):
        self.assertEqual(focus.watch(self.db),{A:dict(risk=900),B:{}})
        self.assertRaises(ValueError,focus.parse,SRC.replace("num=6","num=2"))
        self.assertRaises(ValueError,focus.parse,SRC.replace("code=0","code=1"))
        self.assertNotIn("588001.SH",focus.parse(SRC)["pool"])

    def test_advice_unions_and_fails_closed(self):
        db=self.db
        q={s:dict(trade=T.timestamp(),price=1000,prev=10) for s in [A,B,"600099.SH"]}
        r=advice.build(db,T,q)
        self.assertEqual(len(r["rows"]),3)
        by={x["symbol"]:x for x in r["rows"]}
        self.assertTrue(by[A]["risks"])
        self.assertIn("买入候选",by[B]["action"])
        self.assertFalse(by["600099.SH"]["watched"])
        for rec in (advice.build(db,T+timedelta(minutes=7),q),advice.build(db,T,{B:q[B]})):
            self.assertFalse(any("买入候选" in x["action"] for x in rec["rows"]))
        with db.tx():
            db.put("focus",dict(pool=[B],time=T.isoformat()))
        self.assertIsNone(advice.build(db,T,q)["model"])

    def test_dual_cost_gate(self):
        a=e.experiment([A,B])
        a["day"]=D
        a["accounts"][-1].update(windows=[-1,0,-1])
        a["accounts"][1].update(windows=[2,2,2],nav=16000000,trades=18,days=180,
                wins=11,losses=7,gain=1300000,loss=300000,best=230000,clean=180,observed=True)
        b=deepcopy(a)
        self.assertEqual(len(ev.select([[a,b]],D)[0]),1)
        b["accounts"][1]["loss"]=1200000
        self.assertFalse(ev.select([[a,b]],D)[0])
        self.assertFalse(ev.select([[a,a]],"2026-12-23")[0])

    def test_transaction_once_and_private_notification(self):
        db=self.db
        with db.tx():
            db.put("calendar:20261225",True)
        q={s:dict(trade=T.timestamp(),price=1000,volume=400,amount=4000,prev=10)
           for s in [A,B,"600099.SH"]}
        with patch.object(advice,"prices",return_value=q),patch.object(advice,"now",return_value=T),patch.object(broker,"load",return_value={}):
            advice.tick(db,T)
            advice.tick(db,T)
        alerts=db.conn.execute("select body,status from alerts").fetchall()
        self.assertEqual(len(alerts),1)
        self.assertEqual(alerts[0]["status"],"local")
        self.assertNotIn(A[:6],alerts[0]["body"])
        self.assertNotIn("600099",alerts[0]["body"])
        self.assertEqual(len(db.get(advice.KEY+":20261225")["rows"]),3)
        self.assertIsNone(db.get("trial:q:600099.SH"))
        self.assertEqual(db.get("trial:q:"+A)["volume"],400)

    def test_generate_neighbours_and_keep_simulation_independent(self):
        db=self.db
        state=e.experiment([A,B])
        px={A:1000,B:1500,e.v1.INDEX:320000}
        state.update(history=[px]*20,prices={A:1000,B:1500},session=D)
        state["stress"]=deepcopy(state)
        env=dict(long="偏强",short="上行",mood="扩散",sectors={})
        for i in range(62):
            d=str(T.date()+timedelta(days=i))
            op={A:1000+i,B:1500}
            close=op|{e.v1.INDEX:320000}
            for j,v in enumerate([state,state["stress"]]):
                e.step(v,d,op,close,env,{},stress=j+1)
            with db.tx():
                db.put(c.KEY+":daily:"+d,dict(opening=op,prices=close,pool=sorted([A,B])))
                ev.evaluate(db,state)
                ev.evaluate(db,state)
        self.assertIsNone(db.get(ev.SIGNAL)["model"])
        self.assertEqual(db.get(ev.SIGNAL)["trials"],37)
        self.assertEqual(db.get(ev.SIGNAL)["generation"],2)
        self.assertEqual(db.conn.execute("select count(*) from ledger").fetchone()[0],0)
