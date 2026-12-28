from datetime import datetime,timedelta
from unittest import TestCase
from unittest.mock import patch
from test_watch_drivers import fixture
from watch_alerts import combined as j,players as p,store,market,drivers,cycle_lab as c,portal


class Players(TestCase):
    def setUp(self):
        self.now=datetime(2026,12,25,18,tzinfo=store.SH)
        self.day="2026-12-25"
        self.db=store.Store(":memory:")
        self.addCleanup(self.db.conn.close)
        self.m,self.v,_,self.lab,self.log,self.bars,_=fixture(self.now)
        self.x=self.v["context"]
        self.d=dict(etfs=[dict(stocks={},change=.3) for _ in range(4)],funds={"X":[]})
        self.r=self.x["rows"]["X"]
        self.r.update(org=100000)
        self.env=j.environment(self.x,self.d,self.m["current"]["values"])

    def board(self,rows):
        g=[dict(name=k,rows=[dict(thscode=s,range_days=n,hot_money_item_net_value=v) for s,n,v in values])
           for k,values in rows.items()]
        return p.traders(dict(board_type="hot_money",trade_date=self.day,hot_money_items=g),self.day,["X"])

    def test_flip_and_disagreement(self):
        yesterday=self.board({"A":[("X",1,1e7),("Y",1,2e7)]})
        self.assertNotIn("Y",yesterday)
        today=self.board({"A":[("X",1,-1e7)]*2+[("X",3,5e7)],"B":[("X",1,8e6)]})
        bars=[["",0,10,8,9,100]]*5+[[self.day,0,10,8,9,205]]
        a=p.alert([("2026-12-24",yesterday),(self.day,today)],"X",bars)
        self.assertTrue(a["reversal"])
        self.assertIn("分歧",a["text"])
        self.assertIn("回落",a["text"])
        self.assertEqual(a["flow"],{"A":-1e7,"B":8e6})
        self.assertEqual(a["multi"]["A"],5e7)

    def test_conflicting_rows_missing_board_and_intervals(self):
        b=self.board({"A":[("X",1,1),("X",1,-1)],"B":[("X",3,88)]})
        a=p.alert([(self.day,b)],"X",[])
        self.assertFalse(a["flow"])
        self.assertIn("三日",a["text"])
        self.assertIsNone(p.traders(dict(board_type="hot_money",trade_date="2026-12-24"),self.day,["X"]))
        self.assertIn("未取得",p.alert([(self.day,None)],"X",[])["text"])

    def test_owner_publication_cutoff_and_stress(self):
        def row(name,days=0):
            return dict(holder_name=name,hold_share=1000000,hold_rate_pct=10,
                        report_date_ms=market.millis(self.now.replace(month=6,day=30)),
                        publish_date_ms=market.millis(self.now+timedelta(days=days)))
        end,book=p.owners(dict(item=[row("中央汇金投资"),row("xx人寿"),row("中国证券金融",1),row("其他")]),self.day)
        self.assertEqual((end,len(book)),("2026-06-30",2))
        self.assertEqual([a["delta"] for a in p.scenarios(book,-2)],[-2,-2])
        self.assertIsNone(p.scenarios(book,None)[0]["delta"])

    def test_match_only_unique_bare_codes(self):
        self.assertEqual(p.listed("600001",["600001.SH"]),"600001.SH")
        self.assertIsNone(p.listed("600001",["600001.SH","600001.SZ"]))
        self.assertIsNone(p.listed("600001.SZ",["600001.SH"]))
        self.assertIsNone(p.listed("600001",["600001.BJ"]))

    def test_historical_owner_does_not_trigger_current_etf_signal(self):
        self.r.update(org=None,themes=["主题"])
        etf=self.d["etfs"][0]
        etf.update(name="宽基",period="2025-12-31",stocks={"X":dict(weight=2)},groups=[])
        self.assertFalse(self.decide()["order"])
        etf["latest"]={"X":dict(weight=1)}
        self.assertEqual(self.decide()["order"],["X"])

    def test_invalid_dates_and_fund_filter(self):
        item=dict(end_date_ms=market.millis(self.now),asset_type="stock",hold_ratio=2,thscode="X")
        self.assertFalse(p.portfolio(dict(item=[item]),["X"],"2026-12-24",self.day))
        with patch.object(p.network,"https",return_value={"result":[dict(SEC_CODE="510300",STAT_DATE=self.day,TOT_VOL=42)]}):
            self.assertFalse(p.etf_units("2026-12-24"))
            self.assertEqual(p.etf_units(self.day),{"510300.SH":42})

    def decide(self):
        return j.signals(self.x,self.d,self.env,self.lab["history"])

    def test_non_price_gates(self):
        self.assertEqual(self.decide()["order"],["X"])
        self.r["org"]=None
        self.assertFalse(self.decide()["order"])
        self.d["funds"]["X"]=[dict(delta=.25)]
        self.assertEqual(self.decide()["order"],["X"])
        self.r["sector"]["strong"]=False
        self.assertFalse(self.decide()["order"])
        self.r["sector"]["strong"]=True
        self.x["mood"]="未知"
        self.env=j.environment(self.x,self.d,{})
        self.assertFalse(self.decide()["order"])
        self.x["mood"]="修复"
        self.d["etfs"]=[dict(change=-1)]*3
        self.assertEqual(j.environment(self.x,self.d,dict(short=dict(delta=.2),cny=dict(delta=1.1)))["limit"],0)

    def test_fills_use_original_signals_through_blocked_sale(self):
        def step(state,day,price=1020):
            self.lab["day"]=self.log["day"]=day
            self.log["opening"]["X"]=price
            return j.advance(state,self.lab,self.log,self.decide(),self.env,day+"T17:00")
        state,v=step({},"2026-12-25")
        self.assertFalse(v["fills"])
        self.r["exit"]="行业转弱"
        state,v=step(state,"2026-12-28")
        self.assertIn("2026-12-25",v["fills"][0][6])
        self.assertEqual(v["fills"][0][2],"买入")
        self.r["exit"]=""
        state,v=step(state,"2026-12-29",900)
        self.assertEqual(len(v["fills"]),1)
        state,v=step(state,"2026-12-30")
        self.assertEqual(len(v["fills"]),2)
        self.assertIn("2026-12-28",v["fills"][1][6])
        self.assertIn("行业转弱",v["fills"][1][6])

    def test_do_not_score_overlapping_or_suspended_days(self):
        state={}
        for i in range(6):
            j.verify(state,self.log,self.decide()["rows"])
        self.assertEqual(sum(v["n"] for v in state["scores"].values()),1)
        j.verify(state,dict(self.log,opening={},missing=["X"]),self.decide()["rows"])
        self.assertFalse(state["queue"])

    def test_real_contract_shape_and_period_alignment(self):
        period=market.millis(self.now.replace(month=9,day=30))
        previous=market.millis(self.now.replace(month=6,day=30))
        published=market.millis(self.now.replace(month=8,day=30))
        self.r.update(funds=["test"],org=None)
        self.x.update(period="2026-09-30")
        raw=dict(end=self.day,pool=["X"],bars={},series=self.bars)
        def fetch(db,at,path,params):
            if path.endswith("dragon-tiger-list"):
                return dict(trade_date=params["date"],board_type="hot_money",hot_money_items=[])
            if path.endswith("holders/top"):
                return dict(item=[dict(holder_name="中央汇金投资",hold_rate_pct=15,hold_share=50000,
                                       report_date_ms=previous,publish_date_ms=published)])
            prior=path.endswith("stock-history")
            if prior:
                self.assertEqual(params["end_date"],"2026-06-30")
            return dict(item=[dict(thscode="X",asset_type="stock",hold_ratio=3 if prior else 4,
                                   end_date_ms=previous if prior else period)])
        with patch.object(p.network,"fetch",side_effect=fetch),patch.object(
                p,"etf_units",side_effect=[dict.fromkeys(p.INDEXES,100),dict.fromkeys(p.INDEXES,101)]):
            self.d=p.collect(self.db,self.now,raw,self.x)
        self.assertEqual(self.d["funds"]["X"][0]["delta"],1)
        self.assertEqual(self.d["previous"],"2026-06-30")
        self.assertEqual(self.d["etfs"][0]["change"],1)
        self.assertEqual(self.decide()["rows"]["X"]["links"][0]["owners"],[["汇金/证金",.45]])
        self.assertEqual(len(self.d["hotDays"]),4)

    def test_tick_once_and_archive_retry(self):
        day=self.day
        with self.db.tx():
            self.db.put(c.KEY,self.lab)
            self.db.put(c.KEY+":daily:"+day,self.log)
            self.db.put(drivers.KEY,dict(self.v,pool=["X"]))
            self.db.put("cn:daily:v1",dict(end=day,pool=["X"],bars={},series=self.bars))
        with patch.object(j.focus,"watch",return_value={"X":{}}),patch.object(store,"now",return_value=self.now),patch.object(
                p.network,"fetch",return_value={}) as f,patch.object(p,"etf_units",return_value={}),patch.object(
                j.daybook,"save",side_effect=[OSError,None]) as save:
            with self.assertRaises(OSError):
                j.tick(self.db,self.now)
            count=f.call_count
            j.tick(self.db,self.now)
            j.tick(self.db,self.now)
            self.assertEqual(save.call_count,2)
            self.assertEqual(f.call_count,count)
            self.assertEqual(self.db.get(j.KEY)["rows"]["X"]["action"],"拟买")
        self.assertIsNone(portal.strategy_status(self.db)["players"])
        self.assertFalse(j.timely(self.db,day,self.now+timedelta(days=3)))
