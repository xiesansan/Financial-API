"""Synthetic fixtures only. No account or network needed."""
from datetime import datetime, timedelta
from unittest import TestCase
from unittest.mock import patch

from watch_alerts import cycle_engine as ce, cycle_signals as cs, cycle_lab as lab
from watch_alerts.paper_engine import INDEX, CAPITAL
from watch_alerts.store import SH, Store, dump

A,B="600000.SH","600001.SH"
PR={A:1000,B:1500}
CFG=ce.CONFIGS[0]
T=datetime(2026,12,25,16,tzinfo=SH)
TODAY=str(T.date())
ENV=dict(long="偏强",short="上行",sectors={"i":dict(strong=True)},mood="中性",coverage=61)
LINK={A:"i",B:"i"}


def dates(n):
    return [str((T-timedelta(days=i)).date()) for i in range(2*n,-1,-1)
            if (T-timedelta(days=i)).weekday()<5][-n:]


def buy(stage="B",config=CFG,prices=PR):
    a=ce.new_account(stage,config)
    a.update(limit=60,pending={A:"买入"})
    ce.fill(a,"01",prices,prices,LINK,{},1)
    return a


class Signals(TestCase):
    def test_regime_weeks_are_causal(self):
        days=dates(250)
        prices=list(range(1000,1250))
        r=cs.regimes(days,prices)
        self.assertEqual(r[days[-1]],("偏强","上行"))
        self.assertEqual(r[days[190]][0],"未知")
        self.assertEqual(cs.regimes(days,prices[::-1])[days[-1]],("偏弱","下行"))
        self.assertEqual(r[days[218]],cs.regimes(days[:219],prices[:219])[days[218]])
        self.assertEqual(cs.ceiling("C",ENV|dict(short="下行")),60)
        self.assertEqual(cs.ceiling("D",ENV|dict(short="下行")),0)
        self.assertEqual(cs.ceiling("D",ENV|dict(long="过渡",short="修复")),15)

    def test_sentiment(self):
        sample=[[i,.5,.4,5] for i in range(1,61)]
        self.assertEqual(cs.sentiment(sample),"未知")
        for last,want in [([12,.6,.6,6],"退潮"),([80,.7,.2,2],"过热"),
                          ([48,.7,.6,2],"扩散"),([3,.4,.4,5],"中性"),([3,.5,None,2],"未知")]:
            self.assertEqual(cs.sentiment(sample+[last]),want)
        self.assertEqual(cs.sentiment(sample[:-1]+[[1,.3,.3,4],[20,.7,.3,1]]),"修复")

    def test_sector_rotation_requires_full_cross_section(self):
        d=dates(61)
        idx={x:100 for x in d}
        group={x:dict(idx) for x in "ijk"}
        group["i"][d[-1]]=110
        ranks=cs.sectors(d,idx,group)
        self.assertTrue(ranks["i"]["strong"])
        self.assertFalse(ranks["k"]["strong"])
        del group["k"][d[-21]]
        self.assertEqual(cs.sectors(d,idx,group),{})
        self.assertTrue(cs.reject("E",ENV,None,CFG[0]))
        self.assertFalse(cs.reject("D",ENV,None,CFG[0]))
        self.assertTrue(cs.reject("F",ENV|dict(mood="退潮"),"i",CFG[0]))
        self.assertTrue(cs.reject("H",ENV|dict(mood="未知"),"i",CFG[0]))


