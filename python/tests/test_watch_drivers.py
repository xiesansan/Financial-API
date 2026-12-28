from datetime import datetime,timedelta
from unittest import TestCase
from unittest.mock import patch
from watch_alerts import daybook,drivers,macro,styles,cycle_engine as e,cycle_lab as c
from watch_alerts import library,gold,market,store,portal


def fixture(at):
    days=[str((at-timedelta(days=200-i)).date()) for i in range(201)]
    bars=[[d,10000+i,10010+i] for i,d in enumerate(days)]
    data={k:{d:5-.01*i for i,d in enumerate(days)} for k in macro.LAGS}
    f=macro.factors(data,days)
    m=dict(macro.compare(bars,f,{},gold.RULES),day=days[-1],current=f[days[-1]])
    sig=dict(long="偏强",short="上行",mood="扩散",sectors={})
    hist=[{"X":1000+i,c.INDEX:300000} for i in range(20)]
    lab=dict(day=days[-1],session="1",pool=["X"],prices={"X":1019},history=hist,signals=sig,mapping={})
    log=dict(day=days[-1],pool=["X"],prices=hist[-1],opening={"X":1018},signals=sig,mapping={},missing=[])
    with patch.object(drivers.network,"fetch",return_value={}):
        ctx=drivers.collect(None,at,lab,dict(large=3,small=2,cold=False,ratio=1,style="均衡"))
    ctx["rows"]["X"].update(profit=15,revenue=25,pe=20,sector=dict(strong=True,name="行业",rank=1,total=5,ex20=10))
    drivers.decide(ctx,hist)
    state,events=drivers.advance({},lab,log,ctx)
    view=dict(day=lab["day"],at=at.isoformat(),start=lab["day"],context=ctx,historical=None,
              accounts=[[e.summary(a) for a in sim["accounts"]] for sim in state["pair"]])
    return m,view,state,lab,log,bars,data


