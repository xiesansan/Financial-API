from datetime import date,datetime,timedelta
from unittest import TestCase
from unittest.mock import Mock,patch
from watch_alerts import activity,cycle_engine as e,delivery,library,portal,stock_names,store


def series(n=370):
    return [(str(date(2024,1,1)+timedelta(days=i)),100) for i in range(n)]


class Activity(TestCase):
    def test_calendar_month_end(self):
        x={}
        self.assertIsNone(activity.window(x,"2024-02-29",100))
        self.assertEqual(activity.window(x,"2024-08-31",100),("2024-02-29",False))
        self.assertEqual(activity.window(x,"2025-01-31",100),("2024-07-31",False))

    def test_open_left_closed_right_and_cold_start(self):
        days=series(183)
        self.assertFalse(activity.eligible(activity.scan(days[:-1],[])))
        self.assertEqual(activity.scan(days,[["2024-01-01"]])["missed"],1)
        for day in ("2024-01-02","2024-07-01"):
            self.assertTrue(activity.eligible(activity.scan(days,[[day]])))

    def test_middle_gap_is_not_cured_by_recent_fill(self):
        days=series()
        a=activity.scan(days,[days[3],days[-1]])
        self.assertGreater(a["missed"],0)
        self.assertFalse(activity.eligible(a))
        self.assertEqual(a["last"],days[-1][0])
        self.assertEqual(a["gap"][-1],days[-2][0])
        b=activity.scan(days,[days[i] for i in (60,180,330)])
        self.assertTrue(activity.eligible(b))

    def test_exception_is_local_to_benchmark_window(self):
        d=series(183)
        d[-1]=(d[-1][0],80)
        a=activity.scan(d,[])
        self.assertEqual((a["exempt"],a["missed"]),(1,0))
        self.assertFalse(activity.eligible(a))
        d[40]=(d[40][0],75)
        self.assertEqual(activity.scan(d,[])["missed"],1)

    def test_unfilled_not_an_operation(self):
        lab=e.experiment(["X"])
        lab["accounts"]=[e.new_account("G",e.CONFIGS[2])]
        sig=dict(long="偏强",short="上行",mood="中性",sectors={})
        for i,(d,p) in enumerate(series(235)):
            lab["accounts"][0]["pending"]={"X":"买入"}
            e.step(lab,d,{"X":1200},{"X":1000,e.v1.INDEX:100},sig,{})
        a=lab["accounts"][0]
        self.assertTrue(a["missed"])
        self.assertIsNone(a["activity"]["last"])
        self.assertGreater(a["activity"]["missed"],0)
        self.assertFalse(e.qualifies(e.summary(a),{}))

    def test_inactive_not_admitted_at_either_cost(self):
        y={k:dict(trades=21,win=85,ret=5,shadow=2,withoutBest=200,drawdown=2,cover=99)
           for k in ["late1","late2","early1","early2"]}
        y["late2"]["fullActivity"]=dict(windows=40,missed=1)
        self.assertFalse(library.admit(y))
        row=dict(passed=True,late=dict(halted=False,ret=5,drawdown=3,trades=20),stress=3,
                 fills=[["2026-08-01"]],activity=dict(windows=40,missed=1))
        library.rank_trace(row,["2026-08-01"])
        self.assertFalse(row["eligible"])
        self.assertFalse(row["passed"])


class Display(TestCase):
    def setUp(self):
        self.db=store.Store(":memory:",notify=True)
        self.addCleanup(self.db.conn.close)
        self.db.channel="feishu"
        with self.db.tx():
            self.db.put("watch",{"600519.SH":{}})
            self.db.put(stock_names.KEY,{"600519.SH":"贵州茅台","000001.SZ":"平安银行"})

    def test_label_privacy(self):
        self.assertEqual(portal.strategy_status(self.db)["names"],{"600519.SH":"贵州茅台"})
        msg="触发 600519.SH、000001.SZ；000001.SH https://example.org/600519.SH"
        result=stock_names.message(self.db,msg)
        self.assertEqual(result,"触发 贵州茅台（600519.SH）、平安银行（000001.SZ）；000001.SH https://example.org/600519.SH")
        self.assertEqual(stock_names.message(self.db,result),result)
        self.assertEqual(stock_names.message(self.db,"市场风险，请查看 NAS。"),"市场风险，请查看 NAS。")

    def test_sender_offline(self):
        sender=Mock()
        with self.db.tx():
            self.db.alert("风险线","600519.SH 观察")
        delivery.deliver(self.db,sender)
        sender.send.assert_called_once()
        self.assertIn("贵州茅台（600519.SH）",sender.send.call_args.args[0])

    def test_refresh_symbols(self):
        response={"item":[dict(thscode="600519.SH",name="更新名称"),dict(thscode="000002.SZ",name="无关")]}
        at=datetime(2026,12,27,12,tzinfo=store.SH)
        with patch.object(stock_names.network,"fetch",return_value=response) as fetch:
            stock_names.tick(self.db,at)
            stock_names.tick(self.db,at)
            self.assertEqual(fetch.call_count,1)
            self.assertEqual(self.db.get(stock_names.KEY),{"600519.SH":"更新名称"})
