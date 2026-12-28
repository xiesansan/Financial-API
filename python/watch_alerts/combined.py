"""Forward-only joint model. Evidence observed after the next open cannot generate orders."""
from datetime import date,timedelta
from hashlib import sha256
from . import cycle_lab as c,cycle_engine as engine,daybook,drivers,focus,macro,players,store

KEY=players.KEY


def environment(x,data,values):
    reasons=[]
    pressure=[]
    for k,label,cut in (("short","美债两年期上行",.15),("cny","人民币走弱",1),("usd","美元走强",1)):
        if k in values and values[k]["delta"]>=cut:
            pressure.append(label)
    changes=[v["change"] for v in data["etfs"] if v["change"] is not None]
    expanding=sum(v>=.2 for v in changes)
    shrinking=sum(v<=-.2 for v in changes)
    flows=("多只宽基扩份" if expanding>=3 else "多只宽基缩份" if shrinking>=3 else
           "宽基变化不一致或幅度小" if len(changes)>=3 else "宽基份额不足")
    cap=x["limit"]
    if not cap:
        reasons.append("周期、情绪或市场活跃度触发防御")
    if x["mood"]=="未知":
        cap=0
        reasons.append("情绪缺测")
    if len(pressure)>=2 or shrinking>=3:
        cap=min(cap,15)
        reasons.append("外部压力或宽基缩份，限制新风险")
    if len(pressure)>=2 and shrinking>=3:
        cap=0
        reasons.append("内外同时承压")
    if len(values)<2 or len(changes)<3:
        cap=min(cap,15)
        reasons.append("外部或份额样本不足，限制仓位")
    style=x.get("style") or {}
    hypothesis=("逆势配置或再平衡，需看份额能否持续" if expanding>=3 and style.get("large",0)<0
                else "可能顺势配置，也可能是套利申购" if expanding>=3 else
                "可能降低风险，也可能是套利赎回" if shrinking>=3 else "方向未确认")
    return dict(limit=cap,reasons=reasons,values=values,flows=flows,pressure=pressure,hypothesis=hypothesis,
                cycle=" / ".join([x["long"],x["short"],x["mood"]]),up=expanding,down=shrinking)


def signals(x,data,env,hist):
    rows={}
    order=[]
    complete=True
    for s,r in x["rows"].items():
        sec=r.get("sector") or {}
        org=r.get("org")
        fund=data["funds"][s]
        up=sum((v["delta"] or 0)>=.2 for v in fund)
        down=sum((v["delta"] or 0)<=-.2 for v in fund)
        links=[]
        for etf in data["etfs"]:
            w=etf["stocks"].get(s,{}).get("weight")
            if w:
                links.append(dict(name=etf["name"],period=etf["period"],weight=w,change=etf["change"],
                                  owners=[[a["group"],round(w*a["rate"]/100,4)] for a in etf["groups"]]))
        linked=any(s in v.get("latest",{}) and (v["change"] or 0)>=.2 for v in data["etfs"])
        industry=sec.get("strong")
        themes=r["themes"]
        positive=[]
        negative=[]
        if up>down:
            positive.append("样本基金权重偏升")
        if down>up:
            negative.append("样本基金权重偏降")
        if org:
            (positive if org>0 else negative).append("机构席位净买" if org>0 else "机构席位净卖")
        if linked and env["up"]>=3:
            positive.append("关联宽基同步扩份")
        if industry:
            positive.append("强行业")
        if themes:
            positive.append("题材共振")
        quality=not r.get("loss") and all((r.get(k) or 0)>0 for k in ("profit","revenue","pe"))
        confirm=(org or 0)>0 or up>down or (linked and env["up"]>=3 and bool(themes))
        reasons=[]
        if not env["limit"]:
            reasons.append("市场防御")
        if not industry:
            reasons.append("行业未领先" if sec else "行业未知")
        if not quality:
            reasons.append("盈利、营收或估值未通过")
        if not confirm:
            reasons.append("缺少同向资金证据")
        if (r.get("pe") or 0)>80 and len(fund)>=2:
            reasons.append("估值与抱团风险")
        if negative:
            reasons+=negative
        if not (sec and all(r.get(k) is not None for k in ("profit","revenue","pe")) and
                (org is not None or any(v["delta"] is not None for v in fund) or linked)):
            complete=False
        exit_reason=r["exit"]
        if (org or 0)<0 and (down>up or env["down"]>=3):
            exit_reason=exit_reason or "机构净卖且配置转弱"
        if exit_reason:
            reasons.append(exit_reason)
        move=hist[-1][s]/hist[-6][s]-1
        if not 0<move<.15:
            reasons.append("五日涨幅不在 0 至 15% 之间")
        if not reasons:
            order.append((len(positive),up-down,move,s))
        scenario=("可能减配，需后续披露验证" if negative else
                  "可能沿行业集中配置，留意拥挤" if confirm and industry else
                  "可能短期交易，持续性待验" if confirm else "动机不明")
        rows[s]=dict(exit=exit_reason,why=reasons,support=positive,scenario=scenario,
                     up=up,down=down,links=links,sector=sec.get("name","行业未知"),themes=themes,
                     move=round(move*100,2),org=org,direction=-1 if negative else int(confirm))
    return dict(order=[v[-1] for v in sorted(order,reverse=True)],rows=rows,limit=env["limit"],complete=complete)


