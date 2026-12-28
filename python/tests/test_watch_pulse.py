from datetime import datetime,timedelta
from unittest import TestCase
from unittest.mock import patch
from watch_alerts import store,pulse,market,library


def quotes(t,n=7,px=10.2,vol=800):
    def quote(s,p):
        return dict(thscode=s,open_price=10,prev_price=10,last_price=p,volume=vol,high_price=p)
    return (dict(timestamp=market.millis(t),total=10,item=[
        quote(str(i),px if i<n else 9.9) for i in range(10)]),
        dict(item=[quote(code,10.1) for code in pulse.INDEX]))


class Pulse(TestCase):
    def setUp(self):
        self.t=datetime(2026,12,25,9,30,12,tzinfo=store.SH)
        self.db=store.Store(":memory:")
        self.addCleanup(self.db.conn.close)
        with self.db.tx():
            self.db.put("watch",{"0":{},"8":{}})
            self.db.put("calendar:20261225",True)

    def test_breadth(self):
        for n,phase in [(7,"普涨"),(5,"分化"),(3,"普跌")]:
            d=pulse.inspect(*quotes(self.t,n),["0","8"],{})
            self.assertEqual(d["phase"],phase)
            self.assertEqual(len(d["rows"]),2)

    def test_alert_once_and_session_visibility(self):
        d=self.db
        d.notify=True
        d.channel="feishu"
        for j in (0,1):
            t=self.t+timedelta(minutes=j)
            with patch.object(pulse,"snapshot",return_value=quotes(t,1,10.2+j*.02,800+j)):
                pulse.tick(d,t)
        row=pulse.panel(d,t,["0","8"])["data"]["rows"][0]
        self.assertEqual(row["buy"],"回避")
        self.assertEqual(row["group"],"强势")
        self.assertIsNone(pulse.panel(d,t,["0"])["data"])
        self.assertIsNone(pulse.panel(d,t+timedelta(minutes=3),["0","8"])["data"])
        alerts=d.conn.execute("SELECT body FROM alerts").fetchall()
        self.assertEqual(len(alerts),1)
        self.assertNotIn("8",alerts[0][0])

    def test_no_signal_outside_market(self):
        with patch.object(pulse,"snapshot") as get:
            for t in [self.t.replace(hour=12),self.t+timedelta(days=1),self.t.replace(hour=14,minute=57)]:
                pulse.tick(self.db,t)
            get.assert_not_called()

    def test_resolve_once_per_day_after_next_open(self):
        d=self.db
        for j in (0,1,2,3):
            t=self.t+timedelta(minutes=j)
            with patch.object(pulse,"snapshot",return_value=quotes(t,8,10.2+j*.02,800+j)):
                pulse.tick(d,t)
        k="0|普涨|开盘|强势"
        prior=d.get(pulse.KEY+":samples:2026-12-25")[k]
        self.assertAlmostEqual(prior["entry"],10.24)
        self.assertFalse(pulse.statistics({}).get("good"))
        self.assertNotIn("up",pulse.statistics({k:[1,1,False,1] for k in range(29)}))
        days=["2026-12-25","2026-12-28"]
        with d.tx():
            d.put(library.CACHE,dict(end=days[-1],series=[[x] for x in days],
                bars={"0":[[days[0],10,11,9,10.3,25],[days[1],10.6,11,9,10.7,10]]}))
        pulse.labels(d)
        pulse.labels(d)
        stats=d.get(pulse.KEY+":scores")[k]
        self.assertEqual(len(stats),1)
        self.assertAlmostEqual(list(stats.values())[0][1],(10.6/10.24-1)*100-.25,places=3)

    def test_confidence_and_downside(self):
        enough={i:[1,1,False,2] for i in range(31)}
        self.assertTrue(pulse.statistics(enough)["good"])
        enough[0]=[1,-8,True,2]
        self.assertFalse(pulse.statistics(enough)["good"])

    def test_candidates_need_volume_and_settled_history(self):
        d=self.db
        t=self.t
        with patch.object(pulse,"snapshot",return_value=quotes(t)):
            pulse.tick(d,t)
        first=d.get(pulse.KEY)["rows"][0]
        self.assertEqual(first["group"],"其他")
        self.assertIn("样本不足",first["buy"])
        prior={str(i):[1,.8,False,2] for i in range(31)}
        with d.tx():
            d.put(pulse.KEY+":scores",{"0|普涨|开盘|强势":prior})
        t+=timedelta(minutes=1)
        with patch.object(pulse,"snapshot",return_value=quotes(t,7,10.25,950)):
            pulse.tick(d,t)
        rows=d.get(pulse.KEY)["rows"]
        self.assertTrue(rows[0]["minuteCandidate"])
        self.assertFalse(rows[0]["confirmed"])
        self.assertNotIn("候选",rows[0]["buy"])
        self.assertNotIn("候选",rows[1]["buy"])

    def test_stops_on_duplicate_or_bad_market(self):
        a,b=quotes(self.t)
        a["item"]=[a["item"][0]]*10
        with self.assertRaises(ValueError):
            pulse.inspect(a,b,["0"],{})
        a,b=quotes(self.t)
        b["item"].pop()
        with self.assertRaises(ValueError):
            pulse.inspect(a,b,["0"],{})

    def test_close_does_not_replace_next_open(self):
        day="2026-12-25"
        with self.db.tx():
            self.db.put(pulse.KEY+":samples:"+day,{"X":dict(px=10,open=10,entry=10,prev=10)})
            self.db.put(library.CACHE,dict(end=day,series=[[day]],bars={"X":[[day,10,10,9,9,100]]}))
        pulse.labels(self.db)
        self.assertFalse(self.db.get(pulse.KEY+":scores"))
        self.assertEqual(self.db.get(pulse.KEY+":review")["count"],0)

    def test_refuse_partial_and_stale(self):
        for m in (0,8):
            a,b=quotes(self.t-timedelta(minutes=m))
            with patch.object(pulse.network,"fetch",side_effect=[a,b]):
                with self.assertRaises(ValueError):
                    pulse.snapshot(self.db,self.t)
