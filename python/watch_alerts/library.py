"""Durable publication intake, independent delayed replays and close reviews."""
from copy import deepcopy
from datetime import datetime,timedelta
import os
import json
from . import cycle_engine as e, cycle_lab as c, cycle_signals as signals
from . import recipes, settings, store, focus, market, network, evolution, activity

KEY="library:v1"
PANEL=KEY+":panel"
CACHE="cn:daily:v1"
CHART="cn:replay:v1"


def fetch(state,at):
    week=str((at-timedelta(days=(at.weekday()-5)%7)).date())
    log=state["feeds"]={k:v for k,v in state.get("feeds",{}).items()
                        if k in recipes.FEEDS and v.get("scope")=="cn"}
    docs=state.setdefault("docs",{})
    ideas=state.setdefault("ideas",{})

    def ingest(source,title,url,summary):
        if not title or url in docs or len(url)>450 or not recipes.domestic(title,summary):
            return
        spec=recipes.infer(title,summary)
        tag=recipes.identity(spec) if spec else None
        docs[url]=dict(source=source,title=title[:180],url=url,seen=str(at.date()),tag=tag,scope="cn")
        if tag:
            ideas.setdefault(tag,dict(spec=spec,url=url))

    for source,title,url in recipes.SEEDS:
        ingest(source,title,url,"")
    for name in recipes.FEEDS:
        last=log.get(name,{})
        if last.get("week")==week and (last["ok"] and last["count"] or at.timestamp()<last["retry"]):
            continue
        result=dict(week=week,time=at.isoformat(timespec="seconds"),ok=False,scope="cn",
                    count=0,retry=at.timestamp()+21600)
        try:
            items=[i for i in recipes.papers(name) if recipes.domestic(i[0],i[2])]
            for title,url,summary in items:
                ingest(name,title,url,summary)
            result.update(ok=True,count=len(items))
        except Exception as exc:
            result["error"]=type(exc).__name__
        log[name]=result


def history(db,at,pool,end):
    stored=db.get(CACHE,{})
    if stored.get("pool")==pool and stored.get("end")==end:
        return stored["series"]
    t=datetime.fromisoformat(end+"T16:00:00").replace(tzinfo=store.SH)
    p=dict(interval="1d",start=market.millis(at-timedelta(days=1824)),end=market.millis(t))
    raw=network.fetch(db,at,"a-share-index/prices/historical",dict(p,thscode=c.INDEX))
    idx=c.series(raw["item"],end)
    days=sorted(idx)
    if len(days)<700 or days[-1]!=end:
        raise ValueError("index history")
    regimes=signals.regimes(days,[idx[d] for d in days])
    series={}
    bars={}
    for s,rows in c.groups(db,at,pool,dict(p,adjust="forward"),False):
        rows=[v for v in rows if (v.get("volume") or 0)>0 and (v.get("open_price") or 0)>0]
        book=c.series(rows,end)
        bars[s]=sorted([str(market.day(r["date_ms"])),r["open_price"],r.get("high_price"),
                        r.get("low_price"),r["close_price"],r["volume"]] for r in rows
                       if str(market.day(r["date_ms"])) in book)
        series[s]={d:(round(x["open_price"]*100),book[d]) for x in rows
                   if (d:=str(market.day(x["date_ms"]))) in book}
    if sorted(series)!=pool or any(not v for v in series.values()):
        raise ValueError("universe")
    start=max(200,max(days.index(min(v)) for v in series.values()))
    data=[]
    for day in days[start:]:
        op={s:r[day][0] for s,r in series.items() if day in r}
        close={s:r[day][1] for s,r in series.items() if day in r}
        close[c.INDEX]=idx[day]
        long,short=regimes[day]
        if not data and len(op)<len(pool):
            continue
        data.append((day,op,close,dict(long=long,short=short,mood="未知",sectors={}),{}))
    if len(data)<360:
        raise ValueError("short history")
    if data[-1][0]!=end or not data[-1][1]:
        raise ValueError("stale stocks")
    with db.tx():
        db.put(CACHE,dict(pool=pool,end=end,series=data,bars=bars,source="a-share/prices/historical-batch",
                          adjust="forward",at=at.isoformat(timespec="seconds")))
    return data