class Risk(TestCase):
    def test_actual_entry_budget_includes_friction(self):
        for cfg in ce.CONFIGS:
            a=buy(config=cfg)
            lot=a["lots"][A]
            self.assertLessEqual(lot["risk"],CAPITAL//200)
            self.assertGreater(lot["risk"],lot["distance"]*lot["qty"])
            self.assertLessEqual(lot["basis"],CAPITAL//4)
            self.assertEqual(lot["qty"]%100,0)
            a["pending"]={B:"买入"}
            ce.fill(a,"02",PR,PR,LINK,{},1)
            self.assertLessEqual(sum(ce.reserve(p) for p in a["lots"].values()),CAPITAL//100)
            self.assertLessEqual(sum(p["basis"] for p in a["lots"].values()),CAPITAL*.35)
            self.assertGreater(a["cash"],0)

    def test_small_loss_asymmetric_exit_and_gap(self):
        a=buy("G")
        lot=a["lots"][A]
        risk=lot["risk"]
        self.assertEqual(ce.exit_reason(a,lot,lot["entry"]+lot["distance"]),"")
        self.assertEqual(ce.reserve(lot),0)
        floor=lot["floor"]
        ce.exit_reason(a,lot,lot["entry"]+3*lot["distance"])
        self.assertGreater(lot["floor"],floor)
        self.assertEqual(ce.exit_reason(a,lot,lot["floor"]),"跟踪退出")
        a["pending"]={A:"跟踪退出"}
        self.assertIsNone(ce.fill(a,"01",PR,PR,LINK,{},1)[0][-1])
        self.assertIn(A,a["pending"])
        gap=PR|{A:910}
        pnl=ce.fill(a,"02",gap,PR,LINK,{},1)[0][-1]
        self.assertLess(pnl,-risk)
        self.assertEqual(a["cash"],CAPITAL+pnl)
        self.assertEqual(ce.summary(a)["expectancy"],pnl/100)

    def test_pair_holds_winner_past_horizon(self):
        a,b=buy("B"),buy("G")
        for x in (a,b):
            lot=x["lots"][A]
            lot["age"]=CFG[1]-1
            prices={**PR,A:1200,INDEX:1000}
            ce.decide(x,[prices]*20,prices,ENV,LINK,1)
        self.assertIn(A,a["pending"])
        self.assertNotIn(A,b["pending"])

    def test_drawdown_recovery_preserves_peak_and_can_terminate(self):
        a=ce.new_account("G",CFG)
        a["nav"]=a["cash"]=CAPITAL*87//100
        ce.reduce_risk(a,ENV)
        self.assertEqual(a["mode"],"暂停")
        for i in range(10):
            ce.reduce_risk(a,ENV|dict(mood="退潮"))
        self.assertEqual(a["mode"],"暂停")
        for i in range(3):
            ce.reduce_risk(a,ENV)
        self.assertEqual(a["mode"],"试运行")
        self.assertEqual(a["peak"],CAPITAL)
        self.assertEqual(ce.budget(a,A,PR,LINK,60,1)[1],a["nav"]//800)
        a["nav"]=a["anchor"]*97//100
        ce.reduce_risk(a,ENV)
        self.assertEqual(a["mode"],"终止")

    def test_tiny_position_missing_price_and_limit_sides(self):
        a=ce.new_account("G",CFG)
        self.assertIsNone(ce.size(a,A,{A:900000},LINK,60))
        self.assertTrue(ce.blocked(A,None,1000,True,{}))
        self.assertFalse(ce.blocked(A,1100,1000,True,{A:(900,1100)}))
        self.assertTrue(ce.blocked(A,1100,1000,False,{A:(900,1100)}))

    def test_high_win_low_profit_not_archived(self):
        a=ce.new_account("G",CFG)
        a.update(days=180,samples=180,clean=180,windows=[1,1,1],best=99900,gain=100000,loss=80000,
                 wins=15,losses=1,trades=16,nav=CAPITAL+20000)
        r=ce.summary(a)
        self.assertEqual(r["win"],93.75)
        self.assertLess(r["withoutBest"],0)
        control=dict(hit60=33.3,ret=0)
        self.assertFalse(ce.qualifies(r,control))
        self.assertTrue(ce.qualifies(r|dict(withoutBest=1),control))
        self.assertFalse(ce.qualifies(r|dict(withoutBest=1,cleanDays=179),control))


class Pipeline(TestCase):
    def setUp(self):
        self.db=Store(":memory:")
        self.addCleanup(self.db.conn.close)
        self.ds=dates(250)
        self.idx={x:100000+i for i,x in enumerate(self.ds)}
        self.stocks={s:({x:p+i for i,x in enumerate(self.ds)},p+248) for s,p in PR.items()}
        self.watch={A:{},B:{}}
        with self.db.tx():
            self.db.put("watch",self.watch)
            self.db.put("calendar:20261225",True)
            self.db.put("broker:latest",{"positions":[{"code":"600003"}]})

    def test_restart_isolation_and_scope(self):
        data=(self.ds,self.idx,self.stocks,ENV,LINK)
        with patch.object(lab,"snapshot",return_value=data) as fetch:
            lab.tick(self.db,T)
            before=dump(self.db.get(lab.KEY))
            lab.tick(self.db,T)
            self.assertEqual(before,dump(self.db.get(lab.KEY)))
            self.assertEqual(fetch.call_count,1)
        self.assertNotIn("600003",before)
        self.assertEqual(len(lab.panel(self.db)["results"]),26)
        self.assertEqual(self.db.conn.execute("select count(*) from ledger").fetchone()[0],0)
        with self.db.tx():
            self.db.put("watch",{A:{}})
        self.assertNotIn("results",lab.panel(self.db))
        lab.commit(self.db,T,self.watch,data)
        self.assertEqual(before,dump(self.db.get(lab.KEY)))

    def test_halt_does_not_freeze_other_symbols(self):
        state=lab.prepare([A,B],self.ds,self.idx,self.stocks)
        ce.step(state,"01",PR,PR|{INDEX:100000},ENV,LINK)
        log=ce.step(state,"02",{A:1000},{A:1000,INDEX:100100},ENV,LINK)
        base=state["accounts"][-1]
        self.assertEqual(log["missing"],[B])
        self.assertIn(A,base["lots"])
        self.assertNotIn(B,base["lots"])
        self.assertIn(B,base["pending"])
        self.assertIsNone(ce.step(state,"02",{}, {},ENV,LINK))
        self.assertRaises(ValueError,ce.step,state,"03",{"outside":1},PR,ENV,LINK)

    def test_wrong_mood_date_rejected(self):
        with patch.object(lab.network,"fetch",side_effect=[dict(trade_date="2026-12-24"),{}]):
            self.assertRaises(ValueError,lab.mood_record,self.db,T,TODAY)

    def test_down_timestamp_is_readiness_not_trade_date(self):
        up=dict(trade_date="2026-12-24",seal_rate=.62,limit_up_stock_count=30,
                page_boards=[dict(board_level="two",promotion_rate=.21)])
        down=dict(timestamp=lab.market.millis(T),pagination=dict(total=7))
        with patch.object(lab.network,"fetch",side_effect=[up,down]):
            self.assertEqual(lab.mood_record(self.db,T,up["trade_date"]),[30,.62,.21,7])
        down["trade_date"]=TODAY
        with patch.object(lab.network,"fetch",side_effect=[up,down]):
            self.assertRaises(ValueError,lab.mood_record,self.db,T,up["trade_date"])

    def test_no_processing_before_close(self):
        with patch.object(lab,"snapshot") as fetch:
            lab.tick(self.db,T.replace(hour=14))
            fetch.assert_not_called()

    def test_switch_uses_previous_regime_and_keeps_exit_plan(self):
        state=lab.prepare([A,B],self.ds,self.idx,self.stocks)
        prices={A:1400,B:1800,INDEX:100300}
        op={A:1400,B:1800}
        ce.step(state,"01",op,prices,ENV,LINK)
        a=state["accounts"][-2]
        self.assertEqual(a["stage"],"I")
        self.assertTrue(a["pending"])
        bear=ENV|dict(long="偏弱",short="下行",mood="退潮")
        ce.step(state,"02",op,prices,bear,LINK)
        self.assertEqual(set(a["phases"]),{"偏强"})
        self.assertTrue(a["lots"])
        self.assertTrue(all(lot["plan"]==CFG for lot in a["lots"].values()))
        self.assertEqual(set(a["pending"].values()),{"大周期切换"})
        ce.step(state,"03",op,prices,bear,LINK)
        self.assertFalse(a["lots"])
        self.assertFalse(a["pending"])
        self.assertAlmostEqual(a["phases"]["偏强"]["factor"]*a["phases"]["偏弱"]["factor"],
                               a["nav"]/CAPITAL)

    def test_switch_recipes_and_bear_risk(self):
        self.assertEqual(ce.rotation(ENV),(ce.CONFIGS[0],60,200))
        self.assertEqual(ce.rotation(ENV|dict(mood="扩散"))[0],ce.CONFIGS[2])
        self.assertEqual(ce.rotation(ENV|dict(long="过渡")),(ce.CONFIGS[1],20,400))
        bear=ENV|dict(long="偏弱")
        self.assertEqual(ce.rotation(bear)[1],0)
        self.assertEqual(ce.rotation(ENV|dict(mood="未知"))[1],0)
        self.assertEqual(ce.rotation(ENV|dict(short="下行"))[1],0)
        a=ce.experiment(PR)["accounts"][-2]
        a["entry_config"],a["limit"],a["risk_divisor"]=ce.rotation(bear|dict(mood="修复"))
        self.assertEqual(a["limit"],10)
        lot=ce.size(a,A,PR,LINK,a["limit"])
        self.assertLessEqual(lot["risk"],CAPITAL//800)
        self.assertFalse(lot["follow"])

    def test_bear_repair_small_probe_then_failed_rebound(self):
        state=ce.experiment([A,B])
        state["history"]=[{**PR,A:x,INDEX:100000} for x in [1050]*18+[1040,990]]
        repair=ENV|dict(long="偏弱",short="修复",mood="修复")
        retreat=repair|dict(mood="退潮")
        def run(day,opening,end,signal):
            return ce.step(state,day,{**PR,A:opening},{**PR,A:end,INDEX:100000},signal,LINK)
        run("01",990,1000,repair)
        a=state["accounts"][-2]
        self.assertEqual(a["pending"],{A:"买入"})
        run("02",1000,1045,repair)
        self.assertLessEqual(a["lots"][A]["risk"],CAPITAL//800)
        self.assertLessEqual(a["lots"][A]["basis"],CAPITAL//10)
        self.assertFalse(a["pending"])
        run("03",1045,1020,retreat)
        self.assertIn(A,a["pending"])
        self.assertIn(A,a["lots"])
        run("04",995,990,retreat)
        self.assertEqual(a["trades"],1)
        self.assertGreater(a["loss"],0)
        self.assertFalse(a["lots"] or a["pending"])
        self.assertEqual(a["limit"],0)

    def test_full_snapshot_and_paired_costs(self):
        watch={A:{"sector":"行业甲"},B:{"sector":"j"}}
        def stamp(d):
            return lab.market.millis(datetime.fromisoformat(d).replace(tzinfo=SH))
        def rows(scale):
            return [dict(date_ms=stamp(d),open_price=10,close_price=10+i*scale,volume=1000)
                    for i,d in enumerate(self.ds)]
        def fetch(db,at,path,p):
            if path=="a-share-index/prices/historical":
                return dict(item=rows(.01))
            if path.endswith("limit-up-statistics"):
                return dict(trade_date=p["date"],limit_up_stock_count=30,seal_rate=.5,
                            page_boards=[dict(board_level="two",promotion_rate=.3)])
            if path.endswith("limit-down-pool"):
                return dict(timestamp=p["date_ms"],pagination=dict(total=6))
            if path.endswith("ths-index-list"):
                return dict(item=[dict(thscode=x,name="行业"+y) for x,y in zip("ijk","甲乙丙")])
            codes=p["thscodes"].split(",")
            if path.startswith("a-share/"):
                self.assertEqual(set(codes),set(PR))
                self.assertEqual(p["adjust"],"none")
            return dict(item=[dict(thscode=x,item=rows(.02 if x=="i" else .01)) for x in codes])
        with self.db.tx():
            self.db.put("watch",watch)
            self.db.put(lab.KEY+":mood",{d:[30,.5,.3,6] for d in self.ds[-61:-1]})
        with patch.object(lab.network,"fetch",side_effect=fetch):
            lab.tick(self.db,T)
        result=lab.panel(self.db)
        self.assertEqual(result["signals"]["mood"],"中性")
        self.assertTrue(result["signals"]["sectors"]["i"]["strong"])
        self.assertEqual(result["mapping"],{A:"i",B:"j"})
        self.assertEqual(result["results"][0]["stressRet"],0)
        self.assertIn("stress",self.db.get(lab.KEY+":daily:"+TODAY))

    def test_reference_price_mismatch_does_not_post_returns(self):
        with self.db.tx():
            self.db.put("quote:"+A,dict(prev=8.6,batch=T.timestamp()))
        lab.commit(self.db,T,self.watch,(self.ds,self.idx,self.stocks,ENV,LINK))
        self.assertIsNone(self.db.get(lab.KEY))
        self.assertIn("昨收",lab.panel(self.db)["health"])

    def test_auto_sector_matches_only_unique_watch_codes(self):
        response=dict(item=[dict(thscode=A,index_list=[dict(thscode="i")]),
                            dict(thscode=B,index_list=[dict(thscode="i"),dict(thscode="j")]),
                            dict(thscode="foreign",index_list=[dict(thscode="i")])])
        with patch.object(lab.network,"fetch",return_value=response) as call:
            self.assertEqual(lab.membership(self.db,T,[A,B],{"i","j"}),{A:"i"})
            self.assertEqual(call.call_args.args[3],dict(thscode=A+","+B,type="industry"))

    def test_history_is_separate_and_bound_to_watchlist(self):
        with self.db.tx():
            self.db.put(lab.KEY+":history",dict(pool=sorted(PR),results=[1]))
        self.assertIsNone(self.db.get(lab.KEY))
        self.assertEqual(lab.panel(self.db)["history"]["results"],[1])
        with self.db.tx():
            self.db.put("watch",{A:{}})
        self.assertIsNone(lab.panel(self.db)["history"])

    def test_stress_veto_and_audit(self):
        normal,stress=ce.experiment(PR),ce.experiment(PR)
        for sim in (normal,stress):
            sim.update(day=TODAY)
            sim["accounts"][0].update(days=180,samples=180,clean=180,trades=15,wins=13,
                                      losses=2,windows=[2,2,2],gain=200000,loss=40000,
                                      best=80000,nav=CAPITAL+160000)
            sim["accounts"][-1].update(windows=[-1,-1,1])
        stress["accounts"][0]["loss"]=180000
        ce.review(normal,stress)
        self.assertEqual(normal["archive"],[])
        stress["accounts"][0]["loss"]=70000
        ce.review(normal,stress)
        self.assertEqual(len(normal["archive"]),1)
        self.assertLess(normal["archive"][0]["stress"]["withoutBest"],
                        normal["archive"][0]["score"]["withoutBest"])
