"""Forward-only equity research, independent from broker and production selection."""
from copy import deepcopy
from datetime import date,timedelta
from math import isfinite
from . import cycle_engine as e,cycle_lab as c,focus,market,network,store,styles

KEY="drivers:cn:v1"
FUNDS="110011 005827 161005 163406 260108 166002 000831 519069 163402 003095 519674".split()


def num(v):
    try:
        n=float(v)
        return round(n,2) if isfinite(n) else None
    except (TypeError,ValueError):
        return None


def statements(get,s,d):
    raw=get("a-share/financials/income-statements",thscode=s,period="quarterly",limit=8)
    rows={}
    for v in raw.get("item",[]):
        if v.get("thscode")!=s or not v.get("report_date_ms") or not v.get("period_end_ms"):
            continue
        end=market.day(v["period_end_ms"])
        disclosed=market.day(v["report_date_ms"])
        if not end<=disclosed<=d:
            continue
        rows[end]=(disclosed,num(v.get("net_profit")),num(v.get("operating_income")))
    if not rows:
        return
    end=max(rows)
    peer=next((t for t in rows if t.year==end.year-1 and t.month==end.month),None)
    if not peer or (d-end).days>210:
        return
    pub,p,r=rows[end]
    _,p0,r0=rows[peer]
    if None in (p,r,p0,r0) or not p0 or not r0:
        return
    return dict(report=str(end),published=str(pub),profit=round(100*(p-p0)/abs(p0),2),
                revenue=round(100*(r-r0)/abs(r0),2),roe=None,source="income",loss=p<=0)


