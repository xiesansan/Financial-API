"""Minute breadth and watchlist observations. No live orders, no intraday exits for new lots."""
from math import sqrt,isfinite
import os
from . import store,settings,network,focus,library,market

KEY="pulse:v1"
INDEX=["000001.SH","399001.SZ"]
COST=.25
MIN=30


def snapshot(db,t):
    def query(path,params):
        result=network.fetch(db,t,path+"/prices/snapshot",params)
        ts=result["timestamp"]/1000
        if not -15<=t.timestamp()-ts<=90 or market.day(result["timestamp"])!=t.date():
            raise ValueError("stale")
        return result
    data=query("a-share",dict(limit=7000,offset=0))
    if len(data["item"])!=data["total"] or data["total"]<4000:
        raise ValueError("partial")
    indices=query("a-share-index",dict(thscodes=",".join(INDEX)))
    if abs(data["timestamp"]-indices["timestamp"])>60000:
        raise ValueError("skew")
    return data,indices


def labels(db):
    """Resolve one representative per symbol, day, state and time band against dated bars."""
    cache=db.get(library.CACHE,{})
    if not cache or db.get(KEY+":settled")==cache["end"]:
        return
    raw={s:{r[0]:r for r in rows} for s,rows in cache["bars"].items()}
    days=[r[0] for r in cache["series"]]
    results=db.get(KEY+":scores",{})
    count=0
    recent=days[-11:]
    for day,nxt in zip(recent,recent[1:]):
        sample=db.get(KEY+":samples:"+day)
        if not sample:
            continue
        for key,obs in sample.items():
            b=raw.get(key.split("|")[0],{})
            if day not in b or nxt not in b or not obs.get("entry"):
                continue
            op,cl=b[day][1],b[day][4]
            ratio=op/obs["open"]
            same=100*(cl/(obs["px"]*ratio)-1)
            next_open=b[nxt][1]
            # A mark at the next open is a proxy, not a guaranteed fill.
            net=100*(next_open/(obs["entry"]*ratio)-1)-COST
            entry=[round(same,3),round(net,3),next_open<=.905*cl,
                   round(100*(cl/(obs["prev"]*ratio)-1),3)]
            results.setdefault(key,{})[day]=entry
            count+=1
    keep=set(days[-501:])
    results={k:{d:x for d,x in v.items() if d in keep} for k,v in results.items() if keep.intersection(v)}
    with db.tx():
        db.put(KEY+":scores",results)
        db.put(KEY+":settled",cache["end"])
        db.put(KEY+":review",dict(end=cache["end"],count=sum(map(len,results.values())),checked=count))


def statistics(samples):
    n=len(samples)
    if n<MIN:
        return dict(n=n)
    xs=list(samples.values())
    up=sum(x[0]>0 for x in xs)/n
    down=sum(x[0]<0 for x in xs)/n
    z=1.96
    lb=(up+z*z/(2*n)-z*sqrt(up*(1-up)/n+z*z/(4*n*n)))/(1+z*z/n)
    net=[x[1] for x in xs]
    downside=-sum(min(0,x) for x in net)
    benefit=sum(max(0,x) for x in net)
    good=(lb>.5 and sum(net)/n>.2 and benefit>1.5*downside and
          min(net)>-7 and not any(x[2] for x in xs))
    return dict(n=n,up=round(up*100,1),down=round(down*100,1),lb=round(lb*100,1),
                red=round(100*sum(x[3]>0 for x in xs)/n,1),green=round(100*sum(x[3]<0 for x in xs)/n,1),
                edge=round(sum(net)/n,2),worst=round(min(net),2),good=good)


