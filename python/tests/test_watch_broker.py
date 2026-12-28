"""No credentials, account data, files or external services required."""
from datetime import datetime, timedelta
from unittest import TestCase
from unittest.mock import patch

from watch_alerts import broker as b
from watch_alerts.store import SH, Store

T = datetime(2026, 12, 24, 10, 2, 0, tzinfo=SH)


def sample(qty=100):
    return dict(source="fuyi", asof="2026-12-24 10:02:00", assets="2000", market=str(10*qty),
                cash="350", positions=[dict(code="600000", symbol="600000.SH", shares=qty,
                                             available=0, price="10", value=str(10*qty), cost="9")])


class BrokerTests(TestCase):
    def setUp(self):
        self.db = Store(":memory:")
        self.addCleanup(self.db.conn.close)
        for name, fn in [("now", lambda:T), ("load", lambda:{"quotes":False}),
                         ("capture",lambda *args:sample())]:
            p = patch.object(b, name, fn)
            p.start()
            self.addCleanup(p.stop)
        with self.db.tx():
            self.db.put("calendar:20261224", True)
            self.db.put("watch",{"600000.SH":{"risk":1000, "sector":"bank"}})
            self.db.put("limits",dict(stock_pct=3000,sector_pct=4000,cash_pct=2000))

    def messages(self):
        return list(self.db.conn.execute("select body,status from alerts"))

    def test_estimates_only_with_verified_inputs(self):
        raw = dict(source="fuyi", quantity_only=True, confirmed_from="2026-12-24 10:01:52",
                   confirmed_cash="350",asof=sample()["asof"],
                   positions=[dict(code="600000",symbol="600000.SH",name="sample",
                                   shares=100,available=50,confirmed_cost="9.25")])
        for bad in ({"confirmed_cash":"NaN"},{"confirmed_cash":"-1"},
                    {"positions":[dict(raw["positions"][0],confirmed_cost="Infinity")]}):
            self.assertRaises(ValueError,b.validate,raw|bad,T)
        quotes={"600000.SH":dict(price="11",pct=1,time="10:01:59")}
        with patch.dict("os.environ",WATCH_LIVE="1"),patch.object(b,"load",return_value={"quotes":True}), \
                patch.object(b,"capture",return_value=raw),patch.object(b,"quotes",return_value=quotes):
            state=b.refresh(self.db)
        self.assertEqual(state["status"],"quantities")
        self.assertEqual(state["indicative"],dict(value="1100.00",pnl="175.00"))
        self.assertEqual(state["signals"],[])
        self.assertNotIn("assets",state)
        self.assertIsNone(self.db.get("broker:history"))
        self.assertNotIn("confirmed_cash",b.view(self.db,T+timedelta(minutes=6)))
        rows=[dict(shares=100,symbol="600000.SH")]
        self.assertEqual(b.indicative(rows,quotes),dict(value="1100.00",pnl=None))
        rows.append(dict(shares=10))
        self.assertEqual(b.indicative(rows,quotes),dict(value=None,pnl=None))

    def test_lunch_is_not_auth_failure(self):
        b.refresh(self.db)
        at=T.replace(hour=12)
        state=b.view(self.db,at)
        self.assertEqual(state["status"],"stale")
        self.assertIn("13:00",state["message"])
        self.assertNotIn("positions",state)
        self.assertNotIn("13:00",b.view(self.db,at.replace(hour=13))["message"])
        self.assertIn("09:20",b.view(self.db,at.replace(hour=16))["message"])
        b.issue(self.db,{},"auth",at)
        self.assertEqual(b.view(self.db,at)["status"],"auth")

    def test_quantity_only_is_not_an_asset_snapshot(self):
        raw = dict(source="fuyi", quantity_only=True, confirmed_from="2026-12-24 10:01:52",
                   asof=sample()["asof"], positions=[dict(code="600000",symbol="600000.SH",
                                                       name="sample",shares=100,available=50)])
        for bad in ({"confirmed_from":raw["asof"]},{"confirmed_from":"2026-12-24 10:01:00"},
                    {"assets":"1"},{"positions":sample()["positions"]},{"positions":[]},
                    {"positions":[dict(raw["positions"][0],available=101)]}):
            self.assertRaises(ValueError,b.validate,raw|bad,T)
        with patch.object(b,"capture",side_effect=lambda *a:dict(raw)):
            for _ in range(2):
                state=b.refresh(self.db)
                self.assertEqual(state["status"],"quantities")
                self.assertNotIn("estimated",state)
        self.assertEqual(self.db.get("research:basis")["time"],raw["asof"])
        self.assertEqual(len(self.messages()),1)
        self.assertNotIn("600000",self.messages()[0][0])
        self.assertIsNone(self.db.get("broker:history"))
        self.assertNotIn("positions",b.view(self.db,T+timedelta(minutes=6)))
        self.assertEqual(b.refresh(self.db)["status"],"ok")

    def test_calculation_and_no_leak(self):
        self.db.notify = True
        self.db.channel = "feishu"
        with patch.object(b,"load",return_value={"feishu":True}):
            for _ in range(2):
                data = b.refresh(self.db)
        row = data["positions"][0]
        self.assertEqual((row["pnl"],row["weight"]),("100.00","50.00%"))
        self.assertEqual(len(data["signals"]),4)
        self.assertEqual(len(self.messages()),1)
        self.assertNotIn("600000",self.messages()[0][0])
        self.assertEqual(self.messages()[0][1],"pending")
        self.assertIsNone(self.db.get("account"))
        self.assertEqual(self.db.conn.execute("select count(*) from ledger").fetchone()[0],0)

    def test_change_once_and_no_external_send_by_default(self):
        self.db.notify=True
        b.refresh(self.db)
        with patch.object(b,"capture",side_effect=lambda *a:sample(90)):
            first=b.refresh(self.db)
            second=b.refresh(self.db)
        self.assertEqual(first["change"],second["change"])
        self.assertEqual(second["change"][1],["600000 -10 股"])
        self.assertEqual([r[1] for r in self.messages()],["local","local"])

    def test_freshness_and_auth(self):
        b.refresh(self.db)
        self.assertNotIn("positions",b.view(self.db,T+timedelta(minutes=6)))
        for status in ("settlement","auth","offline"):
            with patch.object(b,"capture",return_value={"status":status}):
                self.assertEqual(b.refresh(self.db)["status"],status)
                self.assertNotIn("positions",b.view(self.db,T))

    def test_invalid_snapshots(self):
        for extra in ({"asof":"2026-12-24 10:01:10"},{"market":"99"},
                      {"positions":sample()["positions"]*2},{"source":"local"}):
            with patch.object(b,"capture",return_value=sample()|extra):
                self.assertEqual(b.refresh(self.db)["status"],"invalid")
        self.assertEqual(len(self.messages()),1)
        self.assertIsNone(self.db.get("broker:sizes"))

    def test_single_flight(self):
        with b.LOCK:
            self.assertEqual(b.refresh(self.db)["status"],"busy")

    def test_close_archive_separate_from_live(self):
        at=T.replace(hour=15)
        with patch.object(b,"now",return_value=at), patch.object(
                b,"capture",side_effect=lambda *args:sample() | {"asof":"2026-12-24 15:02:00"}):
            b.refresh(self.db,True)
            b.refresh(self.db,True)
        b.issue(self.db,{},"settlement",at)
        self.assertNotIn("positions",b.view(self.db,at))
        history=self.db.get("broker:history")
        self.assertEqual(len(history),1)
        self.assertEqual(history["2026-12-24"]["estimated"],"100.00")
        self.assertNotIn("600000",str(history))

    def test_no_market_request_for_empty_or_unmapped(self):
        self.assertEqual(b.quotes(self.db,T,[]),{})
        self.assertEqual(b.quotes(self.db,T,[{"symbol":None}]),{})
        data=sample()
        data["positions"][0]["symbol"]="600001.SH"
        self.assertRaises(ValueError,b.validate,data,T)

    def test_rejection_of_busy_or_unavailable_client(self):
        with patch.object(b,"capture",side_effect=TimeoutError):
            self.assertEqual(b.refresh(self.db)["status"],"invalid")
        self.assertEqual(b.refresh(self.db)["status"],"ok")
        self.assertEqual(len(self.messages()),3)

    def test_clock_without_network(self):
        with patch.dict("os.environ",WATCH_LIVE="0"),patch.object(b,"refresh") as fn:
            b.tick(self.db,T+timedelta(days=1))
            b.tick(self.db,T+timedelta(days=1))
            fn.assert_called_once_with(self.db,True)

    @patch.dict("os.environ", WATCH_LIVE="1")
    def test_schedule(self):
        with patch.object(b,"refresh") as fn:
            for h,m in [(8,30),(10,0),(10,4),(10,5),(12,30),(15,30)]:
                b.tick(self.db,T.replace(hour=h,minute=m))
            self.assertEqual(fn.call_count,2)
            b.tick(self.db,T+timedelta(days=2))
            self.assertEqual(fn.call_count,2)
            b.tick(self.db,T+timedelta(days=1))
            self.assertEqual(b.view(self.db,T)["status"],"calendar")
            with self.db.tx():
                self.db.put("calendar:20261225",False)
            b.tick(self.db,T+timedelta(days=1))
            self.assertEqual(fn.call_count,2)

    def test_quotes(self):
        item=dict(thscode="600000.SH", last_price=11,volume=10,turnover=110,price_change_ratio_pct=10)
        data={"timestamp":int(T.timestamp()*1000),"item":[item]}
        with patch.dict("os.environ",WATCH_LIVE="1"),patch.object(b,"load",return_value={"quotes":True}),\
                patch.object(b.network,"fetch",return_value=data) as fetch:
            result=b.refresh(self.db)
            self.assertEqual(result["positions"][0]["pnl"],"200.00")
            self.assertEqual(result["assets"],"2000")
            self.assertEqual(fetch.call_args.args[-1],{"thscodes":"600000.SH"})
            data["timestamp"]-=181000
            self.assertEqual(b.refresh(self.db)["coverage"],0)
            fetch.side_effect=RuntimeError
            self.assertEqual(b.refresh(self.db)["positions"][0]["pnl"],"100.00")