def earnings(get,s,d):
    statement=statements(get,s,d)
    if statement:
        return statement
    q=d.year*4+(d.month-1)//3-1
    for i in (q,q-1):
        report=str(i//4)+"-"+str(i%4+1)
        data=get("a-share/financials/indicators",thscode=s,report=report)
        if data.get("thscode")!=s or data.get("report")!=report:
            continue
        vals={x["index_id"]:num(x["value"]) for r in data["abilities"] for x in r["indicators"]}
        p=vals.get("net_profit_yoy_growth_ratio",vals.get("calculate_net_profit_yoy_growth_ratio"))
        rev=vals.get("operating_income_yoy_growth_ratio",vals.get("calculate_operating_income_yoy_growth_ratio"))
        if p is not None and rev is not None:
            return dict(report=report,profit=p,revenue=rev,roe=vals.get("index_weighted_avg_roe"))
    return dict(report=None,profit=None,revenue=None,roe=None)


def holdings(get,pool,d):
    groups={}
    for f in FUNDS:
        data=get("fund/portfolio/holdings",thscode=f+".OF")
        book={}
        for v in data.get("item",[]):
            if v.get("asset_type")!="stock" or not v.get("end_date_ms"):
                continue
            t=market.day(v["end_date_ms"])
            if 0<=(d-t).days<=180:
                book.setdefault(str(t),{})[v["thscode"]]=num(v.get("hold_ratio"))
        if book:
            t=max(book)
            groups.setdefault(t,{})[f]={s:book[t][s] for s in pool if s in book[t]}
    period=max(groups,key=lambda t:(len(groups[t]),t),default=None)
    return period,groups.get(period,{})


def themes(get,day):
    raw=get("a-share/special-data/anomaly-analysis-list")
    if not raw.get("timestamp") or str(market.day(raw["timestamp"]))!=day:
        return {}
    result={}
    for v in raw.get("item",[]):
        if v.get("tag_name") in ("大涨","涨停","快速拉升"):
            for k in v.get("keyword_list") or []:
                if k and len(k)<=30:
                    result.setdefault(k,set()).add(v["thscode"])
    return {k:g for k,g in result.items() if len(g)>=3}


def collect(db,at,lab,style):
    failures={}
    def get(path,**params):
        try:
            return network.fetch(db,at,path,params)
        except Exception:
            failures[path]=failures.get(path,0)+1
            return {}
    pool,day=lab["pool"],lab["day"]
    d=date.fromisoformat(day)
    sig=lab["signals"]
    period,books=holdings(get,pool,d)
    hot=themes(get,day)
    flashes=get("news/flash/list",tag_id=21103,seq="0")
    policy=[x["title"][:100] for x in flashes.get("items",[]) if x.get("title") and x.get("create_time_ms")
            and market.day(x["create_time_ms"])==d and any(k in x["title"] for k in
            ("央行","降准","降息","财政部","国务院","证监会","汇金","险资"))][:6]
    val=get("a-share/valuations/snapshot",thscodes=",".join(pool))
    pe={x["thscode"]:num(x.get("pe_ttm")) for x in val.get("item",[]) if val.get("timestamp")
        and -3<=(market.day(val["timestamp"])-d).days and market.day(val["timestamp"])<=store.now().date()}
    rows={}
    for s in pool:
        sec=sig["sectors"].get(lab["mapping"].get(s),{})
        org=get("a-share/special-data/dragon-tiger-stock-institution",thscode=s,date=day)
        amounts={num(x.get("org_net_value")) for x in org.get("item",[]) if org.get("trade_date")==day
                 and x.get("end_date")==day and x.get("range_days")==1 and org.get("thscode")==s}
        net=amounts.pop() if len(amounts)==1 else None
        hits=[f for f,book in books.items() if s in book]
        news=get("news/notice/list",thscode=s,limit=30,ctime="0",classify="all")
        notes=[[v["date"],v["title"][:120]] for v in news.get("items",[]) if v.get("date")
               and str(d-timedelta(days=7))<=v["date"]<=day and v.get("title")]
        actors=[t for _,t in notes if any(k in t for k in ("人寿","保险","中央汇金","中国证券金融"))]
        risk=any(any(k in t for k in ("立案调查","退市风险警示","业绩预亏","监管处罚")) for _,t in notes)
        rows[s]=dict(earnings(get,s,d),sector=sec,org=net,hits=len(hits) if books else None,
                     funds=hits,pe=pe.get(s),themes=sorted(k for k in hot if s in hot[k]),
                     actors=actors,notes=notes,risk=risk)
    return dict(rows=rows,period=period,sample=len(books),policy=policy,style=style,valuationTime=val.get("timestamp"),
                hot=sorted([[k,len(g)] for k,g in hot.items()],key=lambda v:-v[1])[:10],
                errors=failures,long=sig["long"],short=sig["short"],mood=sig["mood"])

def decide(x,hist):
    limit={"偏强":60,"过渡":30}.get(x["long"],0)
    if x["short"] in ("未知","下行") or x["mood"]=="退潮" or not x["style"] or x["style"]["cold"]:
        limit=0
    elif x["mood"] in ("未知","过热") or x["short"]!="上行":
        limit=min(limit,15)
    order=[]
    complete=True
    for s,r in x["rows"].items():
        sec=r["sector"]
        growth=r["profit"] is not None and r["revenue"] is not None
        reasons=[]
        if not growth or not sec or r["pe"] is None:
            complete=False
            reasons.append("财报、估值或行业缺失")
        if growth and min(r["profit"],r["revenue"])>0:
            reasons.append("营收利润同步增长")
        if sec.get("strong"):
            reasons.append("强行业")
        if r["themes"]:
            reasons.append("热点共振")
        cluster=(r["hits"] or 0)>=2 and x["sample"]>=5
        if cluster:
            reasons.append("样本基金共同持有")
        if (r["org"] or 0)>0:
            reasons.append("机构席位净买")
        weak=sec and sec["rank"]*3>sec["total"]*2 and sec["ex20"]<0
        exit_reason=("公告风险" if r["risk"] else "行业转弱" if weak else
                     "盈利恶化" if growth and r["profit"]<-20 and r["revenue"]<0 else
                     "机构席位净卖且行业弱" if (r["org"] or 0)<0 and sec.get("ex20",0)<0 else "")
        confirm=bool(r["themes"] or cluster or (r["org"] or 0)>0)
        quality=growth and not r.get("loss") and min(r["profit"],r["revenue"])>0 and (r["pe"] or 0)>0
        if (r["pe"] or 0)>80:
            reasons.append("高估值")
        if cluster and (r["pe"] or 0)>80:
            reasons.append("拥挤风险")
        momentum=hist[-1][s]/hist[-6][s]-1
        if limit and not exit_reason and quality and sec and (sec.get("strong") or confirm) and (
                0<momentum<.15 and (r["org"] or 0)>=0 and not (cluster and r["pe"]>80)):
            order.append((2*int(sec["strong"])+int(confirm)+int(cluster)+int(r["pe"]<=80),momentum,s))
        r.update(reasons=reasons,exit=exit_reason)
    x.update(order=[s for _,_,s in sorted(order,reverse=True)],limit=limit,complete=complete)
    return x


def advance(state,lab,log,ctx):
    day=lab["day"]
    pool=lab["pool"]
    if not state:
        sim=e.experiment(pool)
        control=e.new_account("G",e.CONFIGS[2])
        test=e.new_account("G",["多因子",15,40,7])
        test["drivers"]=True
        sim.update(accounts=[control,test],prices=lab["prices"],history=deepcopy(lab["history"]))
        state=dict(pool=pool,session=lab["session"],pair=[sim,deepcopy(sim)],start=day)
    events=[]
    for cost,sim in enumerate(state["pair"],1):
        info=dict(log["signals"],drivers=ctx)
        if not sim.get("ready"):
            for a in sim["accounts"]:
                e.decide(a,lab["history"][:-1],lab["history"][-1],info,log["mapping"],cost)
                for s in log["missing"]:
                    a["pending"].pop(s,None)
                a["observed"]=(not a.get("drivers") or ctx["complete"]) and not log["missing"]
            sim.update(day=day,signals=info,mapping=log["mapping"],ready=True)
            events.append({})
            continue
        events.append(e.step(sim,day,log["opening"],log["prices"],info,log["mapping"],stress=cost)["events"])
    state.update(day=day)
    return state,events


def tick(db,at):
    lab=db.get(c.KEY,{})
    if not lab or sorted(focus.watch(db))!=lab["pool"]:
        return
    day=lab["day"]
    prior=db.get(KEY,{})
    if prior.get("day")==day and prior.get("pool")==lab["pool"] and prior.get("version")==2:
        return
    log=db.get(c.KEY+":daily:"+day)
    raw=db.get("cn:daily:v1",{})
    if not log or log["pool"]!=lab["pool"] or raw.get("end")!=day or raw.get("pool")!=lab["pool"]:
        return
    try:
        data=styles.history(db,at,day)
    except Exception:
        data={}
    ctx=decide(collect(db,at,lab,data.get(day)),lab["history"])
    historical=styles.compare(lab["pool"],raw["series"],data) if data else None
    state=db.get(KEY+":accounts",{})
    now=store.now()
    next_day=date.fromisoformat(day)+timedelta(days=1)
    while next_day.weekday()>4 or db.get("calendar:"+next_day.strftime("%Y%m%d")) is False:
        next_day+=timedelta(days=1)
    if now.date()>next_day or (now.date()==next_day and (now.hour,now.minute)>=(9,30)):
        return
    if state and (state["pool"]!=lab["pool"] or state["session"]!=lab["session"]
                  or state["day"]!=raw["series"][-2][0]):
        with db.tx():
            db.put(KEY+":frozen:"+state["day"],state)
        state={}
    state,events=advance(state,lab,log,ctx)
    view=dict(version=2,pool=lab["pool"],day=day,start=state["start"],at=now.isoformat(timespec="seconds"),
              context=ctx,historical=historical,events=events,
              accounts=[[e.summary(a) for a in sim["accounts"]] for sim in state["pair"]])
    with db.tx():
        if sorted(focus.watch(db))!=lab["pool"]:
            return
        if prior and prior["day"]==day:
            db.put(KEY+":prior:"+prior["at"],prior)
        db.put(KEY,view)
        db.put(KEY+":daily:"+day,view)
        db.put(KEY+":accounts",state)
