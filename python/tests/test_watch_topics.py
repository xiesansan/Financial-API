"""Synthetic prices in isolated memory only, exercising the production replay path."""
from datetime import datetime,timedelta
from math import sin
from unittest import TestCase
from unittest.mock import patch
from watch_alerts import store,library as lib,market,gold,recipes,cycle_lab as c,portal


def raw(at,code,index=False):
    start=at-timedelta(days=899)
    return dict(thscode=code,item=[dict(date_ms=market.millis(start+timedelta(days=i)),
            open_price=round(20+i*.006+sin(i/8),3),
            close_price=round(20+i*.006+sin((i+1)/8),3),volume=20000) for i in range(900)])


def demo(db,at):
    pool=["X"]
    end=str(at.date())
    source=raw(at,"X")
    idx=raw(at,c.INDEX)
    specs={"M":recipes.infer("moving average","")}
    lab=dict(pool=pool,day=end)
    state=dict(tested=["M"],ideas={"M":{"spec":specs["M"]}})
    with patch.object(lib.network,"fetch",side_effect=[idx,{"item":[source]},raw(at,gold.FUND)]) as get:
        lib.chart(db,state,lab,at)
        lib.chart(db,state,lab,at)
        gold.tick(db,at)
        gold.tick(db,at)
        assert get.call_count==3
    return dict(time=at.isoformat(),count=1,day=end,registry=[],library=None,
                chart=db.get(lib.CHART),gold=db.get(gold.PANEL))


class Topics(TestCase):
    def setUp(self):
        self.db=store.Store(":memory:")
        self.addCleanup(self.db.conn.close)
        self.t=datetime(2026,12,25,17,tzinfo=store.SH)

    def test_source_scope(self):
        rows=[("NYSE momentum","https://example.org/us","US stock"),
              ("沪深 A 股 10 日均线","https://example.org/cn",""),
              ("Momentum in the Chinese stock market","https://example.org/market",""),
              ("Hong Kong vs Chinese stocks","https://example.org/hk","")]
        state={}
        with patch.object(recipes,"papers",return_value=rows):
            lib.fetch(state,self.t)
        self.assertIn(rows[1][1],state["docs"])
        self.assertIn(rows[2][1],state["docs"])
        self.assertNotIn(rows[0][1],state["docs"])
        self.assertNotIn(rows[3][1],state["docs"])
        self.assertEqual(recipes.infer(rows[1][0],"")["n"],10)
        self.assertEqual(recipes.infer(rows[1][0],"")["family"],"均线")

    def test_replay_consistency_and_visibility(self):
        snap=demo(self.db,self.t)
        graph=snap["chart"]
        self.assertEqual(len(graph["prices"]["X"]),900)
        self.assertTrue(any(x["fills"] for x in graph["rows"]))
        self.assertEqual(len(graph["rows"]),18)
        for r in graph["rows"]:
            sales=[x for x in r["fills"] if x[-1] is not None]
            self.assertEqual(len(sales),r["late"]["trades"]+r["early"]["trades"])
            for day,s,why,q,p,net in r["fills"]:
                self.assertGreater(q,0)
                self.assertIn(day,dict(graph["prices"][s]))
                self.assertEqual(why=="买入",net is None)
        self.assertIsNone(portal.strategy_status(self.db)["chart"])
        g=snap["gold"]
        self.assertEqual(g["capital"],400000)
        self.assertEqual(len(g["rows"]),6)
        self.assertTrue(all(r["live"]["nav"]==400000 and r["live"]["days"]==0 for r in g["rows"]))
        self.assertNotIn("X",g["symbol"])

    def test_gold_executes_after_signal_and_charges_cost(self):
        bars=[[str(i),10000,10000] for i in range(150)]
        bars[-2][2]=10200
        bars[-1][1]=10300
        self.assertFalse(gold.replay(bars,121,149,"均线",20)["fills"])
        outcome=gold.replay(bars,121,150,"均线",20)
        self.assertEqual(outcome["fills"][0][:3],["149","买入",10300])
        self.assertLess(outcome["nav"],400000)
        self.assertEqual(outcome["units"]%100,0)
        self.assertGreaterEqual(outcome["nav"],gold.replay(bars,121,150,"均线",20,2)["nav"])

    def test_gold_rejects_wrong_symbol_and_duplicates(self):
        wrong=raw(self.t,"bad")
        dup=raw(self.t,gold.FUND)
        dup["item"].append(dup["item"][-1])
        for i,r in enumerate([wrong,dup]):
            with patch.object(gold.network,"fetch",return_value=r):
                gold.tick(self.db,self.t+timedelta(hours=i))
            self.assertIn("error",self.db.get(gold.PANEL))
            self.assertFalse(self.db.get(gold.KEY+":bars"))
