"""Daily experiments. Integer cents, only the supplied watch list is tradable."""
from . import paper_engine as v1
from . import activity
from .cycle_signals import ceiling, reject

STAGES = dict(A="原始参数", B="统一风险", C="大周期", D="小周期", E="行业确认",
              F="情绪过滤", G="风险预算＋跟踪退出", H="全条件＋跟踪退出")
SWITCH = "周期切换"
# Freeze the first paper experiment's selected parameters before testing new rules.
CONFIGS = [(v1.STYLES[0],7,40,7), (v1.STYLES[1],3,20,3), (v1.STYLES[2],15,40,7)]


def rotation(signals):
    """Return tomorrow's entry recipe, gross ceiling and risk divisor."""
    long,short,mood=signals["long"],signals["short"],signals["mood"]
    cash=(None,0,800)
    if long=="未知" or short in ("下行","未知") or mood in ("退潮","未知"):
        return cash
    if long=="偏弱":
        if short in ("修复","上行") and mood in ("修复","扩散"):
            return CONFIGS[1],10,800
        return cash
    if long=="过渡":
        return CONFIGS[1],20,400
    if long=="偏强":
        if short=="上行" and mood!="过热":
            return CONFIGS[2 if mood=="扩散" else 0],60,200
        return CONFIGS[1],30,400
    return cash


def record_phase(a, phase, previous):
    """Compound close-to-close returns by the regime known at yesterday's close."""
    row=a["phases"].setdefault(phase,dict(days=0,factor=1,peak=1,dd=0))
    row["days"]+=1
    row["factor"]*=a["nav"]/previous
    row["peak"]=max(row["peak"],row["factor"])
    row["dd"]=max(row["dd"],1-row["factor"]/row["peak"])


def new_account(stage, config):
    a = v1.account(config)
    a.update(stage=stage, mode="正常", wait=0, streak=0, anchor=0,
             best=0, losses=0, missed=0, windows=[], clean=0, start=v1.CAPITAL,
             shadow=dict(cash=v1.CAPITAL, shares={}, target=0, nav=v1.CAPITAL),
             total_weight=0, days=0, gaps=0, samples=0, signals=0, rejected={},phases={})
    return a


def experiment(pool):
    accounts = [new_account(k,c) for c in CONFIGS for k in STAGES]
    accounts.append(new_account("I",[SWITCH,0,0,0]))
    accounts.append(new_account("等权",[v1.BASE,0,0,0]))
    return dict(pool=sorted(pool), accounts=accounts, day="", prices={}, recent=[], archive=[])