def cohort(pool,specs):
    sim=e.experiment(pool)
    accounts=[]
    for tag,spec in specs.items():
        for phase in recipes.PHASES:
            account=e.new_account(spec["stage"],[tag+"·"+phase,spec["n"],20,spec["stop"]])
            account.update(rule=dict(spec,phase=phase),tag=tag)
            accounts.append(account)
    sim["accounts"]=accounts+[sim["accounts"][-1]]
    return [sim,deepcopy(sim)]


def score(a):
    x=e.summary(a)
    result={k:x[k] for k in ("days","trades","wins","win","ret","drawdown","withoutBest","expectancy","fees","cover","shadow")}
    result["halted"]=a["mode"] in ("暂停","终止") or (a["stage"]=="A" and a["nav"]*100<=a["peak"]*88)
    result["activity"]=a.get("activity")
    return result


def replay(pool,specs,data,traces=None):
    split=20+(len(data)-20)*2//3
    result={}
    executions={}
    for label,rows in (("early",data[:split]),("late",data[split-21:])):
        for cost,sim in enumerate(cohort(pool,specs),1):
            if traces is not None:
                sim["accounts"][-1:-1]=[a for a in e.experiment(pool)["accounts"] if a["stage"] in "ABCDG"]
            names={a["stage"]+" "+a["config"][0]:a["config"][0] if "rule" in a else
                   a["config"][0]+" · "+e.STAGES[a["stage"]] for a in sim["accounts"][:-1]}
            for r in rows:
                event=e.step(sim,*r,stress=cost)
                for k,orders in event["events"].items():
                    if k in names:
                        for s,why,qty,px,net in orders:
                            if qty>0 and px>0:
                                executions.setdefault((names[k],cost),[]).append([r[0],s,why,qty,px,net])
            for a in sim["accounts"][:-1]:
                result.setdefault(names[a["stage"]+" "+a["config"][0]],{})[label+str(cost)]=score(a)
    prices=[(v[0],v[2][c.INDEX]) for v in data[21:]]
    for key,test in result.items():
        for cost in (1,2):
            fills=executions.get((key,cost),[])
            test["late"+str(cost)]["fullActivity"]=activity.scan(prices,fills)
            if cost==1 and traces is not None:
                traces[key]=fills
    return result,dict(start=data[21][0],split=data[split][0],end=data[-1][0])


def admit(test):
    return all(x["trades"]>=(10 if name.startswith("early") else 6)
               and x["win"]>=55 and x["ret"]>max(0,x["shadow"])
               and x["withoutBest"]>0 and x["drawdown"]<=12 and x["cover"]>=95 and not x.get("halted")
               and ("fullActivity" not in x or activity.eligible(x["fullActivity"]))
               for name,x in test.items()) and len(test)==4


def discover(db,state,at,lab):
    pending={k:v["spec"] for k,v in state["ideas"].items() if k not in state["tested"]}
    if not pending:
        return
    specs=dict(sorted(pending.items(),key=lambda kv:
        state["docs"][state["ideas"][kv[0]]["url"]].get("scope")!="cn")[:8])
    series=history(db,at,lab["pool"],lab["day"])
    scores,window=replay(lab["pool"],specs,series)
    window.update(symbols=len(lab["pool"]),bars=sum(len(v[1]) for v in series[21:]),
                  sessions=len(series)-21)
    pair=cohort(lab["pool"],specs)
    for group in pair:
        group.update(history=deepcopy(lab["history"]),prices=dict(lab["prices"]))
    for tag,x in scores.items():
        state["tests"][tag]=dict(results=x,window=window,accepted=admit(x))
    state["tested"].extend(specs)
    state["pairs"].append(pair)
    state["backtest"]=at.isoformat(timespec="seconds")


def advance(state,log):
    day=log["day"]
    changes=[]
    for pair in state["pairs"]:
        for cost,sim in enumerate(pair,1):
            for a in sim["accounts"]:
                a["previous"]=a["nav"]
            audit=e.step(sim,day,log["opening"],log["prices"],log["signals"],log["mapping"],stress=cost)
            if not audit:
                raise ValueError("duplicate session")
            if cost==1:
                changes.extend(([k,v] for k,v in audit["events"].items()))
    state["events"]=changes
    state["day"]=day


def propose(state,a):
    idea=state["ideas"][a["tag"]]
    if idea.get("parent") or idea.get("revision"):
        return
    spec=dict(idea["spec"])
    spec["n"]=spec["n"]+2 if spec["n"]<=18 else spec["n"]-2
    key=recipes.identity(spec)
    idea["revision"]=key
    state["ideas"].setdefault(key,dict(spec=spec,url=idea["url"],parent=a["tag"]))


