"""Paper-only worker. No account, broker, order API, ledger or alert writes."""
from datetime import datetime, timedelta
import os
from pathlib import Path
import threading

from . import market, network, focus, activity
from .paper_engine import INDEX, account, execute, mark, plan, stats, select, eligible
from .store import SH, now

ENABLED = Path(__file__).with_name("paper.enabled")
KEY = "paper:v1"


def universe(db):
    return sorted(focus.watch(db))


def bars(data, today):
    result = {}
    for r in data["item"]:
        d = market.day(r["date_ms"])
        if d>=today or not r.get("volume") or r["volume"]<=0:
            continue
        prices = [round(r[k]*100) for k in ("open_price","close_price")]
        if min(prices)<=0 or str(d) in result:
            raise ValueError("bar")
        result[str(d)] = prices
    return result


def history(db, at, pool):
    params = dict(interval="1d",start=market.millis(at-timedelta(days=1000)),end=market.millis(at))
    index = network.fetch(db, at, "a-share-index/prices/historical",dict(params,thscode=INDEX))
    book = {INDEX:bars(index,at.date())}
    for i in range(0,len(pool),10):
        group = pool[i:i+10]
        response = network.fetch(db,at,"a-share/prices/historical-batch",
                                 dict(params,thscodes=",".join(group),adjust="forward"))
        for r in response["item"]:
            if r["thscode"] in group:
                book[r["thscode"]] = bars(r,at.date())
    if len(book)!=len(pool)+1:
        raise ValueError("missing")
    days = sorted(set.intersection(*(set(v) for v in book.values())))[-500:]
    if len(days)<260 or sum(d>days[-1] for d in book[INDEX])>1:
        raise ValueError("short")
    return [(d,{s:v[d][0] for s,v in book.items()},{s:v[d][1] for s,v in book.items()}) for d in days]


def frame(db, pool, at):
    quotes = {s:max((db.get("quote:"+s,{}),db.get("trial:q:"+s,{})),
                    key=lambda q:q.get("trade",0)) for s in pool}
    quotes[INDEX] = db.get("index:"+INDEX,{})
    if any(not 0 <= at.timestamp()-q.get("trade",0)<180 or not q.get("price")
           or not q.get("prev") for q in quotes.values()):
        return None
    stamps = [q["trade"] for q in quotes.values()]
    ts = datetime.fromtimestamp(min(stamps),SH)
    if max(stamps)-min(stamps)>65 or not market.trading(ts) or ts.date()!=at.date():
        return None
    return (ts, {s:q["price"] for s,q in quotes.items()},
            {s:round(q["prev"]*100) for s,q in quotes.items()},
            {s:q["volume"] for s,q in quotes.items()})


def process(db, state, obs, watch):
    ts,px,prev,vol = obs
    clock = ts.strftime("%Y-%m-%d %H:%M:%S")
    day = clock[:10]
    slot = int(ts.timestamp())//300
    if slot<=state.get("slot",-1):
        return
    fresh = day!=state.get("day")
    if not fresh and any(vol[s]<=state["volume"][s] for s in state["pool"]):
        return
    if fresh:
        state.update(day=day,ticks=0)
    state.update(slot=slot,last=clock,volume=vol,ticks=state["ticks"]+1)
    blocked = {s for s in watch if "ST" in str(watch[s].get("name","")).upper()
               and abs(px[s]-prev[s])*1000>=prev[s]*47}
    hist = state["hist"]
    closing = clock[11:16]>="14:50" and state.get("counted")!=day and state["ticks"]>=24
    if closing:
        state["counted"] = day
    for cohort in state["runs"]:
        first = "last" not in cohort
        if first:
            cohort["index"] = px[INDEX]
        cohort.update(last=clock,market=round((px[INDEX]/cohort["index"]-1)*100,2))
        for i,a in enumerate(cohort["accounts"]):
            if fresh or first:
                plan(a,hist[:-1],hist[-1],True)
            # A signal must predate the execution observation.
            if not first and not fresh:
                if px[INDEX]*100 < prev[INDEX]*98 and i!=3:
                    a["pending"] = {s:r for s,r in a["pending"].items() if r!="买入"}
                for fill in execute(a,day,px,prev,blocked):
                    activity.record(a,day,True,None)
                    k = KEY+":trades:"+cohort["id"]+":"+day
                    item = [clock,a["config"][0],*fill]
                    db.put(k,db.get(k,[])+[item])
                    cohort["recent"] = [item]+cohort["recent"][:9]
            else:
                mark(a,px)
            plan(a,hist,px,False)
        if closing:
            period=activity.window(cohort,day,px[INDEX])
            for a in cohort["accounts"]:
                activity.record(a,day,False,period)
            review(db,state,cohort)
    state["runs"] = [c for c in state["runs"] if c["days"]<120]


