import json
from pathlib import Path
from copy import deepcopy
from datetime import datetime,timedelta
from unittest import TestCase
from unittest.mock import patch
from watch_alerts import unified as u,cycle_engine as e,cycle_lab as c,drivers,combined,portal,store
from watch_alerts import evolution,focus,advice,library,broker,pulse
from test_watch_dual import T,D,A,B,SRC
from test_watch_drivers import fixture


class Unified(TestCase):
    def setUp(self):
        self.db=db=store.Store(":memory:")
        self.addCleanup(db.conn.close)
        self.at=datetime(2026,12,25,18,tzinfo=store.SH)
        m,v,_,lab,log,bars,_=fixture(self.at)
        day=lab["day"]
        x=v["context"]
        x["rows"]["X"]["org"]=1000
        lab.update(e.experiment(["X"]))
        lab.update(day=day,prices={"X":1019},stress=deepcopy(lab))
        lab["stress"]["day"]=day
        v.update(pool=lab["pool"])
        data=dict(funds={"X":[]},etfs=[dict(change=.5,stocks={})]*4)
        env=combined.environment(x,data,m["current"]["values"])
        ctx=combined.signals(x,data,env,lab["history"])
        p=dict(day=day,baseAt=v["at"],pool=["X"],env=env,data=data,rows=ctx["rows"],at=v["at"])
        pair=library.cohort(["X"],{"X1":dict(family="强势",n=5,stage="B",stop=7,gate=False)})
        with db.tx():
            db.put("watch",{"X":{}})
            db.put(c.KEY,lab)
            db.put(c.KEY+":daily:"+day,log)
            db.put(drivers.KEY,v)
            db.put(combined.KEY,p)
            db.put(library.CACHE,dict(pool=["X"],series=bars,end=day))
            db.put(library.KEY,dict(day=day,pool=["X"],session="1",pairs=[pair]))
            db.put(library.PANEL,dict(day=day,pool=["X"],rows=[]))
            db.put(library.CHART,dict(window=dict(end=day),rows=[],prices={"X":[]}))
            db.put(library.KEY+":status",dict(ok=True))
            db.put(evolution.KEY,dict(day=day,pool=["X"],session="1",groups=[],generation=1))
        for target,kw in ((focus,dict(SOURCE=Path("no-source-test"))),(store,dict(now=lambda:self.at))):
            patcher=patch.multiple(target,**kw)
            patcher.start()
            self.addCleanup(patcher.stop)

    def first(self):
        with patch.object(u.daybook,"save") as save:
            u.tick(self.db,self.at)
            u.tick(self.db,self.at)
            self.assertEqual(save.call_count,1)
        return self.db.get(u.KEY+":frame:2026-12-25")

    def test_initialization_and_scope(self):
        f=self.first()
        v=evolution.published(self.db)
        self.assertEqual(v["trials"],29)
        self.assertEqual(set(r["source"] for r in v["rank"]),{u.CYCLE,u.EXTERNAL,u.JOINT})
        self.assertFalse(v["model"])
        self.assertTrue(f["signals"]["shared"]["complete"])
        self.assertEqual(f["signals"]["drivers"]["order"],["X"])
        self.assertEqual(portal.strategy_status(self.db)["unified"]["rows"]["X"]["result"],"观察")
        with self.db.tx():
            self.db.put("watch",{"Y":{}})
        self.assertFalse(evolution.published(self.db))
        self.assertIsNone(portal.strategy_status(self.db)["unified"])

    def test_no_stale_fallback(self):
        with self.db.tx():
            self.db.put(evolution.SIGNAL,dict(model=dict(id=[1,"G",["test"]])))
            self.db.put(drivers.KEY,{})
        u.tick(self.db,self.at)
        self.assertFalse(evolution.published(self.db))
        self.assertIsNone(self.db.get(u.KEY))

    def test_cost_pair_and_strict_gate(self):
        f=self.first()
        state=self.db.get(u.KEY+":state")
        for g in state["pairs"][0]:
            g["accounts"][-1].update(windows=[-1,0,-1])
            for a in g["accounts"][:-1]:
                if a["source"]==u.JOINT:
                    a.update(windows=[2,2,2],nav=16000000,trades=18,days=180,
                             wins=11,losses=7,gain=1300000,loss=300000,best=230000,clean=180,observed=True,
                             activity=dict(windows=5,missed=0,exempt=0))
        state["days"]=179
        self.assertFalse(u.evaluate(state,f)["model"])
        state["days"]=180
        self.assertEqual(u.evaluate(state,f)["model"]["source"],u.JOINT)
        state["pairs"][0][1]["accounts"][-2]["loss"]=1200000
        self.assertFalse(u.evaluate(state,f)["model"])

    def test_daily_replay_roundtrip(self):
        f=self.first()
        state=self.db.get(u.KEY+":state")
        for i in range(1,121):
            f["prev"]=f["day"]
            f["day"]=str(self.at.date()+timedelta(days=i))
            state=json.loads(store.dump(state))
            u.advance(state,deepcopy(f))
            if i%60==0:
                u.check_replay(self.db,state,deepcopy(f))
                state["checked"]=f["day"]
            with self.db.tx():
                self.db.put(u.KEY+":frame:"+f["day"],f)
        state["pairs"][0][0]["accounts"][0]["cash"]+=1
        with self.assertRaises(ValueError):
            u.check_replay(self.db,state,deepcopy(f))

    def test_replay_after_cohort_changes(self):
        f=self.first()
        state=self.db.get(u.KEY+":state")
        for i in range(1,61):
            f["prev"],f["day"]=f["day"],str(self.at.date()+timedelta(days=i))
            if i==20:
                f["specs"]["new"]=dict(next(iter(f["specs"].values())),serial=3)
            if i==40:
                del f["specs"][next(iter(f["specs"]))]
            u.advance(state,deepcopy(f))
            with self.db.tx():
                self.db.put(u.KEY+":frame:"+f["day"],f)
        u.check_replay(self.db,state,deepcopy(f))
        self.assertEqual(state["pairs"][1][0]["accounts"][0]["days"],40)

    def test_mismatch_late_and_job_failure_withdrawal(self):
        with patch.object(u.daybook,"save") as save:
            u.tick(self.db,self.at+timedelta(days=3))
            save.assert_not_called()
        self.first()
        with self.db.tx():
            self.db.put(u.KEY+":job",dict(ok=False))
        self.assertFalse(evolution.published(self.db))
        self.assertIsNone(portal.strategy_status(self.db)["unified"])

    def test_other_qualified_exit_blocks_buy(self):
        f=self.first()
        state=self.db.get(u.KEY+":state")
        for g in state["pairs"][0]:
            g["accounts"][-1].update(windows=[-1,0,-1])
            candidates=[a for a in g["accounts"][:-1] if a["stage"]=="H"][:2]
            for i,a in enumerate(candidates):
                a.update(windows=[2,2,2],nav=16000000-i*10000,trades=18,days=180,
                         wins=11,losses=7,gain=1300000,loss=300000,best=230000,clean=180,observed=True,
                         pending={"X":"买入" if i==0 else "行业转弱"},
                         activity=dict(windows=5,missed=0,exempt=0))
        state["days"]=180
        report=u.evaluate(state,f)
        self.assertEqual(report["qualified"],2)
        self.assertEqual(report["conflicts"],["X"])
        self.assertEqual(u.resolve(report,None)["X"]["result"],"信号冲突，暂停")

    def test_incomplete_blocks_and_missing_calendar(self):
        f=self.first()
        f["signals"]["shared"]["rows"]["X"]["blocks"]=["资金转弱"]
        for g in u.initialize(f,f["specs"]):
            for a in g["accounts"][:-1]:
                self.assertFalse(a["pending"])
        f["prev"]="2026-12-01"
        with self.assertRaises(ValueError):
            u.advance(self.db.get(u.KEY+":state"),f)

    def test_decision_veto_and_privacy(self):
        pool=sorted([A,B])
        market=dict(rows={s:dict(blocks=[],exit="",sector="行业",support=[],themes=[]) for s in pool},
                    limit=60,cycle="偏强",flows="扩份")
        v=dict(pool=pool,day=D,session="test",model=dict(pending={B:"买入"}),market=market,conflicts=[])
        q={s:dict(trade=T.timestamp(),price=1000,prev=10) for s in pool}
        minute=dict(pool=pool,day=str(T.date()),stamp=T.timestamp()*1000,phase="普涨",rows=[dict(code=s,group="强势") for s in pool])
        with self.db.tx():
            self.db.put("watch",{s:{} for s in pool})
            self.db.put("focus",focus.parse(SRC))
            self.db.put("calendar:20261224",True)
            self.db.health("focus","ok")
            self.db.put(c.KEY,dict(pool=pool,day=D,session="test"))
            self.db.put(broker.KEY,dict(ts=T.timestamp(),status="ok",asof=T.isoformat(),positions=[],cash=5000))
        def action():
            with self.db.tx():
                self.db.put(u.KEY,v)
                self.db.put(pulse.KEY,minute)
            return next(r for r in advice.build(self.db,T,q)["rows"] if r["symbol"]==B)["action"]
        self.assertTrue(action().startswith("买入"))
        minute["missing"]=[A]
        self.assertFalse(action().startswith("买入"))
        minute["missing"]=[]
        v["conflicts"]=[B]
        self.assertFalse(action().startswith("买入"))
        v["conflicts"]=[]
        minute["phase"]="普跌"
        self.assertEqual(action(),"回避")
        minute.update(phase="普涨",stamp=(T.timestamp()-121)*1000)
        self.assertFalse(action().startswith("买入"))
        self.assertNotIn("cash",store.dump(u.resolve(v,minute)))