def report(state,at):
    rows=[]
    changes=[]
    choices=[]
    for normal,double in state["pairs"]:
        qualified,_=evolution.select([[normal,double]],normal["day"])
        for a,b in zip(normal["accounts"][:-1],double["accounts"][:-1],strict=True):
            key=a["config"][0]
            test=dict(state["tests"][key])
            x,y=score(a),score(b)
            status="入库观察" if test["accepted"] else "实验跟踪"
            if (x["trades"]>=8 and (x["expectancy"]<=0 or x["win"]<45)) or x["drawdown"]>=12:
                status="降级复核"
                propose(state,a)
            checks=state.get("frequency",{}).get(key,[])
            if any(v.get("missed") for v in checks+[x.get("activity") or {},y.get("activity") or {}]):
                status="半年无成交"
                test["accepted"]=False
                propose(state,a)
            if status=="入库观察":
                candidate=next((q for q in qualified if q["id"][2]==a["config"]),None)
                if candidate and min(x["win"],y["win"])>=55:
                    status="验证达标"
                    choices.append(candidate)
            if a.get("status")!=status:
                changes.append([key,a.get("status","新建"),status])
            a["status"]=status
            rows.append(dict(key=key,tag=a["tag"],status=status,phase=a["rule"]["phase"],
                live=x,stress=y["ret"],delta=round((a["nav"]-a.get("previous",a["nav"]))/100,2),
                **test))
    # Versions are immutable. Revisions change eligibility, not past results.
    if state.get("reviewDay")!=state["day"]:
        state["reviewDay"]=state["day"]
        state["reviews"]=state.get("reviews",0)+1
        if state["reviews"]%60==0:
            state["best"]=max(choices,key=lambda item:item["score"],default={}).get("id")
    best=next((q for q in choices if q["id"]==state.get("best")),None)
    if not best:
        state["best"]=None
    return dict(rows=rows,changes=changes,events=state.get("events",[]),model=best,
                day=state["day"],pool=state["pool"],at=at.isoformat(timespec="seconds"))


def rank_trace(row,days):
    last=row["fills"][-1] if row["fills"] and row["fills"][-1][0]>=days[0] else None
    row["last"]=last[0] if last else None
    row["idle"]=sum(not last or d>last[0] for d in days)
    row["status"]=("半年无成交" if row.get("activity",{}).get("missed") else
                   "观察期不足" if "activity" in row and not activity.eligible(row["activity"]) else
                   "风控暂停" if row["late"]["halted"] else
                   "长期无成交" if "activity" not in row and row["idle"]>=60 else
                   "样本不足" if row["late"]["trades"]<6 else
                   "回测达标" if row["passed"] else "研究候选")
    row["eligible"]=row["status"] in ("回测达标","研究候选")
    if not row["eligible"]:
        row["passed"]=False
    return (row["eligible"],row["passed"],not row["late"]["halted"],
            min(row["late"]["ret"],row["stress"])-row["late"]["drawdown"])


def chart(db,state,lab,at):
    pool=lab["pool"]
    specs={k:state["ideas"][k]["spec"] for k in state["tested"]}
    stamp=["v3",pool,lab["day"],list(specs)]
    if db.get(CHART+":stamp")==stamp:
        return
    bars=history(db,at,pool,lab["day"])
    traces={}
    results,window=replay(pool,specs,bars,traces)
    state["frequency"]={k:[t["late1"]["fullActivity"],t["late2"]["fullActivity"]] for k,t in results.items()}
    rows=[]
    for key,test in results.items():
        y=test["late1"]
        fills=traces.get(key,[])
        for late in (False,True):
            closed=[v for v in fills if v[5] is not None and (v[0]>=window["split"])==late]
            if len(closed)!=test["late1" if late else "early1"]["trades"]:
                raise ValueError("trade trace mismatch")
        rows.append(dict(key=key,activity=y["fullActivity"],passed=admit(test),late=y,early=test["early1"],
                         stress=test["late2"]["ret"],fills=fills))
    days=[r[0] for r in bars if r[0]>=window["split"]]
    rows.sort(key=lambda x:rank_trace(x,days),reverse=True)
    raw=db.get(CACHE)
    prices={s:[[d,round(px*100)] for d,_,_,_,px,_ in raw["bars"][s]] for s in pool}
    with db.tx():
        old=db.get(CHART)
        if old and not db.get(CHART+":archive-v2"):
            db.put(CHART+":archive-v2",old)
        db.put(CHART,dict(window=window,prices=prices,rows=rows,time=raw["at"]))
        db.put(CHART+":stamp",stamp)


