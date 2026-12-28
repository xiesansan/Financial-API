"""Opt-in close-of-day cycle experiments, isolated from the live broker and v1."""
from copy import deepcopy
from datetime import datetime, timedelta
from math import isfinite
import os
from pathlib import Path
import threading

from . import cycle_engine as engine, cycle_signals as signals, market, network, focus
from .paper_engine import INDEX
from .store import SH, now

KEY = "paper:cycles:v2"
ENABLED = Path(__file__).with_name("cycles.enabled")


def mood_record(db, at, day):
    midnight=datetime.fromisoformat(day).replace(tzinfo=SH)
    up=network.fetch(db,at,"a-share/special-data/limit-up-statistics",{"date":day})
    down=network.fetch(db,at,"a-share/special-data/limit-down-pool",
                       dict(date_ms=market.millis(midnight),page=1,size=1))
    # timestamp is the response readiness time, not the requested trading day.
    if (up.get("trade_date")!=day or down.get("trade_date",day)!=day
            or down["timestamp"]<market.millis(midnight)):
        raise ValueError("情绪日期错位")
    rate=next((x["promotion_rate"] for x in up["page_boards"] if x["board_level"]=="two"),None)
    row=[up["limit_up_stock_count"],up["seal_rate"],rate,down["pagination"]["total"]]
    if signals.sentiment([row]*61)=="未知":
        raise ValueError("情绪缺失")
    return row


def load_mood(db,at,days):
    with db.tx():
        cache=db.get(KEY+":mood",{})
    attempts=0
    for day in reversed(days[-61:]):
        if day in cache:
            continue
        if attempts>=4:
            break
        attempts+=1
        try:
            cache[day]=mood_record(db,at,day)
        except (ValueError,KeyError,TypeError):
            continue
        except Exception:
            break
    with db.tx():
        db.put(KEY+":mood",cache)
    sample=[cache.get(day) for day in days[-61:]]
    return signals.sentiment(sample),sum(r is not None for r in sample)


def series(rows, day):
    result={}
    for r in rows:
        d=str(market.day(r["date_ms"]))
        if d>day:
            continue
        price=r.get("close_price")
        if d in result or type(price) not in (int,float) or not isfinite(price) or price<=0:
            raise ValueError("日线异常")
        result[d]=round(price*100)
    return result


def groups(db,at,codes,params,index):
    path=("a-share-index" if index else "a-share")+"/prices/historical-batch"
    for i in range(0,len(codes),10):
        chunk=codes[i:i+10]
        response=network.fetch(db,at,path,dict(params,thscodes=",".join(chunk)))
        seen=set()
        for r in response["item"]:
            s=r["thscode"]
            if s not in chunk or s in seen:
                raise ValueError("行情标的错位")
            seen.add(s)
            yield s,r["item"]
        if seen!=set(chunk):
            raise ValueError("行情标的缺失")


def membership(db,at,pool,names):
    links={}
    for i in range(0,len(pool),10):
        chunk=pool[i:i+10]
        rows=network.fetch(db,at,"a-share-index/constituents/ths-index-list-by-stock",
                           dict(thscode=",".join(chunk),type="industry"))
        for r in rows["item"]:
            s=r["thscode"]
            matches={b["thscode"] for b in r["index_list"] if b["thscode"] in names}
            if s in chunk and len(matches)==1:
                links[s]=matches.pop()
    return links


def industries(db,at,days,index,watch,params):
    catalog=network.fetch(db,at,"a-share-index/catalog/ths-index-list",dict(tag="industry"))
    names={r["thscode"]:r["name"] for r in catalog["item"]}
    labels={}
    for code,name in names.items():
        labels[name]=code if name not in labels else None
    links={}
    for s,detail in watch.items():
        label=detail.get("sector")
        links[s]=label if label in names else labels.get(label)
    missing=[s for s in watch if not watch[s].get("sector")]
    if missing:
        links.update(membership(db,at,missing,names))
    data={k:series(rows,days[-1]) for k,rows in groups(db,at,sorted(names),params,True)}
    # Indices launched after the lookback began have no comparable 60-day return.
    data={k:v for k,v in data.items() if v and min(v)<=days[-61]}
    ranks=signals.sectors(days,index,data)
    return links,{k:dict(ranks[k],name=names[k]) for k in set(links.values()) if k in ranks}


