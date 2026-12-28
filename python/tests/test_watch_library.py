from datetime import datetime,timedelta
from unittest import TestCase
from unittest.mock import patch
import math
from watch_alerts import recipes, library as lib, evolution, store,cycle_lab as c


def example(n=440):
    start=datetime(2024,1,1)
    data=[]
    for i in range(n):
        day=str((start+timedelta(days=i)).date())
        close={"X":1000+round(130*math.sin(i/7)),c.INDEX:300000}
        data.append((day,{"X":data[-1][2]["X"] if i else 1000},close,
            dict(long=recipes.PHASES[i//45%3],short="上行",sectors={},mood="中性"),{}))
    return data


def lab(rows):
    return dict(pool=["X"],day=rows[-1][0],prices={"X":rows[-1][2]["X"]},session="s",
                history=[r[2] for r in rows[-20:]])


def audit(row):
    return dict(day=row[0],opening=row[1],prices=row[2],signals=row[3],mapping={},pool=["X"])


class Warehouse(TestCase):
    def setUp(self):
        self.db=store.Store(":memory:")
        self.addCleanup(self.db.conn.close)
        self.data=example()
        self.t=datetime(2026,12,26,10,tzinfo=store.SH)
        with self.db.tx():
            self.db.put("watch",{"X":{}})
            self.db.put(c.KEY,lab(self.data[:-2]))

    def test_source_is_not_executable_and_dedup(self):
        self.assertIsNone(recipes.infer("unrelated weather","arbitrary code"))
        self.assertEqual(recipes.infer("Momentum in stocks","12-day trailing stop")["n"],12)
        self.assertEqual(recipes.clean("<p>moving average</p>"),"moving average")
        state={}
        with patch.object(recipes,"papers",return_value=[("Momentum","https://x.test","")]) as f:
            lib.fetch(state,self.t)
            lib.fetch(state,self.t)
            self.assertEqual(f.call_count,len(recipes.FEEDS))
            n=len(state["ideas"])
            lib.fetch(state,self.t+timedelta(days=7))
            self.assertEqual(len(state["ideas"]),n)
            self.assertEqual(f.call_count,2*len(recipes.FEEDS))

    def test_failed_feed_isolated(self):
        state={}
        with patch.object(recipes,"papers",side_effect=TimeoutError) as f:
            lib.fetch(state,self.t)
            lib.fetch(state,self.t+timedelta(hours=1))
            self.assertEqual(f.call_count,len(recipes.FEEDS))
            self.assertTrue(state["ideas"])
            self.assertFalse(any(x["ok"] for x in state["feeds"].values()))

    def test_split_no_future_changes_early(self):
        spec={"M":recipes.infer("momentum","")}
        r,window=lib.replay(["X"],spec,self.data)
        self.assertEqual(len(r),3)
        self.data[-1][2]["X"]=1900
        q,_=lib.replay(["X"],spec,self.data)
        for k in r:
            self.assertEqual(r[k]["early1"],q[k]["early1"])
            self.assertGreater(r[k]["late1"]["days"],100)

    def test_durable_daily_and_catch_up(self):
        db=self.db
        with patch.object(recipes,"papers",return_value=[]),patch.object(lib,"history",return_value=self.data[:-2]) as hist:
            lib.run(db,self.t)
            self.assertIsNone(db.get(lib.PANEL)["model"])
            with db.tx():
                db.put(c.KEY,lab(self.data))
                for bar in self.data[-2:]:
                    db.put(c.KEY+":daily:"+bar[0],audit(bar))
            lib.run(db,self.t)
            first=db.get(lib.KEY)
            lib.run(db,self.t)
            self.assertEqual(hist.call_count,1)
            self.assertEqual(first,db.get(lib.KEY))
            v=lib.panel(db)
            self.assertEqual(len(v["recent"]),2)
            self.assertEqual(len(v["rows"]),9)
            self.assertTrue(all(x["live"]["days"]==1 for x in v["rows"]))
            self.assertIsNone(db.get(evolution.SIGNAL))

    def test_gates(self):
        y={k:dict(trades=21,win=85,ret=5,shadow=2,withoutBest=200,drawdown=2,cover=99)
           for k in ["late1","late2","early1","early2"]}
        self.assertTrue(lib.admit(y))
        y["late2"]["withoutBest"]=-100
        self.assertFalse(lib.admit(y))
        y["late2"].update(trades=1,win=100,withoutBest=20)
        self.assertFalse(lib.admit(y))

    def test_stale_champion_never_exported(self):
        d=self.db
        with d.tx():
            d.put(evolution.SIGNAL,dict(day="x",pool=["X"],model=None))
            d.put(lib.KEY+":status",dict(ok=True))
            d.put(lib.PANEL,dict(day="y",pool=["X"],model=dict(score=2)))
            self.assertIsNone(evolution.published(d)["model"])
            d.put(lib.PANEL,dict(day="x",pool=["X"],model=dict(score=2)))
            self.assertEqual(evolution.published(d)["model"]["score"],2)
            d.put(lib.KEY+":status",dict(ok=False))
            self.assertIsNone(evolution.published(d)["model"])
