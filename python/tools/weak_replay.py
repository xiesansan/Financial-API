"""Paired exits on a frozen schedule. All orders use the next observable open."""
from collections import Counter
from datetime import datetime
from pathlib import Path
import os
from watch_alerts import cycle_engine as e, cycle_signals as sig, cycle_lab as lab
from watch_alerts import store, market, network, settings, focus

END="2026-12-25"
PHASES=["偏弱","过渡","偏强"]


def pick(rule,i,prices,index):
    if index[i]<=index[i-1]:
        return
    ranked=[]
    for s,p in prices.items():
        if None in p[i-10:i+1] or p[i]<=p[i-1]:
            continue
        hit=p[i-1]*100<=95*p[i-6]
        lead=p[i]/p[i-10]-index[i]/index[i-10]
        if (rule==0 and hit or rule==1 and hit and p[i]>max(p[i-3:i])
                or rule==2 and lead>=.03 and p[i]>max(p[i-5:i])):
            ranked.append((lead,s))
    if ranked:
        return max(ranked)[1]


def feed(days,idx,stocks):
    if sorted(set(days))!=days or len(days)<255:
        raise ValueError("invalid dates")
    index=[idx[d] for d in days]
    regime=sig.regimes(days,index)
    prices={s:[rows.get(d,(None,None))[1] for d in days] for s,rows in stocks.items()}
    prev={}
    schedule={}
    for i,d in enumerate(days):
        op={s:r[d][0] for s,r in stocks.items() if d in r}
        close=prev|{s:p[i] for s,p in prices.items() if p[i]}
        if i>=220:
            phase=regime[d][0]
            if phase not in PHASES or len(close)!=len(stocks):
                raise ValueError("warmup")
            choices={}
            for k in range(3):
                if i>=schedule.get((phase,k),-1):
                    symbol=pick(k,i,prices,index)
                    if symbol:
                        choices[k]=symbol
                        schedule[phase,k]=i+9
            yield d,phase,prev,op,close,choices
        prev=close


def run(rows,phase,rule,follow,cost):
    a=e.new_account("G" if follow else "B",["probe",7,10,3])
    a.update(limit=10,risk_divisor=400)
    year={}
    fills=[]
    bydate=[]
    for i,(day,state,prev,op,close,choice) in enumerate(rows):
        if i:
            history=year.setdefault(day[:4],[a["nav"],0,0])
            events=e.fill(a,day,op,prev,{}, {},cost)
            fills.extend([[day,*row] for row in events])
            history[2]+=sum(row[-1] is not None for row in events)
            e.v1.mark(a,close)
            history[1]=a["nav"]
            bydate.append(a["nav"])
        if a["nav"]*100<=a["peak"]*88:
            a["mode"]="终止"
        for s,lot in a["lots"].items():
            lot["age"]+=1
            reason=e.exit_reason(a,lot,close[s],cost)
            if not follow and close[s]>=lot["entry"]+lot["distance"]:
                reason=reason or "兑现"
            if lot["age"]>=(7 if follow else 3):
                reason=reason or "到期"
            if reason:
                a["pending"].setdefault(s,reason)
        if state==phase and rule in choice and not a["lots"] and a["mode"]=="正常":
            a["pending"][choice[rule]]="买入"
    result=e.summary(a)
    result["days"]=len(bydate)
    result["exposure"]=None
    result["recipe"]=["超跌反弹","企稳确认","相对强势"][rule]
    result.update(years={y:[round(100*(b/p-1),3),n] for y,(p,b,n) in year.items()},
                  fills=fills,nav=bydate,held=len(a["lots"]))
    assert sum(row[-1] or 0 for row in fills)==a["gain"]-a["loss"]
    assert a["nav"]==a["cash"]+sum(close[s]*l["qty"] for s,l in a["lots"].items())
    return result


def compare(days,idx,stocks):
    data=list(feed(days,idx,stocks))
    phases=[r[1] for r in data[:-1]]
    out=dict(pool=sorted(stocks),start=data[1][0],end=data[-1][0],days=len(phases),
             counts=Counter(phases),episodes=Counter(p for i,p in enumerate(phases)
             if not i or phases[i-1]!=p),dates=[x[0] for x in data[1:]],models=[])
    for j,phase in enumerate(PHASES):
        for k in range(3):
            group=[]
            for follow in (False,True):
                pair=[run(data,phase,k,follow,c) for c in (1,2)]
                out["models"].append(pair)
                group.append(pair[0])
            entries=[[r[:2] for r in g["fills"] if r[2]=="买入"] for g in group]
            for a in group:
                a.update(phase=phase,paired=entries[0]==entries[1])
            print(j,k,"matched",entries[0]==entries[1])
            for f,(a,b) in enumerate(out["models"][-2:]):
                print(j,k,f,*[a[t] for t in ["ret","drawdown","trades","wins","withoutBest"]],
                      b["ret"],a["held"])
    print(out["start"],out["end"],len(phases),[phases.count(p) for p in PHASES],
          [out["episodes"][p] for p in PHASES])
    return out


def main():
    os.umask(0o077)
    settings.Settings().apply()
    db=store.Store("ledger/watch-alerts.sqlite3")
    watch=sorted(focus.watch(db))
    assert watch
    root=Path(__file__).resolve().parent
    def ms(d):
        return market.millis(datetime.fromisoformat(d).replace(tzinfo=store.SH))
    p=dict(start=ms("2021-12-27"),end=ms(END+"T16:00"),interval="1d")
    t=store.now()
    raw=network.fetch(db,t,"a-share-index/prices/historical",dict(p,thscode=lab.INDEX))
    idx=lab.series(raw["item"],END)
    days=sorted(idx)
    print("index",days[0],days[-1],len(days))
    assert days[-1]==END
    for adj in ("forward","none"):
        stocks={}
        for s,r in lab.groups(db,t,watch,dict(p,adjust=adj),False):
            book=lab.series([x for x in r if x.get("volume") and x.get("open_price")],END)
            stocks[s]={d:(round(x["open_price"]*100),book[d]) for x in r
                       if (d:=str(market.day(x["date_ms"]))) in book}
        print(adj,[len(set(days)-set(r)) for r in stocks.values()])
        assert all(any(day in r for day in days[:220]) for r in stocks.values())
        assert sorted(stocks)==watch
        result=compare(days,idx,stocks)
        assert sorted(focus.watch(db))==watch
        (root/(adj+".json")).write_text(store.dump(result))


if __name__=="__main__":
    main()
