"""Point-in-time daily market participation, without today's portfolio memberships."""
from datetime import datetime,timedelta
from . import cycle_lab as c,cycle_engine as e,market,store

KEY="drivers:styles:v1"
LARGE="000300.SH"
SMALL="000852.SH"


def compute(raw):
    quotes={}
    for code,rows in raw.items():
        quotes[code]={str(market.day(r["date_ms"])):(r["close_price"],r.get("turnover")) for r in rows}
    days=sorted(set(quotes[LARGE]) & set(quotes[SMALL]))
    out={}
    for i in range(20,len(days)):
        day=days[i]
        span=days[i-20:i+1]
        if (datetime.fromisoformat(day)-datetime.fromisoformat(span[0])).days>42:
            continue
        amounts=[sum(quotes[s][d][1] or 0 for s in quotes) for d in span]
        if any(not quotes[s][d][1] or not quotes[s][d][0] for s in quotes for d in span):
            continue
        large,small=[round(100*(quotes[s][day][0]/quotes[s][span[0]][0]-1),2) for s in (LARGE,SMALL)]
        ratio=round(4*sum(amounts[-5:])/sum(amounts[-20:]),3)
        out[day]=dict(large=large,small=small,ratio=ratio,style="大盘" if large-small>2 else
                      "小盘" if small-large>2 else "均衡",cold=max(large,small)<0 or ratio<.8)
    return out


def history(db,at,day):
    old=db.get(KEY,{})
    if old.get("day")==day:
        return old["data"]
    p=dict(interval="1d",start=market.millis(at-timedelta(days=1824)),end=market.millis(at))
    rows=dict(c.groups(db,at,[LARGE,SMALL],p,True))
    data=compute(rows)
    if day not in data:
        raise ValueError("index coverage")
    with db.tx():
        db.put(KEY,dict(day=day,data=data,at=at.isoformat(timespec="seconds")))
    return data


def compare(pool,series,styles):
    cut=20+(len(series)-20)*2//3
    results={}
    for key,rows in (("early",series[:cut]),("late",series[cut-21:])):
        for cost in (1,2):
            lab=e.experiment(pool)
            a=e.new_account("G",e.CONFIGS[2])
            b=e.new_account("G",e.CONFIGS[2])
            b["participation"]=True
            lab["accounts"]=[a,b]
            for d,op,cl,sig,mapping in rows:
                e.step(lab,d,op,cl,dict(sig,participation=styles.get(d)),mapping,stress=cost)
            results[key+str(cost)]=[dict(ret=x["ret"],trades=x["trades"],dd=x["drawdown"],
                                            cover=x["cover"],mode=x["mode"]) for x in map(e.summary,(a,b))]
    return dict(split=series[cut][0],end=series[-1][0],results=results)
