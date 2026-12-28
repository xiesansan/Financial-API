"""Independent CNY gold ETF research. No order or equity publication channel."""
from datetime import timedelta
from math import isfinite
from . import market,network,activity

KEY="gold:v1"
PANEL=KEY+":panel"
FUND="518880.SH"
CAPITAL=400_000
RULES=[("均线",20),("均线",60),("均线",120),("突破",20),("突破",55),("回调",10)]


def replay(bars,start,stop,kind,n,cost=1,filters=None):
    # Prices in thousandths. 5 bps all-in per side, integer lots, no leverage.
    cash=peak=nav=CAPITAL*1000
    units=basis=high=wins=trades=dd=0
    fills=[]
    for i in range(start,stop):
        day,op,close=bars[i]
        prev=[x[2] for x in bars[i-n-1:i-1]]
        last=bars[i-1][2]
        if kind=="持有":
            buy=True
        elif kind=="均线":
            buy=last>sum(prev)/n
        elif kind=="突破":
            buy=last>min(prev[-(n//2):]) if units else last>max(prev)
        elif kind=="回调":
            avg=sum(prev)/n
            buy=last<avg if units else last<avg*.98 and last>bars[i-2][2]
        else:
            raise ValueError("rule")
        if units and last<=high*.93 and kind!="持有":
            buy=False
        if filters is not None:
            regime=filters.get(bars[i-1][0],{}).get("signal")
            buy=buy and (regime!="逆风" if units else regime=="顺风")
        def charge(value):
            return (value*5*cost+9999)//10000
        if buy and not units and op<last*1.095:
            units=(cash*10000//(op*(10000+cost*5)*100))*100
            if units:
                basis=op*units+charge(op*units)
                cash-=basis
                high=op
                fills.append([day,"买入",op,units,None])
        elif not buy and units and op>last*.905:
            proceeds=op*units-charge(op*units)
            net=proceeds-basis
            fills.append([day,"卖出",op,units,round(net/1000,2)])
            trades+=1
            wins+=int(net>0)
            cash+=proceeds
            units=0
        high=max(close,high)
        nav=cash+units*close
        peak=max(nav,peak)
        dd=max(dd,1-nav/peak)
    return dict(nav=round(nav/1000,2),ret=round(100*(nav/(CAPITAL*1000)-1),2),
                dd=round(dd*100,2),trades=trades,win=round(wins*100/trades,2) if trades else None,
                days=stop-start,units=units,fills=fills)


def build(bars,birth):
    end=len(bars)
    split=121+(end-121)*2//3
    first=lambda d:next((i for i,b in enumerate(bars) if b[0]>d),end)
    start=first(birth["start"])
    if start<121:
        raise ValueError("missing warmup")
    base=replay(bars,split,end,"持有",1)
    rows=[]
    for rule,born in birth["rules"].items():
        kind,num=rule.split()
        n=int(num)
        early=replay(bars,121,split,kind,n)
        late=replay(bars,split,end,kind,n)
        stress=replay(bars,split,end,kind,n,2)
        live=replay(bars,first(born),end,kind,n)
        passed=(min(early["trades"],late["trades"])>=6 and min(early["ret"],stress["ret"])>0
                and late["ret"]>base["ret"] and max(early["dd"],late["dd"],stress["dd"])<=15)
        check=activity.gold_check(bars,early,late,live)
        rows.append(dict(key=rule,born=born,early=early["ret"],late=late,stress=stress["ret"],
                         live=live,activity=check,passed=passed and activity.eligible(check)))
    rows.sort(key=lambda r:(activity.eligible(r["activity"]),r["passed"],r["stress"]-r["late"]["dd"]),reverse=True)
    if (end-start)//60>birth["round"]:
        birth["round"]=(end-start)//60
        for r in rows:
            kind,num=r["key"].split()
            if r["live"]["days"]<60 or r["live"]["ret"]<=0 or not activity.eligible(r["activity"]):
                continue
            candidate=next((kind+" "+str(n) for n in (int(num)+5,int(num)-5)
                            if 5<=n<=120 and kind+" "+str(n) not in birth["rules"]),None)
            if candidate:
                birth["rules"][candidate]=bars[-1][0]
                return build(bars,birth)
    return dict(symbol=FUND,capital=CAPITAL,start=bars[121][0],split=bars[split][0],
                day=bars[-1][0],forward=birth["start"],base=base,rows=rows,
                prices=[[d,c] for d,_,c in bars[split:]],count=end)


def tick(db,at):
    day=at.date() if (at.hour,at.minute)>=(15,45) else at.date()-timedelta(days=1)
    while day.weekday()>4 or db.get("calendar:"+day.strftime("%Y%m%d")) is False:
        day-=timedelta(days=1)
    prior=db.get(PANEL,{})
    if prior.get("day")==str(day) and not prior.get("error"):
        if prior.get("rows") and "activity" not in prior["rows"][0]:
            result=build(db.get(KEY+":bars"),db.get(KEY+":birth"))
            with db.tx():
                db.put(PANEL+":before-activity",prior)
                db.put(PANEL,result)
        return
    if at.timestamp()<prior.get("retry",0):
        return
    try:
        end=at.replace(year=day.year,month=day.month,day=day.day,hour=15,minute=30)
        raw=network.fetch(db,at,"fund/market/historical",dict(thscode=FUND,interval="1d",
            start=market.millis(at-timedelta(days=1820)),end=market.millis(end)))
        if raw.get("thscode")!=FUND:
            raise ValueError("symbol")
        bars=[]
        for v in raw["item"]:
            d=market.day(v["date_ms"])
            if d>day or not (v.get("volume") or 0)>0:
                continue
            prices=[v["open_price"],v["close_price"]]
            if not all(isfinite(p) and p>0 for p in prices):
                raise ValueError("price")
            bars.append([str(d),*(round(p*1000) for p in prices)])
        bars.sort()
        if len(bars)<650 or len({r[0] for r in bars})!=len(bars) or bars[-1][0]!=str(day):
            raise ValueError("incomplete")
        born=db.get(KEY+":birth",dict(start=str(day),round=0,
                        rules={k+" "+str(n):str(day) for k,n in RULES}))
        previous=db.get(KEY+":bars",[])
        if previous:
            old={r[0]:r for r in previous}
            if any(d in old and old[d]!=[d,o,c] for d,o,c in bars):
                raise ValueError("revised")
            bars=[r for r in previous if r[0]<bars[0][0]]+bars
        result=build(bars,born)
        with db.tx():
            db.put(KEY+":bars",bars)
            db.put(KEY+":birth",born)
            db.put(PANEL,result)
    except Exception as exc:
        with db.tx():
            db.put(PANEL,dict(prior,error=type(exc).__name__,retry=at.timestamp()+3600))