def inspect(data,indices,pool,last):
    def valid(x):
        return all(isinstance(x.get(k),(float,int)) and isfinite(x[k]) and x[k]>0
                   for k in ("last_price","prev_price","open_price","volume"))
    def change(x):
        return 100*(x["last_price"]/x["prev_price"]-1)
    idx={x["thscode"]:change(x) for x in indices["item"] if valid(x)}
    if sorted(idx)!=INDEX:
        raise ValueError("indices")
    stocks={x["thscode"]:x for x in data["item"] if valid(x)}
    if len(stocks)<data["total"]*.85:
        raise ValueError("coverage")
    up=sum(x["last_price"]>x["prev_price"] for x in stocks.values())
    down=sum(x["last_price"]<x["prev_price"] for x in stocks.values())
    n=len(stocks)
    avg=sum(idx.values())/2
    phase="普跌" if down/n>=.65 else "普涨" if up/n>=.65 else "分化"
    rows=[]
    for s in pool:
        if s not in stocks:
            continue
        x=stocks[s]
        px=x["last_price"]
        opened=x["open_price"]
        pct=change(x)
        old=last.get(s)
        high=max(px,x.get("high_price") or px)
        move=100*(px/(old["px"] if old else opened)-1)
        off=100*(px/high-1)
        strength=pct-avg+.6*move+.4*off+.4*100*(px/opened-1)
        risk=pct<=-3 or move<=-1.5 or off<=-3
        active=old is not None and x["volume"]>old["vol"]
        strong=(pct>0 and pct>avg and px>=opened and off>-.8 and move>0 and active)
        group="风险" if risk else "强势" if strong else "其他"
        rows.append(dict(code=s,px=px,open=opened,prev=x["prev_price"],vol=x["volume"],pct=round(pct,2),
                         score=round(strength,2),move=round(move,2),group=group,active=active))
    rows.sort(key=lambda r:(r["group"]=="强势",r["score"]),reverse=True)
    return dict(phase=phase,up=up,down=down,total=n,indices=idx,rows=rows)


def apply_strategy(db,t,view):
    from . import advice,evolution,pilot,unified
    from datetime import datetime
    release=evolution.published(db)
    source=db.get("focus",{}).get("time")
    valid=(release.get("market",{}).get("complete") and release.get("pool")==view["pool"]
           and release.get("day")==advice.previous(db,t)
           and db.get("health",{}).get("focus",{}).get("status")=="ok" and source
           and 0<=(t-datetime.fromisoformat(source)).total_seconds()<7*86400)
    ref=pilot.reference(release) if valid else {}
    model=ref.get("model")
    mode="正式" if model and release.get("model") else "试运行" if model else "仅观察"
    view.update(strategy=(model or {}).get("label"), strategyKey=(model or {}).get("key"),
                mode=mode, signalDay=ref.get("day"))
    inputs=unified.resolve(ref,view)
    for r in view["rows"]:
        info=inputs.get(r["code"],{})
        r.update(confirmed=False,intent=info.get("intent"))
        if info.get("risks") or view["phase"]=="普跌" or r["group"]=="风险":
            r.update(buy="回避",hold="复核可卖仓位，暂停加仓")
        elif not model:
            reason="暂无策略，观察" if valid else "等待上一交易日证据"
            r["buy"]=reason+(" · 样本不足" if r["stat"]["n"]<MIN else "")
        elif info.get("blocks") or r["intent"]!="买入":
            r["buy"]=(info.get("blocks") or ["策略未入选该股"])[0]
        elif abs(r["pct"])>=3 or abs(round(100*(r["open"]/r["prev"]-1),2))>=3:
            r["buy"]="偏离前收，暂停新增"
        elif r["minuteCandidate"]:
            r.update(confirmed=True,buy="仅模拟跟踪" if mode=="试运行" else "候选，待账户核验")


