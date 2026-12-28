"""Long-only paper experiment. Integer cents, no market or broker connection."""
from itertools import product

CAPITAL = 15_000_000
INDEX = "000001.SH"
STYLES = ("趋势跟随", "回调买入", "相对强势")
BASE = "自选等权"


def account(config):
    return dict(config=config, cash=CAPITAL, nav=CAPITAL, peak=CAPITAL, dd=0, fees=0,
                lots={}, pending={}, wins=0, trades=0, gain=0, loss=0, cooldown=0)


def fee(value, sell):
    # Commission 2.5 bp, minimum 5 yuan. Transfer 0.1 bp, sale tax 5 bp.
    return max(500, (value*25+99999)//100000) + (value+99999)//100000 + (
        (value+1999)//2000 if sell else 0)


def mark(a, prices):
    a["nav"] = a["cash"] + sum(prices[s]*p["qty"] for s,p in a["lots"].items())
    a["peak"] = max(a["peak"],a["nav"])
    a["dd"] = max(a["dd"], 1-a["nav"]/a["peak"])


def execute(a, day, prices, prev, blocked=()):
    """One later observation per order. Blocked exits stay queued."""
    orders, a["pending"] = a["pending"], {}
    fills = []
    for s,reason in sorted(orders.items(), key=lambda x: x[1]=="买入"):
        sell = reason != "买入"
        lot = a["lots"].get(s)
        if sell != bool(lot):
            continue
        price = prices[s]
        # Conservative no-fill near daily barriers. No optimistic stop fills.
        if (s in blocked or abs(price-prev[s])*1000 >= prev[s]*95 or
                (sell and lot["date"] >= day)):
            if sell:
                a["pending"][s] = reason
            continue
        slip = max(1,(price*5+9999)//10000)
        px = price-slip if sell else price+slip
        if px <= 0:
            continue
        profit = None
        if sell:
            qty = lot["qty"]
            value = qty*px
            charge = fee(value,True)
            profit = value-charge-lot["basis"]
            a["cash"] += value-charge
            a["trades"] += 1
            a["wins"] += int(profit>0)
            a["gain"] += max(profit,0)
            a["loss"] += max(-profit,0)
            del a["lots"][s]
        else:
            base = a["config"][0]==BASE
            if not base and len(a["lots"])>=2:
                continue
            cap = CAPITAL//(len(prices)-1) if base else a["nav"]*a["config"][2]//100
            budget = min(a["cash"], cap)
            qty = budget//(100*px)*100
            while qty and qty*px+fee(qty*px,False)>budget:
                qty -= 100
            if not qty:
                continue
            charge = fee(qty*px,False)
            a["cash"] -= qty*px+charge
            a["lots"][s] = dict(qty=qty,basis=qty*px+charge,date=day,entry=px,high=px,age=0)
        a["fees"] += charge
        fills.append([s,reason,qty,px,charge,profit])
    mark(a,prices)
    return fills


def plan(a, hist, prices, daily):
    """hist contains strictly previous daily closes. Only risk exits run intraday."""
    style,n,weight,stop = a["config"]
    if style==BASE:
        if not a.get("started"):
            a["pending"] = {s:"买入" for s in prices if s!=INDEX}
            a["started"] = True
        return
    if daily:
        a["cooldown"] = max(0,a["cooldown"]-1)
    bench = prices[INDEX]/hist[-n][INDEX]-1
    risk = prices[INDEX]*10 < sum(x[INDEX] for x in hist[-10:])*.97
    brake = a["nav"] <= a["peak"]*.88
    for s,lot in a["lots"].items():
        lot["high"] = max(lot["high"],prices[s])
        lot["age"] += int(daily)
        reason = None
        if brake:
            reason = "账户回撤"
        elif prices[s]*100 <= lot["entry"]*(100-stop):
            reason = "止损"
        elif prices[s]*100 <= lot["high"]*(100-stop):
            reason = "移动止盈"
        elif daily and (risk or lot["age"]>=n or prices[s]<hist[-n][s]):
            reason = "到期或转弱"
        if reason:
            a["pending"].setdefault(s,reason)
            a["cooldown"] = 2
    if not daily or brake or risk or a["cooldown"] or a["pending"]:
        return
    scores = []
    for s,p in prices.items():
        if s==INDEX or s in a["lots"]:
            continue
        change = p/hist[-n][s]-1
        gap = p*n/sum(x[s] for x in hist[-n:])-1
        if style==STYLES[0] and gap>0 and change>.01:
            scores.append((gap,s))
        if style==STYLES[1] and -.08<gap<-.015 and p>hist[-1][s]:
            scores.append((-gap,s))
        if style==STYLES[2] and change>max(0,bench+.01):
            scores.append((change-bench,s))
    for _,s in sorted(scores,reverse=True)[:max(0,2-len(a["lots"]))]:
        a["pending"][s] = "买入"


def stats(a):
    n = a["trades"]
    return dict(config=a["config"], equity=round(a["nav"]/100,2), fees=round(a["fees"]/100,2),
                ret=round((a["nav"]/CAPITAL-1)*100,3), drawdown=round(a["dd"]*100,3),
                trades=n, wins=a["wins"], win=round(100*a["wins"]/n,2) if n else None,
                realized=round((a["gain"]-a["loss"])/100,2),
                weight=round(100*(1-a["cash"]/a["nav"]),2) if a["nav"] else 0)


def replay(config, series, start, end):
    a = account(config)
    hist = [r[2] for r in series[start-20:start]]
    plan(a,hist[:-1],hist[-1],True)
    for day,op,close in series[start:end]:
        execute(a,day,op,hist[-1])
        mark(a,close)
        plan(a,hist,close,True)
        hist.append(close)
    return stats(a)


def rank(s):
    return (s["trades"]>=5, s["ret"]-s["drawdown"]+.04*((s["win"] or 0)-50), s["trades"])


def select(series):
    """Choose on training + validation only. Holdout never participates in ranking."""
    end = len(series)
    if end < 260:
        raise ValueError("共同日线不足 260 日")
    span = min(120,(end-20)//4)
    start, valid, test = end-4*span,end-2*span,end-span
    result = []
    for style in STYLES:
        grid = [[style,n,w,stop] for n,(w,stop) in product((3,7,15),((20,3),(30,5),(40,7)))]
        trained = sorted((replay(c,series,start,valid) for c in grid),key=rank,reverse=True)
        options = [(t,replay(t["config"],series,valid,test)) for t in trained[:3]]
        train,val = max(options,key=lambda pair:rank(pair[1]))
        result.append(dict(train=train,valid=val,test=replay(train["config"],series,test,end)))
    base = [BASE,0,0,0]
    result.append(dict(test=replay(base,series,test,end)))
    return dict(windows=[[series[i][0],series[j-1][0]] for i,j in
                         [(start,valid),(valid,test),(test,end)]], trials=27, rows=result)


def eligible(row, baseline, live, control, days):
    return (days>=60 and live["trades"]>=12 and (live["win"] or 0)>=55
            and live["realized"]>0 and live["drawdown"]<=12
            and live["ret"]>max(0,control["ret"]) and row["valid"]["ret"]>0
            and row["test"]["ret"]>max(0,baseline["ret"]) and row["test"]["trades"]>=5)