def slipped(price, sell, stress=1):
    change = max(1,(price*5+9999)//10000)*stress
    return max(1,price-change if sell else price+change)


def net_sale(price, qty, stress=1):
    gross = slipped(price,True,stress)*qty
    return gross-v1.fee(gross,True)*stress


def reserve(lot, stress=1):
    return max(0, lot["basis"]-net_sale(lot["floor"],lot["qty"],stress))


def reduce_risk(a, signals):
    """Only call once per completed day. All-time peak and drawdown stay intact."""
    if a["stage"] in ("等权","A"):
        return
    if a["mode"]=="试运行":
        if a["nav"]*100 <= a["anchor"]*98:
            a["mode"]="终止"
        elif a["nav"]*100 > a["peak"]*94:
            a["mode"]="正常"
        return
    if a["mode"]=="正常" and a["nav"]*100<=a["peak"]*88:
        a.update(mode="暂停",wait=0,streak=0)
    elif a["mode"]=="暂停" and not a["lots"]:
        a["wait"] += 1
        ready = (signals["long"] in ("偏强","过渡") and signals["short"]=="上行"
                 and signals["mood"] not in ("未知","退潮"))
        a["streak"] = a["streak"]+1 if ready else 0
        if a["wait"]>=10 and a["streak"]>=3:
            a.update(mode="试运行",anchor=a["nav"])


def budget(a, symbol, prices, mapping, limit, stress):
    nav = a["nav"]
    positions = a["lots"]
    if a["stage"]=="等权":
        return min(a["cash"],v1.CAPITAL//len(prices)), nav
    if a["stage"]=="A":
        cap=min(a["cash"],nav*a["config"][2]//100)
        if a.get("shared"):
            room=nav*limit//100-sum(prices[s]*p["qty"] for s,p in positions.items())
            cap=min(cap,room)
        return cap,nav
    used = sum(prices[s]*p["qty"] for s,p in positions.items())
    industry = mapping.get(symbol)
    sector = sum(prices[s]*p["qty"] for s,p in positions.items()
                 if industry and industry==mapping.get(s))
    remaining = nav//100-sum(reserve(p,stress) for p in positions.values())
    divisor = 800 if a["mode"]=="试运行" else 400 if nav*100<=a["peak"]*94 else 200
    divisor=max(divisor,a.get("risk_divisor",200))
    cap = min(a["cash"],nav//4,nav*35//100-sector,nav*limit//100-used)
    return cap,min(nav//divisor,remaining)


def size(a, symbol, prices, mapping, limit, stress=1):
    cap,risk = budget(a,symbol,prices,mapping,limit,stress)
    if min(cap,risk)<=0:
        return None
    px = slipped(prices[symbol],False,stress)
    plan=a.get("entry_config",a["config"])
    if plan is None:
        return None
    distance = max(1,(px*plan[3]+99)//100)
    floor = max(1,px-distance)
    # Search affordable round lots, including adverse execution and both fees.
    lo,hi = 0,cap//(px*100)
    while lo<hi:
        mid=(lo+hi+1)//2
        value=px*100*mid
        basis=value+v1.fee(value,False)*stress
        if basis<=cap and basis-net_sale(floor,mid*100,stress)<=risk:
            lo=mid
        else:
            hi=mid-1
    if not lo:
        return None
    qty=lo*100
    basis=px*qty+v1.fee(px*qty,False)*stress
    follow=a["stage"] in ("G","H") or (a["stage"]=="I" and plan[0]!=v1.STYLES[1])
    return dict(entry=px, qty=qty, basis=basis, floor=floor, distance=distance,
                plan=plan, follow=follow, phase=a.get("phase"),
                high=px, age=0, risk=reserve(dict(basis=basis,qty=qty,floor=floor),stress))


def exit_reason(a, lot, close, stress=1):
    """Only ratchet after a completed close. Never assume a fill at the stop."""
    if a["mode"] in ("暂停","终止"):
        return "账户回撤"
    if close<=lot["floor"]:
        return "初始止损" if lot["floor"]<lot["entry"] else "跟踪退出"
    lot["high"]=max(lot["high"],close)
    if lot["follow"]:
        high,unit=lot["high"],lot["distance"]
        if high>=lot["entry"]+unit:
            level=lot["entry"]
            while net_sale(level,lot["qty"],stress)<lot["basis"]:
                level+=1
            lot["floor"]=max(lot["floor"],level)
        if high>=lot["entry"]+2*unit:
            lot["floor"]=max(lot["floor"],high-(3*unit+1)//2)
    else:
        lot["floor"]=max(lot["floor"],lot["high"]*(100-lot["plan"][3])//100)
    return ""


def blocked(s, price, prior, sell, bounds):
    if price is None or not prior:
        return True
    # Exact bounds take priority. Fallback is deliberately conservative.
    if s in bounds:
        lower,upper = bounds[s]
        return price<=lower if sell else price>=upper
    return price*1000<=prior*905 if sell else price*1000>=prior*1095


def fill(a, day, op, prev, mapping, bounds, stress):
    pending,a["pending"]=a["pending"],{}
    marks = {s:op.get(s) or prev[s] for s in prev}
    v1.mark(a,marks)
    events=[]
    for s,reason in sorted(pending.items(),key=lambda x:x[1]=="买入"):
        sell=reason!="买入"
        lot=a["lots"].get(s)
        if sell!=bool(lot) or s not in prev:
            continue
        if blocked(s,op.get(s),prev[s],sell,bounds) or (sell and day<=lot["date"]):
            if sell or a["stage"]=="等权":
                a["pending"][s]=reason
            events.append([s,"未成交",0,0,None])
            a["missed"]+=1
            continue
        pnl=None
        if sell:
            px,qty=slipped(op[s],True,stress),lot["qty"]
            charge=v1.fee(px*qty,True)*stress
            pnl=px*qty-charge-lot["basis"]
            a["cash"]+=px*qty-charge
            a["trades"]+=1
            a["wins"]+=int(pnl>0)
            a["losses"]+=int(pnl<0)
            a["gain"]+=max(pnl,0)
            a["loss"]+=max(-pnl,0)
            a["best"]=max(a["best"],pnl)
            del a["lots"][s]
        else:
            if a["stage"]!="等权" and len(a["lots"])>=2:
                continue
            if a["mode"] in ("暂停","终止") or (a["stage"]!="等权" and
                    a["mode"]=="正常" and a["nav"]*100<=a["peak"]*88):
                continue
            lot=size(a,s,marks,mapping,a["limit"],stress)
            if not lot:
                events.append([s,"风险预算不足",0,0,None])
                a["missed"]+=1
                continue
            lot["date"]=day
            a["lots"][s]=lot
            px,qty=lot["entry"],lot["qty"]
            charge=lot["basis"]-px*qty
            a["cash"]-=lot["basis"]
        a["fees"]+=charge
        v1.mark(a,marks)
        events.append([s,reason,qty,px,pnl])
    return events


def shadow(b, op, prev, close, bounds, stress):
    """Rebalance an equal-weight comparator to yesterday's observed exposure."""
    each=b["nav"]*b["target"]//10000//len(close)
    changes=[]
    for s in close:
        if op.get(s):
            target=each//(op[s]*100)*100
            changes.append((target-b["shares"].get(s,0),s))
    for delta,s in sorted(changes):
        if not delta or blocked(s,op[s],prev[s],delta<0,bounds):
            continue
        px=slipped(op[s],delta<0,stress)
        while delta>0 and delta*px+v1.fee(delta*px,False)*stress>b["cash"]:
            delta-=100
        if delta:
            b["cash"]-=delta*px+v1.fee(abs(delta)*px,delta<0)*stress
            b["shares"][s]=b["shares"].get(s,0)+delta
    b["nav"]=b["cash"]+sum(close[s]*q for s,q in b["shares"].items())


def decide(a, hist, prices, signals, mapping, stress):
    stage=a["stage"]
    a["limit"]=ceiling(stage,signals)
    if stage=="等权":
        if not a.get("started"):
            a["pending"]={s:"买入" for s in prices if s!=v1.INDEX}
            a["started"]=True
        return []
    reduce_risk(a,signals)
    if a.get("participation"):
        p=signals.get("participation")
        if not p or p["cold"]:
            a["limit"]=0
    context=signals.get("drivers",{}) if a.get("drivers") else {}
    if a.get("drivers"):
        a["limit"]=min(a["limit"],context.get("limit",0))
    if stage=="I":
        a["entry_config"],a["limit"],a["risk_divisor"]=rotation(signals)
        a["phase"]=signals["long"]
    shared=signals.get("shared") if a.get("shared") else None
    if shared:
        a["limit"]=min(a["limit"],shared["limit"])
    plan=a.get("entry_config",a["config"])
    a["cooldown"]=max(0,a["cooldown"]-1)
    legacy_risk = prices[v1.INDEX]*10 < sum(r[v1.INDEX] for r in hist[-10:])*.97
    for s,lot in a["lots"].items():
        lot["age"]+=1
        reason=exit_reason(a,lot,prices[s],stress)
        if context:
            reason=reason or context["rows"].get(s,{}).get("exit")
        if shared:
            reason=reason or shared["rows"][s]["exit"]
        if stage=="A" and a["nav"]*100<=a["peak"]*88:
            reason="账户回撤"
        if stage=="I" and lot["phase"]!=signals["long"]:
            reason=reason or "大周期切换"
        if legacy_risk or not a["limit"]:
            reason=reason or "市场防御"
        n=lot["plan"][1]
        if not a.get("drivers") and (lot["age"]>=n or prices[s]<hist[-n][s]) and (
                not lot["follow"] or lot["high"]<lot["entry"]+lot["distance"]):
            reason=reason or "到期或转弱"
        if reason:
            a["pending"].setdefault(s,reason)
            a["cooldown"]=2
    exposure=sum(prices[s]*v["qty"] for s,v in a["lots"].items() if s not in a["pending"])
    for s in sorted(a["lots"],key=lambda k:prices[k]/a["lots"][k]["entry"]):
        if exposure*100<=a["nav"]*a["limit"]:
            break
        if s not in a["pending"]:
            a["pending"][s]="仓位收缩"
            exposure-=prices[s]*a["lots"][s]["qty"]
    if not plan or a["cooldown"] or a["pending"] or len(a["lots"])>=2:
        return []
    probe=v1.account(plan)
    # Rank only stocks still eligible for a new position.
    prices={s:p for s,p in prices.items() if s not in a["lots"]}
    if context:
        if not legacy_risk:
            probe["pending"]={s:"买入" for s in context["order"] if s in prices and s!=v1.INDEX}
    elif a.get("rule"):
        from .recipes import entry
        if not legacy_risk:
            probe["pending"]=entry(a["rule"],hist,prices,signals,v1.INDEX)
    else:
        v1.plan(probe,hist,prices,True)
    rejected=[]
    for s in probe["pending"]:
        if s in a["lots"] or len(a["lots"])+len(a["pending"])>=2:
            continue
        rule=reject("H" if stage=="I" else stage,signals,mapping.get(s),plan[0])
        if shared and shared["rows"][s]["blocks"]:
            rule=rule or shared["rows"][s]["blocks"][0]
        if not a["limit"]:
            rule="周期防御"
        if a["mode"] in ("暂停","终止") or (stage=="A" and a["nav"]*100<=a["peak"]*88):
            rule="账户暂停"
        a["signals"]+=1
        if rule:
            rejected.append([s,rule])
            a["rejected"][rule]=a["rejected"].get(rule,0)+1
        else:
            a["pending"][s]="买入"
    return rejected

def summary(a):
    n, wins, losses = a["trades"],a["wins"],a["losses"]
    gain = a["gain"]/wins if wins else None
    loss = a["loss"]/losses if losses else None
    periods = a["windows"]
    positive = sum(x>0 for x in periods)
    realized = a["gain"]-a["loss"]
    phases={k:dict(days=r["days"],ret=round((r["factor"]-1)*100,3),
                   dd=round(r["dd"]*100,3)) for k,r in a["phases"].items()}
    return dict(v1.stats(a),stage=a["stage"],mode=a["mode"],days=a["days"],activity=a.get("activity"),
                phases=phases,recipe=(a.get("entry_config") or ["现金防御"])[0],
                limit=a.get("limit",0),
                avgWin=round(gain/100,2) if gain else None,
                avgLoss=round(loss/100,2) if loss else None,
                payoff=round(gain/loss,2) if loss and gain else None,
                expectancy=round(realized/n/100,2) if n else None,
                withoutBest=round((realized-a["best"])/100,2),
                best=round(a["best"]/100,2),missed=a["missed"],gaps=a["gaps"],
                positive=positive,windows=len(periods),cleanDays=a["clean"],
                worst=min(periods,default=None),
                hit60=round(100*positive/len(periods),1) if periods else None,
                cover=round(100*a["samples"]/a["days"],1) if a["days"] else None,
                exposure=round(a["total_weight"]/a["days"],2) if a["days"] else None,
                shadow=round(100*(a["shadow"]["nav"]/v1.CAPITAL-1),3),
                pending=dict(a["pending"]),rejected=dict(a["rejected"]))


def qualifies(s, control):
    return (s["stage"]!="等权" and s["windows"]>=3 and s["trades"]>=12
            and (s.get("activity") is None or activity.eligible(s["activity"]))
            and s["hit60"]>50 and s["hit60"]>control["hit60"] and s["cleanDays"]>=180
            and s["withoutBest"]>0 and s["drawdown"]<=12
            and s["ret"]>max(0,control["ret"],s["shadow"]))


def step(lab, day, op, close, signals, mapping, bounds=None, stress=1):
    """One dated bar. Orders already queued yesterday execute before close decisions."""
    if day<=lab["day"]:
        return None
    pool=lab["pool"]
    if set(close)-{v1.INDEX} - set(pool) or set(op)-set(pool):
        raise ValueError("自选范围外的数据")
    if any(type(p)!=int or p<=0 for p in (*close.values(),*op.values())):
        raise ValueError("价格必须是正整数分")
    index=close[v1.INDEX]
    prev=lab["prices"]
    current={s:close.get(s,prev.get(s)) for s in pool}
    if any(not p for p in current.values()):
        raise ValueError("缺少初始估值")
    missing=set(pool)-set(close)
    if set(op)!=set(pool)-missing:
        raise ValueError("开收盘数据不一致")
    bounds=bounds or {}
    history=lab.setdefault("history",[])
    signal_prices=dict(current)
    signal_prices[v1.INDEX]=index
    active=len(history)>=20
    events,declined={},{}
    if active:
        period=activity.window(lab,day,index)
        for a in lab["accounts"]:
            key=a["stage"]+" "+a["config"][0]
            if lab.get("ready"):
                previous=a["nav"]
                shadow(a["shadow"],op,prev,current,bounds,stress)
                events[key]=fill(a,day,op,prev,lab["mapping"],bounds,stress)
                activity.record(a,day,any(v[2]>0 and v[3]>0 for v in events[key]),period)
                a["days"]+=1
                a["gaps"]+=int(bool(missing))
                v1.mark(a,current)
                record_phase(a,lab["signals"]["long"],previous)
                weight=1-a["cash"]/a["nav"]
                a["total_weight"]+=100*weight
                a["shadow"]["target"]=round(weight*10000)
                if a["days"]%60==0:
                    a["windows"].append(round(100*(a["nav"]/a["start"]-1),5))
                    a["start"]=a["nav"]
            # Filtering is based on information known at this close for next session.
            needed = (a["stage"] not in ("E","F","H","I") or
                      all(mapping.get(s) in signals["sectors"] for s in pool))
            if a["stage"] in ("F","H","I") and signals["mood"]=="未知":
                needed=False
            if a.get("drivers"):
                needed=signals.get("drivers",{}).get("complete",False)
            if a.get("shared"):
                needed=needed and signals["shared"]["complete"]
            if a.get("participation"):
                needed=bool(signals.get("participation"))
            if a["stage"] in ("C","D","E","F","H","I") and signals["long"]=="未知":
                needed=False
            if lab.get("ready"):
                complete=a.get("observed",False) and not missing
                a["samples"]+=int(complete)
                a["clean"]=a["clean"]+1 if complete else 0
            a["observed"]=needed and not missing
            declined[key]=decide(a,history,signal_prices,signals,mapping,stress)
            for s in missing:
                if a["pending"].get(s)=="买入" and a["stage"]!="等权":
                    del a["pending"][s]
            for item in events.get(key,[]):
                lab["recent"]= [[day,key,*item]]+lab["recent"][:19]
        lab["ready"]=True
    history.append(signal_prices)
    lab["history"]=history[-20:]
    lab.update(prices=current,day=day,signals=signals,mapping=mapping,missing=sorted(missing))
    audit=dict(day=day,signals=signals,mapping=mapping,missing=sorted(missing),
               events={k:v for k,v in events.items() if v},
               declined={k:v for k,v in declined.items() if v},
               nav=[a["nav"] for a in lab["accounts"]])
    return audit


def review(lab, stressed):
    """Require the same strategy to pass independently under both cost schedules."""
    days=lab["accounts"][0]["days"]
    if not days or days%60:
        return
    if lab["day"]!=stressed["day"] or lab["pool"]!=stressed["pool"]:
        raise ValueError("成本对照日期或自选池不一致")
    scores=[summary(a) for a in lab["accounts"]]
    doubled=[summary(a) for a in stressed["accounts"]]
    for s,t in zip(scores[:-1],doubled[:-1],strict=True):
        if (s["stage"],s["config"],s["days"])!=(t["stage"],t["config"],t["days"]):
            raise ValueError("成本对照组不一致")
        if qualifies(s,scores[-1]) and qualifies(t,doubled[-1]):
            lab["archive"].append(dict(day=lab["day"],score=s,control=scores[-1]["ret"],
                                       stress=t,stressControl=doubled[-1]["ret"]))