def verify(state,log,rows):
    # Five sessions from next open. No assumption that a suspension could be traded.
    scores=state.setdefault("scores",{})
    queue=[]
    for item in state.get("queue",[]):
        s=item["symbol"]
        if s not in log["opening"] or s not in log["prices"]:
            continue
        item.setdefault("open",log["opening"][s])
        item["age"]+=1
        if item["age"]<5:
            queue.append(item)
            continue
        ret=100*(log["prices"][s]/item["open"]-1)
        a=scores.setdefault(item["scenario"],dict(n=0,correct=0,total=0))
        a["n"]+=1
        a["correct"]+=int(ret*item["direction"]>0)
        a["total"]=round(a["total"]+ret,5)
    for s,r in rows.items():
        if r["direction"] and s not in log["missing"] and not any(t["symbol"]==s for t in queue):
            queue.append(dict(symbol=s,age=0,direction=r["direction"],scenario=r["scenario"]))
    state["queue"]=queue


def advance(state,lab,log,ctx,env,at):
    day=lab["day"]
    state,events=drivers.advance(state,lab,log,ctx)
    sim=state["pair"][0]["accounts"][1]
    tape=state.get("tape",[])
    prior=state.get("tickets",{})
    for s,why,n,price,pnl in events[0].get("G 多因子",[]):
        if n and price:
            tape.append([day,s,why,n,price,pnl,prior.pop(s)])
    tickets={}
    for s,r in ctx["rows"].items():
        pending=sim["pending"].get(s)
        action=("拟买" if pending=="买入" else "拟卖 · "+pending if pending else
                "持有" if s in sim["lots"] else "观察")
        if s in log["missing"]:
            r["why"].append("行情缺失")
        elif action=="观察" and not r["why"]:
            r["why"].append("组合容量、冷静期或指数风控限制")
        r["action"]=action
        if pending:
            text=" · ".join([day,action,env["cycle"],env["flows"],"、".join(env["pressure"]) or "外压未确认",
                            r["sector"],"、".join(r["themes"]) or "无题材确认",r["scenario"],
                            "、".join(r["support"]+r["why"]+env["reasons"]),f"五日 {r['move']}%",at])
            tickets[s]=prior.get(s,text) if pending!="买入" else text
    prices=state.setdefault("marks",{s:[] for s in lab["pool"]})
    for s in prices:
        if s in log["prices"]:
            prices[s]=(prices[s]+[[day,log["prices"][s]]])[-500:]
    state.update(tickets=tickets,tape=tape[-300:])
    verify(state,log,ctx["rows"])
    return state,dict(day=day,at=at,pool=lab["pool"],start=state["start"],env=env,rows=ctx["rows"],
                      prices=prices,fills=state["tape"],scores=state["scores"],events=events[0].get("G 多因子",[]),
                      accounts=[[engine.summary(a) for a in v["accounts"]] for v in state["pair"]])


def timely(db,day,now):
    nxt=date.fromisoformat(day)+timedelta(days=1)
    while nxt.weekday()>4 or db.get("calendar:"+nxt.strftime("%Y%m%d")) is False:
        nxt+=timedelta(days=1)
    return now.date()<nxt or (now.date()==nxt and (now.hour,now.minute)<(9,30))


def tick(db,at):
    lab=db.get(c.KEY,{})
    if not lab or sorted(focus.watch(db))!=lab["pool"]:
        return
    pool,day=lab["pool"],lab["day"]
    stamp=[pool,day,lab["session"],2]
    if db.get(KEY+":stamp")==stamp:
        v=db.get(KEY)
    else:
        base=db.get(drivers.KEY,{})
        log=db.get(c.KEY+":daily:"+day)
        raw=db.get("cn:daily:v1",{})
        if (base.get("pool")!=pool or base.get("day")!=day or raw.get("pool")!=pool or
            raw.get("end")!=day or not log or log["pool"]!=pool or len(raw["series"])<7
            or raw["series"][-1][0]!=day or not timely(db,day,at)):
            return
        x=base["context"]
        data=players.collect(db,at,raw,x)
        m=db.get(macro.KEY,{})
        values={k:v for k,v in m.get("current",{}).get("values",{}).items()
                if k in ("short","cny","usd") and m.get("day")==day and v["date"]<=day}
        env=environment(x,data,values)
        ctx=signals(x,data,env,lab["history"])
        state=db.get(KEY+":accounts",{})
        old=None
        if state and (state["day"]!=raw["series"][-2][0] or state["session"]!=lab["session"] or state["pool"]!=pool):
            old,state=state,{}
        now=store.now()
        if not timely(db,day,now):
            return
        state,v=advance(state,lab,log,ctx,env,now.isoformat(timespec="seconds"))
        v.update(data=data,baseAt=base["at"])
        with db.tx():
            if sorted(focus.watch(db))!=pool or db.get(KEY+":stamp")==stamp or db.get(c.KEY).get("day")!=day:
                return
            if old:
                db.put(KEY+":frozen:"+old["day"]+":"+str(old["session"]),old)
            db.put(KEY+":accounts",state)
            db.put(KEY,v)
            db.put(KEY+":stamp",stamp)
    if db.get(KEY+":saved")!=stamp:
        token=sha256(store.dump(stamp).encode()).hexdigest()[:12]
        daybook.save(day,"players-v1-"+token,dict(v,prices={s:a[-1:] for s,a in v["prices"].items()},
                     fills=[f for f in v["fills"] if f[0]==day]),v["at"])
        with db.tx():
            db.put(KEY+":saved",stamp)