def review(db,state,c):
    c["days"] += 1
    scores = [stats(a) for a in c["accounts"]]
    db.put(KEY+":score:"+c["id"]+":"+state["day"],scores)
    if c["days"]%20:
        return
    rows = c["model"]["rows"]
    for i,s in enumerate(scores[:-1]):
        if c["accounts"][i].get("activity",{}).get("missed"):
            continue
        if i in c["saved"] or not eligible(rows[i],rows[-1]["test"],s,scores[-1],c["days"]):
            continue
        record = dict(id=c["id"],pool=state["pool"],day=state["day"],days=c["days"],
                      live=s,control=scores[-1],model=c["model"],market=c["market"])
        db.put(KEY+":archive:"+c["id"]+":"+str(i),record)
        state["archive"] = [dict(day=record["day"],start=c["id"],days=c["days"],live=s,
                                 base=scores[-1]["ret"])]+state["archive"][:29]
        c["saved"].append(i)


def align(db,state,current,prev):
    # A missing final close may only be supplied by today's official prev_price.
    d = datetime.fromisoformat(state["through"]).date()+timedelta(days=1)
    missing = []
    while d<current.date():
        if d.weekday()<5:
            trading = db.get("calendar:"+d.strftime("%Y%m%d"))
            if trading is None:
                return False
            if trading:
                missing.append(str(d))
        d += timedelta(days=1)
    if len(missing)==1:
        state["hist"] = state["hist"][-19:]+[prev]
        state["through"] = missing[0]
    return len(missing)<=1 and all(abs(prev[s]-state["hist"][-1][s])<=2 for s in prev)


def tick(db,at):
    day = str(at.date())
    with db.tx():
        pool = universe(db)
        state = db.get(KEY,{})
        if state.get("pool")!=pool:
            if state:
                db.put(KEY+":frozen:"+at.isoformat(),state)
            state = dict(pool=pool,runs=[],archive=[])
            db.put(KEY,state)
        if not pool or db.get("calendar:"+at.strftime("%Y%m%d")) is not True:
            return
    if state.get("date")!=day:
        series = history(db,at,pool)
        state.update(hist=[r[2] for r in series[-20:]],date=day,through=series[-1][0])
        if not state["runs"] or state["runs"][-1]["days"]>=20:
            model = select(series)
            run = dict(id=at.strftime("%Y%m%d-%H%M%S"),days=0,saved=[],recent=[],model=model,
                       accounts=[account(r["test"]["config"]) for r in model["rows"]])
            state["runs"].append(run)
            new = True
        else:
            new = False
        with db.tx():
            if pool!=universe(db):
                return
            if new:
                db.put(KEY+":model:"+run["id"],dict(pool=pool,model=model))
            db.put(KEY,state)
    with db.tx():
        if pool!=universe(db):
            return
        current = now()
        if current.date()!=at.date() or not market.trading(current):
            return
        obs = frame(db,pool,current)
        if not obs:
            db.health("paper","等待完整同步行情")
            return
        if not align(db,state,current,obs[2]):
            db.health("paper","前收与日线不一致，暂停撮合")
            return
        process(db,state,obs,focus.watch(db))
        db.put(KEY,state)
        db.health("paper","ok")


def panel(db):
    pool = universe(db)
    state = db.get(KEY,{})
    if not pool or state.get("pool")!=pool:
        return dict(pool=pool,runs=[],archive=[],health=db.get("health",{}).get("paper",{}).get("status"))
    runs = []
    for c in reversed(state["runs"]):
        live = [dict(stats(a), cash=round(a["cash"]/100,2),
                     shares={s:p["qty"] for s,p in a["lots"].items()},pending=a["pending"])
                for a in c["accounts"]]
        runs.append(dict(id=c["id"],days=c["days"],live=live,model=c["model"],
                         recent=c["recent"],market=c.get("market")))
    return dict(pool=pool,runs=runs,last=state.get("last"),archive=state["archive"],
                health=db.get("health",{}).get("paper",{}).get("status"))


def start(db,stop):
    if not ENABLED.is_file() or os.getenv("WATCH_LIVE")!="1":
        return
    def run():
        while not stop.is_set():
            try:
                tick(db,now())
            except Exception as exc:
                with db.tx():
                    db.health("paper","等待日线或行情校验 · "+type(exc).__name__)
                stop.wait(270)
            stop.wait(30)
    threading.Thread(target=run,daemon=True,name="paper").start()