def run(db,at,with_chart=False):
    lab=db.get(c.KEY,{})
    pool=sorted(focus.watch(db))
    if not pool or lab.get("pool")!=pool:
        raise ValueError("pool")
    state=db.get(KEY,{})
    if state and (state["pool"]!=pool or state["session"]!=lab.get("session")):
        with db.tx():
            db.put(KEY+":frozen:"+state["day"],state)
        state={}
    if not state:
        state=dict(day=lab["day"],pool=pool,pairs=[],tested=[],tests={},session=lab.get("session"))
    # A missed timer run can be replayed only from original dated, immutable observations.
    d=datetime.fromisoformat(state["day"]).date()
    while str(d)<lab["day"]:
        d+=timedelta(days=1)
        log=db.get(c.KEY+":daily:"+str(d))
        if not log and (d.weekday()>=5 or db.get("calendar:"+d.strftime("%Y%m%d")) is False):
            continue
        if not log or log["pool"]!=pool:
            raise ValueError("daily gap")
        advance(state,log)
        result=report(state,at)
        with db.tx():
            db.put(KEY,state)
            db.put(KEY+":daily:"+str(d),result)
    fetch(state,at)
    with db.tx():
        db.put(KEY,state)
    if len(state["ideas"])>len(state["tested"]):
        discover(db,state,at,lab)
    if with_chart:
        chart(db,state,lab,at)
    view=report(state,at)
    docs=state["docs"]
    recent=[]
    for row in db.conn.execute("SELECT value FROM state WHERE k LIKE ? ORDER BY k DESC LIMIT 20",
                               (KEY+":daily:%",)):
        item=json.loads(row[0])
        recent.append(dict(day=item["day"],pnl=round(sum(r["delta"] for r in item["rows"]),2),
                           count=len(item["rows"]),events=sum(len(v) for k,v in item["events"]),
                           revisions=item["changes"],changes=len(item["changes"])))
    local=[v for v in docs.values() if v.get("scope")=="cn"]
    view.update(feeds=state["feeds"],papers=local[-18:][::-1],domestic=len(local),
                total=len(docs),ideas=state["ideas"],recent=recent,backtest=state.get("backtest"))
    for item in view["ideas"].values():
        item["title"]=docs[item["url"]]["title"]
        item["domestic"]=docs[item["url"]].get("scope")=="cn"
    with db.tx():
        if sorted(focus.watch(db))!=pool:
            raise ValueError("pool changed")
        db.put(KEY,state)
        db.put(PANEL,view)
        db.put(KEY+":status",dict(time=store.now().isoformat(timespec="seconds"),ok=True))


def panel(db):
    status=db.get(KEY+":status")
    if not status:
        return None
    data=db.get(PANEL,{})
    if data.get("pool")!=sorted(focus.watch(db)):
        data={}
    return dict(data,status=status)


def parallel(db):
    from . import drivers,macro,daybook,stock_names,combined,unified,session_review
    for module in (stock_names,macro,drivers,combined,unified,daybook,session_review):
        key=module.KEY+":job"
        at=store.now()
        if db.get(key,{}).get("retry",0)>at.timestamp():
            continue
        try:
            module.tick(db,at)
            status=dict(ok=True)
        except Exception as exc:
            status=dict(ok=False,error=type(exc).__name__,retry=at.timestamp()+(60 if module is session_review else 3600))
        with db.tx():
            db.put(key,dict(status,time=store.now().isoformat(timespec="seconds")))


if __name__=="__main__":
    os.umask(0o077)
    settings.Settings().apply()
    db=store.Store("ledger/watch-alerts.sqlite3")
    try:
        if os.getenv("WATCH_LIVE")!="1":
            raise ValueError("disabled")
        from . import gold, session_review
        now=store.now()
        if 525 <= now.hour*60+now.minute < 570:
            try:
                session_review.freeze(db,now)
            except Exception as exc:
                with db.tx():
                    db.put(session_review.KEY+":job",dict(ok=False,error=type(exc).__name__))
        gold.tick(db,store.now())
        try:
            run(db,store.now(),with_chart=True)
        finally:
            parallel(db)
    except Exception as exc:
        with db.tx():
            db.put(KEY+":status",dict(time=store.now().isoformat(timespec="seconds"),
                                      ok=False,error=type(exc).__name__))
        raise
