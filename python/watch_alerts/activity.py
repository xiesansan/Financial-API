"""Rolling six-calendar-month activity. Only executed buys and sells count."""
from calendar import monthrange
from datetime import date


def window(state,day,price):
    if len(day)!=10:
        return
    dt=date.fromisoformat(day)
    m=(dt.month+5)%12+1
    y=dt.year-int(dt.month<=6)
    cutoff=str(date(y,m,min(dt.day,monthrange(y,m)[1])))
    prices=state.setdefault("benchmark",[])
    prices.append([day,price])
    while len(prices)>1 and prices[1][0]<=cutoff:
        prices.pop(0)
    if prices[0][0]>cutoff:
        return
    first=prices[0][1]
    extreme=price*100<=first*80
    if extreme:
        low=first
        for _,p in prices:
            low=min(low,p)
            if p*100>low*110:
                extreme=False
                break
    return cutoff,extreme


def record(account,day,filled,period):
    info=account.setdefault("activity",dict(windows=0,missed=0,exempt=0,last=None))
    if filled:
        info["last"]=day
    if not period:
        return
    start,extreme=period
    info["windows"]+=1
    if not info["last"] or info["last"]<=start:
        if extreme:
            info["exempt"]+=1
        else:
            info["missed"]+=1
            info["gap"]=[start,day]


def scan(prices,fills):
    dates={x[0] for x in fills}
    state={}
    for d,p in prices:
        record(state,d,d in dates,window(state,d,p))
    return state.get("activity",{})


def eligible(info):
    return (info.get("windows",0)>info.get("exempt",0)
            and not info.get("missed") and not info.get("liveMissed"))


def gold_check(bars,early,late,live):
    info=scan([(d,p) for d,_,p in bars[121:]],early["fills"]+late["fills"])
    prices=[(d,p) for d,_,p in bars[len(bars)-live["days"]:]]
    forward=scan(prices,live["fills"])
    info["liveMissed"]=forward.get("missed",0)
    return info
