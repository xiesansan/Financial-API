"""No network, customer data or order path."""
from datetime import datetime, timedelta
from math import sin
from unittest import TestCase
from unittest.mock import patch

from watch_alerts import paper as p, paper_engine as e
from watch_alerts.store import SH, Store

A,B = "600000.SH","600001.SH"
T = datetime(2026,12,25,10,0,tzinfo=SH)
P = {A:1000,B:2000,e.INDEX:300000}


def series():
    out = []
    for i in range(500):
        prices = {A:1000+round(100*sin(i/4)),B:2000+i,e.INDEX:300000+i}
        out.append((str((T-timedelta(days=500-i)).date()),prices,prices))
    return out


class PaperTests(TestCase):
    def setUp(self):
        self.db = Store(":memory:")
        self.addCleanup(self.db.conn.close)
        with self.db.tx():
            self.db.put("watch",{A:{},B:{}})
            self.db.put("calendar:20261225",True)
            self.db.put("account",{"positions":{"600099.SH":{}}})

    def test_lot_cost_barriers_tplus1_and_slippage(self):
        a=e.account([e.STYLES[0],3,30,5])
        a["pending"]={A:"买入"}
        fill=e.execute(a,"01",P,P)[0]
        self.assertEqual(fill[2]%100,0)
        self.assertGreater(fill[3],P[A])
        self.assertLessEqual(a["lots"][A]["basis"],e.CAPITAL*.3)
        self.assertGreater(a["fees"],500)
        a["pending"]={A:"止损"}
        self.assertFalse(e.execute(a,"01",P,P))
        self.assertFalse(e.execute(a,"02",P|{A:900},P))
        self.assertFalse(e.execute(a,"02",P,P,[A]))
        exit=e.execute(a,"03",P,P)[0]
        self.assertLess(exit[-1],0)
        self.assertEqual(a["cash"],e.CAPITAL+exit[-1])
        self.assertEqual(e.stats(a)["win"],0)
        self.assertFalse(a["lots"])

    def test_holdout_cannot_change_selection(self):
        x=series()
        y=x[:380]+[(day,op,price|{A:1400}) for day,op,price in x[380:]]
        a,b=e.select(x),e.select(y)
        self.assertEqual(a["trials"],27)
        for u,v in zip(a["rows"],b["rows"]):
            self.assertEqual(u["test"]["config"],v["test"]["config"])
        self.assertNotEqual(a["rows"][-1]["test"]["ret"],b["rows"][-1]["test"]["ret"])
        self.assertRaises(ValueError,e.select,x[:259])

    def test_gate_rejects_lucky_or_losing_winners(self):
        r=dict(test=dict(ret=4,trades=7),valid=dict(ret=1))
        live=dict(ret=4,trades=12,win=66,realized=300,drawdown=8)
        base=dict(ret=1)
        self.assertTrue(e.eligible(r,base,live,base,60))
        for bad in [dict(trades=11),dict(ret=-1,win=99),dict(ret=.5),dict(drawdown=12.1),
                    dict(realized=-1),dict(win=54)]:
            self.assertFalse(e.eligible(r,base,live|bad,base,60))
        self.assertFalse(e.eligible(r,base,live,base,59))

    def feed(self,at,volume):
        for s,price in P.items():
            self.db.put(("index:" if s==e.INDEX else "quote:")+s,
                        dict(price=price,prev=price/100,volume=volume,trade=at.timestamp()))

    def test_live_restart_and_watchlist_isolation(self):
        with patch.object(p,"history",return_value=series()[:-1]+[("2026-12-24",P,P)]) as h, \
                patch.object(p,"now",return_value=T) as clock:
            with self.db.tx():
                self.feed(T,100)
            p.tick(self.db,T)
            self.assertEqual(h.call_args.args[2],[A,B])
            self.assertEqual(p.panel(self.db)["runs"][0]["live"][-1]["shares"],{})
            t=T+timedelta(minutes=5)
            clock.return_value=t
            p.tick(self.db,t)
            self.assertEqual(self.db.get(p.KEY)["ticks"],1)
            with self.db.tx():
                self.feed(t,200)
            p.tick(self.db,t)
            p.tick(self.db,t)
            self.assertEqual(self.db.get(p.KEY)["ticks"],2)
            self.assertEqual(set(p.panel(self.db)["runs"][0]["live"][-1]["shares"]),{A,B})
            with self.db.tx():
                self.db.put("watch",{})
            self.assertFalse(p.panel(self.db)["runs"])
            p.tick(self.db,t)
            self.assertEqual(h.call_count,1)
            self.assertFalse(self.db.get(p.KEY)["runs"])
        self.assertEqual(self.db.conn.execute("select count(*) from ledger").fetchone()[0],0)
        self.assertIsNone(self.db.get("broker:latest"))

    def test_only_one_confirmed_missing_close(self):
        s=dict(through="2026-12-23",hist=[P]*20)
        self.assertFalse(p.align(self.db,s,T,P))
        self.db.put("calendar:20261224",True)
        self.assertTrue(p.align(self.db,s,T,P))
        self.assertEqual(s["through"],"2026-12-24")
        self.assertFalse(p.align(self.db,s,T,P|{A:1010}))

    def test_archive_survives_subsequent_deterioration(self):
        scores=[e.account([f,7,30,5]) for f in (*e.STYLES,e.BASE)]
        rows=[dict(test=dict(ret=4,trades=8),valid=dict(ret=2)) for _ in scores]
        rows[-1]["test"]["ret"]=1
        scores[0].update(wins=10,trades=15,gain=80000,loss=40000,nav=e.CAPITAL+40000)
        c=dict(id="trial",accounts=scores,days=59,saved=[],market=0,model=dict(rows=rows))
        state=dict(day="2026-12-24",archive=[],pool=[A,B])
        with self.db.tx():
            p.review(self.db,state,c)
            c["days"]=79
            scores[0]["loss"]=90000
            p.review(self.db,state,c)
        self.assertEqual(c["saved"],[0])
        self.assertEqual(len(state["archive"]),1)
        self.assertEqual(self.db.get(p.KEY+":archive:trial:0")["live"]["realized"],400)

    def test_rolling_generation_and_watch_change(self):
        mock=series()[:-1]+[("2026-12-24",P,P)]
        with patch.object(p,"history",return_value=mock),patch.object(p,"now",return_value=T):
            p.tick(self.db,T)
            with self.db.tx():
                state=self.db.get(p.KEY)
                state["runs"][0]["days"]=20
                state["date"]="2026-12-24"
                self.db.put(p.KEY,state)
            p.tick(self.db,T+timedelta(seconds=1))
            self.assertEqual(len(p.panel(self.db)["runs"]),2)
            with self.db.tx():
                self.db.put("watch",{A:{}})
            self.assertEqual(p.panel(self.db)["runs"],[])
            self.assertEqual(p.panel(self.db)["pool"],[A])

    def test_history_only_requests_watch_and_index(self):
        def fetch(db,at,path,params):
            rows=[dict(date_ms=int((T-timedelta(days=i)).timestamp()*1000),volume=3,
                       open_price=13,close_price=13) for i in range(301)]
            if "index" in path:
                self.assertEqual(params["thscode"],e.INDEX)
                return dict(item=rows)
            self.assertEqual(params["thscodes"],A+","+B)
            return dict(item=[dict(thscode=s,item=rows) for s in [A,B]])
        with patch.object(p.network,"fetch",side_effect=fetch):
            data=p.history(self.db,T,p.universe(self.db))
        self.assertEqual(len(data),300)
        self.assertEqual(data[-1][0],"2026-12-24")

    def test_market_defense_and_account_brake(self):
        cfg=[e.STYLES[0],3,30,5]
        hist=[P]*20
        a=e.account(cfg)
        e.plan(a,hist,P|{A:1030,e.INDEX:270000},True)
        self.assertFalse(a["pending"])
        e.plan(a,hist,P|{A:1030},True)
        self.assertEqual(a["pending"],{A:"买入"})
        e.execute(a,"01",P,P)
        a["peak"]=e.CAPITAL*2
        e.plan(a,hist,P,False)
        self.assertEqual(a["pending"],{A:"账户回撤"})