def snapshot(db,at,watch):
    day=str(at.date())
    p=dict(interval="1d",start=market.millis(at-timedelta(days=410)),end=market.millis(at))
    raw=network.fetch(db,at,"a-share-index/prices/historical",dict(p,thscode=INDEX))
    idx=series(raw["item"],day)
    days=sorted(idx)
    if len(days)<210 or days[-1]!=day:
        raise ValueError("指数未就绪")
    long,short=signals.regimes(days,[idx[d] for d in days])[day]
    mood,count=load_mood(db,at,days)
    try:
        links,ranks=industries(db,at,days,idx,watch,p)
    except Exception:
        links,ranks={},{}
    stocks={}
    for s,rows in groups(db,at,sorted(watch),dict(p,adjust="none"),False):
        prices=series([r for r in rows if (r.get("volume") or 0)>0],day)
        bar=next((r for r in rows if str(market.day(r["date_ms"]))==day),None)
        if not bar or type(bar.get("volume")) not in (float,int) or not bar["volume"]>=0:
            raise ValueError("自选日线未就绪")
        if day in prices:
            if not bar.get("open_price") or bar["open_price"]<=0:
                raise ValueError("开盘价异常")
            opening=round(bar["open_price"]*100)
        else:
            opening=None
        stocks[s]=(prices,opening)
    info=dict(long=long,short=short,mood=mood,coverage=count,sectors=ranks)
    return days,idx,stocks,info,links


def prepare(pool,days,idx,stocks):
    lab=engine.experiment(pool)
    warm=days[-21:-1]
    for d in warm:
        row={INDEX:idx[d]}
        for s in pool:
            values=stocks[s][0]
            if d not in values:
                raise ValueError("自选预热不足")
            row[s]=values[d]
        lab.setdefault("history",[]).append(row)
    lab["prices"]={s:stocks[s][0][warm[-1]] for s in pool}
    return lab


def commit(db,at,watch,data):
    days,idx,stocks,info,links=data
    day=str(at.date())
    pool=sorted(watch)
    if not days or days[-1]!=day or sorted(stocks)!=pool:
        raise ValueError("快照错位")
    with db.tx():
        if focus.watch(db)!=watch:
            return
        lab=db.get(KEY)
        if lab and lab["day"]>=day:
            return
        # A quote reference reset can indicate a corporate action. A raw-price
        # return across the reset would distort P&L, so quarantine the session.
        for s in pool:
            quote=db.get("quote:"+s,{})
            prev=quote.get("prev")
            prior=stocks[s][0].get(days[-2])
            if (prev and prior and market.day(quote.get("batch",0)*1000)==at.date()
                    and abs(round(prev*100)-prior)>1):
                db.health("cycles","昨收价不一致，暂停本日实验")
                return
        if not lab or lab["pool"]!=pool:
            if lab:
                db.put(KEY+":frozen:"+lab["day"],lab)
            lab=prepare(pool,days,idx,stocks)
        elif lab["day"]!=days[-2]:
            # A missed session must not masquerade as a normal overnight return.
            db.put(KEY+":frozen:"+lab["day"],lab)
            lab=prepare(pool,days,idx,stocks)
            lab["restart"]="交易日不连续，原实验已封存"
        op={s:v[1] for s,v in stocks.items() if v[1] is not None}
        close={s:v[0][day] for s,v in stocks.items() if day in v[0]}
        close[INDEX]=idx[day]
        if "stress" not in lab:
            lab["stress"]=deepcopy(lab)
        log=engine.step(lab,day,op,close,info,links)
        lab.setdefault("session",day)
        second=engine.step(lab["stress"],day,op,close,info,links,stress=2)
        engine.review(lab,lab["stress"])
        db.put(KEY+":daily:"+day,dict(log,pool=pool,prices=close,opening=op,stress=second))
        db.put(KEY,lab)
        db.health("cycles","ok")


def tick(db,at):
    if at.hour*60+at.minute<930 or at.weekday()>=5:
        return
    with db.tx():
        if db.get("calendar:"+at.strftime("%Y%m%d")) is not True:
            return
        watch=focus.watch(db)
        lab=db.get(KEY,{})
        if not watch or lab.get("day")==str(at.date()):
            return
    commit(db,at,watch,snapshot(db,at,watch))


def panel(db):
    lab=db.get(KEY,{})
    pool=sorted(focus.watch(db))
    health=db.get("health",{}).get("cycles",{}).get("status")
    history=db.get(KEY+":history",{})
    if history.get("pool")!=pool:
        history=None
    if not pool or lab.get("pool")!=pool:
        return dict(pool=pool,health=health,history=history)
    return dict(pool=pool,day=lab["day"],health=health,history=history,signals=lab["signals"],
                mapping=lab["mapping"],missing=lab["missing"],restart=lab.get("restart"),
                results=[dict(engine.summary(a),stressRet=engine.summary(b)["ret"])
                         for a,b in zip(lab["accounts"],lab["stress"]["accounts"],strict=True)],
                recent=lab["recent"],archive=lab["archive"][-20:])


def start(db,stop):
    if not ENABLED.is_file() or os.getenv("WATCH_LIVE")!="1":
        return
    def run():
        while not stop.is_set():
            try:
                tick(db,now())
            except Exception as exc:
                with db.tx():
                    db.health("cycles","日线未完成 · "+type(exc).__name__)
            stop.wait(600)
    threading.Thread(target=run,daemon=True,name="cycles").start()