class Drivers(TestCase):
    def setUp(self):
        self.at=datetime(2026,12,25,17,tzinfo=store.SH)
        self.m,self.v,self.state,self.lab,self.log,self.bars,self.data=fixture(self.at)
        self.db=store.Store(":memory:")
        self.addCleanup(self.db.conn.close)

    def test_lags(self):
        row=self.m["current"]
        self.assertEqual(row["signal"],"顺风")
        self.assertEqual(row["values"]["real"]["date"],"2026-12-24")
        self.assertEqual(row["values"]["cny"]["date"],"2026-12-15")
        self.data["real"]["2026-12-25"]=25
        self.data["short"]["2026-12-25"]=25
        feed=macro.factors(self.data,["2026-12-25","2026-12-26","2027-01-25"])
        self.assertEqual(feed["2026-12-25"],row)
        self.assertEqual(feed["2026-12-26"]["signal"],"逆风")
        self.assertEqual(feed["2027-01-25"]["signal"],"缺数据")

    def test_parser(self):
        x=b'<feed xmlns="b"><entry><content><properties><NEW_DATE>2026-12-22T00:00:00</NEW_DATE><TC_10YEAR>2</TC_10YEAR><BC_2YEAR>3.4</BC_2YEAR><BC_10YEAR>4</BC_10YEAR></properties></content></entry></feed>'
        self.assertEqual(macro.parse_xml(x,False)["short"]["2026-12-22"],3.4)
        self.assertEqual(macro.parse_xml(x,True)["real"]["2026-12-22"],2)

    def test_fed_backup(self):
        t=self.at.date()
        fx=b'<th id="r1">18-DEC-26 </th><td> 7.1 </td>'
        self.assertEqual(macro.board("cny",fx,"2026-01-01",t)["cny"],{"2026-12-18":7.1})
        rate=b'<h4>2026</h4><table><tr><td>December 11</td><td>0</td><td>25</td><td>3.50-3.75</td></tr></table>'
        x=macro.board("fed",rate,"2026-12-01",t)["fed"]
        self.assertEqual(min(x),"2026-12-11")
        self.assertEqual(x["2026-12-25"],3.75)

    def test_forward_first_observation(self):
        day=self.lab["day"]
        with self.db.tx():
            self.db.put("cn:daily:v1",dict(end=day,pool=["X"],series=[]))
            self.db.put(c.KEY,self.lab)
            self.db.put(c.KEY+":daily:"+day,self.log)
        with patch.object(drivers.focus,"watch",return_value={"X":{}}), patch.object(
            styles,"history",return_value={}),patch.object(drivers,"collect",return_value=self.v["context"]) as fetch,patch.object(
            store,"now",return_value=self.at):
            drivers.tick(self.db,self.at)
            drivers.tick(self.db,self.at)
            self.assertEqual(fetch.call_count,1)
            self.assertEqual(self.db.get(drivers.KEY)["day"],day)

    def test_missed_forward(self):
        day=self.lab["day"]
        with self.db.tx():
            self.db.put("cn:daily:v1",dict(end=day,pool=["X"],series=[]))
            self.db.put(c.KEY,self.lab)
            self.db.put(c.KEY+":daily:"+day,self.log)
        with patch.object(drivers.focus,"watch",return_value={"X":{}}),patch.object(
            styles,"history",return_value={}),patch.object(drivers,"collect",return_value=self.v["context"]),patch.object(
            store,"now",return_value=self.at+timedelta(days=3)):
            drivers.tick(self.db,self.at)
            self.assertIsNone(self.db.get(drivers.KEY))

    def test_previous_signal(self):
        start=121
        filters={self.bars[start][0]:{"signal":"顺风"},self.bars[start+1][0]:{"signal":"逆风"}}
        x=gold.replay(self.bars,start,start+4,"均线",20,filters=filters)
        self.assertEqual([r[0] for r in x["fills"]],[self.bars[start+i][0] for i in [1,2]])
        self.assertEqual(self.m["days"],0)

    def test_daily(self):
        self.assertEqual(self.v["accounts"][0][1]["pending"],{"X":"买入"})
        ctx=self.v["context"]
        ctx["rows"]["X"]["risk"]=True
        drivers.decide(ctx,self.lab["history"])
        self.assertFalse(ctx["order"])
        self.lab["day"]="2026-12-28"
        state,events=drivers.advance(self.state,self.lab,self.log,ctx)
        self.assertEqual(events[0]["G 多因子"][0][1],"买入")
        self.assertEqual(state["pair"][0]["accounts"][1]["pending"]["X"],"公告风险")

    def test_archive(self):
        class File:
            prior=None
            def __init__(self,*args,**kwargs):
                pass
            def mkdir(self,*a,**kw):
                pass
            def __truediv__(self,n):
                return self
            def open(self,*a,**k):
                if self.prior:
                    raise FileExistsError
                return self
            def __enter__(self):
                return self
            def __exit__(self,*a):
                pass
            def write(self,x):
                self.prior=x
            def read_text(self,*a):
                return self.prior
        folder=File()
        for v in (1,2):
            daybook.save("2026-12-25","source",v,"now",folder)
        self.assertIn('"data":1',folder.prior)
        with self.assertRaises(ValueError):
            daybook.save("../x","source",1,"now",folder)

    def test_rank(self):
        days=[r[0] for r in self.bars]
        def trace(d,halt):
            r=dict(fills=[[d]],late=dict(halted=halt,trades=10,ret=20,drawdown=12),passed=True,stress=5)
            library.rank_trace(r,days)
            return r
        self.assertEqual(trace(days[-1],True)["status"],"风控暂停")
        self.assertFalse(trace(days[-61],False)["passed"])
        self.assertTrue(trace(days[-60],False)["eligible"])

    def test_unknown_industry(self):
        a=e.new_account("G",e.CONFIGS[2])
        a["lots"]={"X":dict(basis=1,qty=3000,floor=900)}
        prices={"X":1500,"Y":1000}
        unknown=e.budget(a,"Y",prices,{},60,1)
        known=e.budget(a,"Y",prices,{"X":"A","Y":"A"},60,1)
        self.assertGreater(unknown[0],known[0])

    def test_style_and_coverage(self):
        q=[dict(date_ms=market.millis(self.at-timedelta(days=i)),close_price=100+i,turnover=200)
           for i in range(30)]
        rows=styles.compute({styles.LARGE:q,styles.SMALL:q})
        self.assertTrue(rows[self.lab["day"]]["cold"])
        self.assertEqual(rows[self.lab["day"]]["ratio"],1)
        raw=[[r[0],{"X":r[1]},{"X":r[2],c.INDEX:r[2]},self.lab["signals"],{}] for r in self.bars]
        result=styles.compare(["X"],raw,rows)
        self.assertLess(result["results"]["late1"][1]["cover"],50)

    def test_scope(self):
        with self.db.tx():
            self.db.put(drivers.KEY,dict(self.v,pool=["Y"]))
            self.db.put(macro.KEY,self.m)
        result=portal.strategy_status(self.db)
        self.assertIsNone(result["drivers"])
        self.assertIsNone(result["macro"])

    def test_statements_require_disclosure_and_matched_period(self):
        def item(y,p,r,delay=30):
            end=self.at.replace(year=y,month=9,day=30)
            return dict(thscode="X",period_end_ms=market.millis(end),
                        report_date_ms=market.millis(end+timedelta(days=delay)),
                        net_profit=p,operating_income=r)
        data=dict(item=[item(2026,120,300),item(2025,100,200)])
        get=lambda *a,**kw:data
        x=drivers.statements(get,"X",self.at.date())
        self.assertEqual((x["profit"],x["revenue"],x["published"]),(20,50,"2026-10-30"))
        self.assertIsNone(drivers.statements(get,"X",self.at.replace(month=10).date()))
        self.assertIsNone(drivers.statements(get,"Y",self.at.date()))

    def test_weekend_quote_is_not_backdated(self):
        sunday=self.at+timedelta(days=2)
        stamp=market.millis(sunday)
        def fetch(db,at,path,p):
            if path.endswith("valuations/snapshot"):
                return dict(timestamp=stamp,item=[dict(thscode="X",pe_ttm=25)])
            return {}
        with patch.object(drivers.network,"fetch",side_effect=fetch),patch.object(store,"now",return_value=sunday):
            ctx=drivers.collect(None,sunday,self.lab,None)
            self.assertEqual(ctx["rows"]["X"]["pe"],25)
            self.assertEqual(ctx["valuationTime"],stamp)
        with patch.object(drivers.network,"fetch",side_effect=fetch),patch.object(store,"now",return_value=self.at):
            self.assertIsNone(drivers.collect(None,self.at,self.lab,None)["rows"]["X"]["pe"])