def tick(db,t):
    minute=t.hour*60+t.minute
    day=str(t.date())
    if minute>=930:
        labels(db)
        return
    if not market.trading(t) or t.weekday()>4:
        return
    flag=db.get("calendar:"+t.strftime("%Y%m%d"))
    if flag is not True:
        return
    pool=sorted(focus.watch(db))
    if not pool:
        return
    data,indices=snapshot(db,t)
    prev=db.get(KEY,{})
    gap=t.timestamp()-prev.get("ts",0)
    if gap<45 or data["timestamp"]<=prev.get("stamp",0):
        return
    last={r["code"]:r for r in prev.get("rows",[])} if gap<105 and prev.get("day")==day else {}
    view=inspect(data,indices,pool,last)
    phase=view["phase"]
    band="开盘" if minute<600 else "上午" if minute<690 else "下午"
    scores=db.get(KEY+":scores",{})
    samples=db.get(KEY+":samples:"+day,{})
    current={r["code"]:r for r in view["rows"]}
    for key,obs in samples.items():
        r=current.get(key.split("|")[0])
        if (r and r["active"] and not obs.get("entry") and r["pct"]<9.5
                and 45<=t.timestamp()-obs["ts"]<105):
            obs["entry"]=r["px"]
    severe=False
    for i,r in enumerate(view["rows"]):
        s=r["code"]
        key="|".join([s,phase,band,r["group"]])
        stat=statistics(scores.get(key,{}))
        danger=r["group"]=="风险" or phase=="普跌"
        severe=severe or danger
        candidate=(not danger and r["group"]=="强势" and i==0 and stat.get("good")
                   and minute<870 and r["pct"]<5 and len(current)==len(pool))
        hold="复核可卖仓位，暂停加仓" if danger else "持有观察"
        if danger:
            buy="回避"
        elif r["pct"]>=5 or minute>=870:
            buy="不追涨或尾盘开仓"
        elif candidate:
            buy="小仓候选，下一分钟复核"
        elif stat["n"]<MIN:
            buy="观察 · 样本不足"
        else:
            buy="观望 · 条件未齐"
        r.update(stat=stat,buy=buy,hold=hold,minuteCandidate=candidate)
        if r["active"] and minute<890 and minute!=689:
            samples.setdefault(key,dict(px=r["px"],open=r["open"],prev=r["prev"],ts=t.timestamp()))
    view.update(day=day,ts=t.timestamp(),stamp=data["timestamp"],time=t.isoformat(timespec="seconds"),
                missing=sorted(set(pool)-current.keys()),band=band,pool=pool)
    apply_strategy(db,t,view)
    with db.tx():
        if sorted(focus.watch(db))!=pool:
            return
        db.put(KEY,view)
        db.put(KEY+":samples:"+day,samples)
        db.put(KEY+":minute:"+day+":"+str(minute),view)
        if view["strategyKey"]:
            key=KEY+":strategy:"+day+":"+view["strategyKey"]
            seen=db.get(key,{})
            for r in view["rows"]:
                if r["confirmed"]:
                    seen.setdefault(r["code"],view["time"][11:16])
            db.put(key,seen)
        alert=KEY+":alert:"+day+(":market" if phase=="普跌" else ":stock")
        if severe and not db.get(alert) and db.notify and db.channel=="feishu":
            db.alert("日内风险","市场普跌，暂停追涨，请查看 NAS。" if phase=="普跌" else
                     "盘中风险条件触发，请在 NAS 复核。")
            db.put(alert,True)


def panel(db,at,pool):
    v=db.get(KEY,{})
    current=(v.get("pool")==pool and v.get("day")==str(at.date()) and market.trading(at)
             and 0<=at.timestamp()-v.get("stamp",0)/1000<120)
    return dict(data=v if current else None,review=db.get(KEY+":review",{}),
                last=v.get("time"),minimum=MIN,cost=COST)


if __name__=="__main__":
    os.umask(0o077)
    settings.Settings().apply()
    if os.getenv("WATCH_LIVE")=="1":
        db=store.Store("ledger/watch-alerts.sqlite3",os.getenv("WATCH_FEISHU")=="1")
        tick(db,store.now())
