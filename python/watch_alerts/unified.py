"""One dated public decision frame. Never consult a broker in this module."""
from copy import deepcopy
from hashlib import sha256
from . import combined,cycle_engine as e,cycle_lab as c,daybook,drivers,evolution,focus,store

KEY="unified:v1"
JOINT="主力综合"
CYCLE="周期"
EXTERNAL="外部"


def context(base,p):
    x,env=base["context"],p["env"]
    rows={}
    complete=bool(x.get("style") and "未知" not in (x["long"],x["short"],x["mood"])
                  and len(env["values"])>=2 and sum(a["change"] is not None for a in p["data"]["etfs"])>=3)
    for s in p["pool"]:
        r,b=p["rows"][s],x["rows"][s]
        # Each recipe owns its own timing rule. The joint recipe also checks five-day momentum.
        veto=[]
        if not env["limit"]:
            veto.append("市场防御")
        if not b["sector"].get("strong"):
            veto.append("行业未领先")
        if b.get("loss") or any((b[k] or 0)<=0 for k in ("profit","revenue","pe")):
            veto.append("基本面未通过")
        if r["direction"]<=0:
            veto.append("资金转弱" if r["direction"]<0 else "缺少资金确认")
        if b.get("pe") and b["pe"]>80 and len(p["data"]["funds"][s])>=2:
            veto.append("高估值抱团")
        if r["exit"]:
            veto.append(r["exit"])
        if not b["sector"] or any(b[k] is None for k in ("profit","revenue","pe")):
            complete=False
        rows[s]=dict(sector=r["sector"],themes=r["themes"],support=r["support"],blocks=veto,
                     exit=r["exit"],scenario=r["scenario"])
    if not complete:
        for r in rows.values():
            r["blocks"].append("环境数据不完整")
    return dict(rows=rows,limit=env["limit"],complete=complete,cycle=env["cycle"],flows=env["flows"],
                pressure=env["pressure"],reasons=env["reasons"],observed=p["at"])


def templates(lab,trial,library):
    # Identities include cohort, stage and parameters. Do not reuse the original NAV or open lots.
    result={}
    def add(source,serial,accounts):
        for a in accounts:
            if a["stage"]=="等权":
                continue
            spec=dict(source=source,serial=serial,stage=a["stage"],config=list(a["config"]),rule=a.get("rule"))
            result[sha256(store.dump(spec).encode()).hexdigest()[:20]]=spec
    add(CYCLE,0,lab["accounts"])
    for pair in trial["groups"]:
        add(CYCLE,pair[0]["serial"],pair[0]["accounts"])
    for pair in library["pairs"]:
        add(EXTERNAL,0,pair[0]["accounts"])
    add(JOINT,0,[dict(stage="G",config=[JOINT,15,40,7])])
    return result


def initialize(frame,specs):
    sim=e.experiment(frame["pool"])
    control=sim["accounts"][-1]
    sim.update(day=frame["day"],history=frame["history"],prices=frame["marks"],ready=True,
               signals=frame["signals"],mapping=frame["mapping"],accounts=[])
    for key,spec in specs.items():
        a=e.new_account(spec["stage"],spec["config"])
        a.update(shared=True,uid=key,source=spec["source"],serial=spec["serial"],rule=spec["rule"],
                 drivers=spec["source"]==JOINT)
        sim["accounts"].append(a)
    sim["accounts"].append(control)
    pair=[sim,deepcopy(sim)]
    for cost,g in enumerate(pair,1):
        for a in g["accounts"]:
            e.decide(a,g["history"][:-1],g["history"][-1],g["signals"],g["mapping"],cost)
            for s in frame["missing"]:
                a["pending"].pop(s,None)
            a["observed"]=not frame["missing"] and frame["signals"]["shared"]["complete"]
    return pair


def advance(state,frame):
    if state["day"] and (frame["prev"]!=state["day"] or frame["day"]<=state["day"]):
        raise ValueError("nonconsecutive research frame")
    specs=frame["specs"]
    pairs=[]
    seen=set()
    for pair in state["pairs"]:
        for cost,g in enumerate(pair,1):
            g["accounts"]=[a for a in g["accounts"] if a.get("uid") in specs or a["stage"]=="等权"]
            seen.update(a["uid"] for a in g["accounts"][:-1])
            if len(g["accounts"])>1:
                e.step(g,frame["day"],frame["opening"],frame["close"],frame["signals"],frame["mapping"],stress=cost)
        if len(pair[0]["accounts"])>1:
            pairs.append(pair)
    added={k:v for k,v in specs.items() if k not in seen}
    if added:
        pairs.append(initialize(frame,added))
    state.update(day=frame["day"],pairs=pairs,days=state["days"]+1)
    return evaluate(state,frame)


def evaluate(state,f):
    results=[]
    choices={}
    for normal,double in state["pairs"]:
        controls=[e.summary(g["accounts"][-1]) for g in (normal,double)]
        for a,b in zip(normal["accounts"][:-1],double["accounts"][:-1],strict=True):
            if a["uid"]!=b["uid"]:
                raise ValueError("cost pair")
            x,y=e.summary(a),e.summary(b)
            score=evolution.rank(x,y)
            key,source=a["uid"],a["source"]
            why=[]
            if min(x["cleanDays"],y["cleanDays"])<180 or not (a["observed"] and b["observed"]):
                why.append("有效观察不足")
            if min(x["trades"],y["trades"])<12:
                why.append("平仓不足")
            if any((z.get("activity") or {}).get("missed") for z in (x,y)):
                why.append("半年无成交")
            if source==EXTERNAL and (a["config"][0] not in f["admitted"] or min(x["win"] or 0,y["win"] or 0)<55):
                why.append("外部规则复核未通过")
            if source==CYCLE and not a["serial"] and a["stage"] in "ABCDG":
                if a["config"][0]+" · "+e.STAGES[a["stage"]] not in f["activeHistory"]:
                    why.append("历史活跃度未通过")
            if not why and not (score>0 and all(
                    z["mode"]=="正常" and e.qualifies(z,control) for z,control in zip((x,y),controls))):
                why.append("收益、回撤或对照未通过")
            label=a["config"][0]
            if source==CYCLE:
                label+=" · "+e.STAGES.get(a["stage"],"周期切换")+" · "+str(a["serial"])+"代"
            result=dict(key=key,source=source,label=label,stage=x["stage"],days=x["days"],clean=x["cleanDays"],
                        trades=x["trades"],ret=x["ret"],stress=y["ret"],dd=x["drawdown"],win=x["win"],
                        score=score,why=why)
            results.append(result)
            if not why:
                choices[key]=dict(result,id=[key,x["stage"],[label,*a["config"][1:]]],
                                  pending=x["pending"],lots=sorted(a["lots"]))
    if state["days"]>0 and state["days"]%60==0:
        state["active"]=max(choices,key=lambda k:(choices[k]["score"],k),default=None)
    model=choices.get(state.get("active"))
    if not model:
        state["active"]=None
    # Only other qualified models can veto an entry. Positive votes never initiate an order.
    conflicts=[]
    if model:
        for s,action in model["pending"].items():
            if action=="买入" and any(v["pending"].get(s) not in (None,"买入") for v in choices.values()):
                conflicts.append(s)
    return dict(day=f["day"],pool=f["pool"],session=f["session"],days=state["days"],trials=len(results),
                generation=f["generation"],model=model,conflicts=conflicts,rank=results,
                market=f["signals"]["shared"],qualified=len(choices),at=f["at"])


def fresh(f):
    return dict(day="",days=-1,pairs=[],start=f["day"],session=f["session"],pool=f["pool"])


def check_replay(db,state,frame):
    # Rebuild from immutable inputs through the review day, never from today's holdings.
    frames=[frame]
    while frames[-1]["day"]!=state["start"]:
        prev=db.get(KEY+":frame:"+frames[-1]["prev"])
        if (not prev or prev["day"]>=frames[-1]["day"] or prev["pool"]!=frame["pool"]
                or prev["session"]!=frame["session"]):
            raise ValueError("missing replay frame")
        frames.append(prev)
    rebuilt=fresh(frames[-1])
    for item in reversed(frames):
        advance(rebuilt,item)
    if store.dump({k:v for k,v in state.items() if k!="checked"})!=store.dump(rebuilt):
        raise ValueError("historical verification failed")


def tick(db,at):
    lab=db.get(c.KEY,{})
    if not lab or not lab.get("session") or sorted(focus.watch(db))!=lab["pool"]:
        return
    day=lab["day"]
    prior=db.get(KEY,{})
    if all(prior.get(k)==lab[k] for k in ("day","session","pool")):
        return
    trial=db.get(evolution.KEY,{})
    lib=db.get("library:v1",{})
    panel=db.get("library:v1:panel",{})
    chart=db.get("cn:replay:v1",{})
    p=db.get(combined.KEY,{})
    base=db.get(drivers.KEY,{})
    log=db.get(c.KEY+":daily:"+day,{})
    raw=db.get("cn:daily:v1",{})
    if (any(v.get("day")!=day or v.get("pool")!=lab["pool"] for v in (trial,lib,panel,p,base,log))
            or any(v.get("session")!=lab["session"] for v in (trial,lib))
            or not db.get("library:v1:status",{}).get("ok")
            or p["baseAt"]!=base["at"] or chart.get("window",{}).get("end")!=day
            or sorted(chart.get("prices",{}))!=lab["pool"] or raw.get("end")!=day
            or raw["pool"]!=lab["pool"] or len(raw["series"])<2 or raw["series"][-1][0]!=day
            or sorted(p["rows"])!=lab["pool"] or sorted(base["context"]["rows"])!=lab["pool"]
            or any(log["signals"][k]!=base["context"][k] for k in ("long","short","mood"))
            or not combined.timely(db,day,at)):
        return
    shared=context(base,p)
    joint=dict(shared,order=[s for s,r in p["rows"].items() if not r["why"] and not shared["rows"][s]["blocks"]])
    joint["order"].sort(key=lambda s:(len(p["rows"][s]["support"]),p["rows"][s]["up"]-p["rows"][s]["down"],
                                      p["rows"][s]["move"],s),reverse=True)
    f=dict(day=day,at=at.isoformat(timespec="seconds"),pool=lab["pool"],session=lab["session"],
           prev=raw["series"][-2][0],generation=trial["generation"],specs=templates(lab,trial,lib),
           history=lab["history"],marks=lab["prices"],mapping=log["mapping"],opening=log["opening"],
           close=log["prices"],missing=log["missing"],signals=dict(log["signals"],shared=shared,drivers=joint),
           admitted=[r["key"] for r in panel["rows"] if r["accepted"] and r["status"] in ("入库观察","验证达标")],
           activeHistory=[r["key"] for r in chart["rows"] if e.activity.eligible(r.get("activity") or {})])
    state=db.get(KEY+":state")
    old=None
    if not state or state["day"]!=f["prev"] or state["session"]!=lab["session"] or state["pool"]!=lab["pool"]:
        old,state=state,fresh(f)
    view=advance(state,f)
    if state["days"]%60==0:
        check_replay(db,state,f)
        state["checked"]=day
    view.update(checked=state.get("checked"),start=state["start"])
    token=sha256(store.dump([f["pool"],f["session"]]).encode()).hexdigest()[:12]
    daybook.save(day,"unified-"+token,dict(frame=f,review=view),f["at"])
    with db.tx():
        if (sorted(focus.watch(db))!=lab["pool"] or db.get(c.KEY)["day"]!=day
                or db.get(c.KEY)["session"]!=lab["session"] or db.get(combined.KEY)["at"]!=p["at"]
                or db.get(KEY,{})!=prior or not combined.timely(db,day,store.now())):
            return
        if old:
            db.put(KEY+":frozen:"+old["day"]+":"+str(old["session"]),old)
        db.put(KEY+":state",state)
        db.put(KEY+":frame:"+day,f)
        db.put(KEY+":review:"+day,view)
        db.put(KEY,view)


def resolve(view,minute,*,preopen=False):
    """Public decision inputs only. A risk veto never issues a new order."""
    if not view.get("market"):
        return {}
    quotes={r["code"]:r for r in minute["rows"]} if minute else {}
    model=view.get("model")
    pending=(model or {}).get("pending",{})
    out={}
    for s,r in view["market"]["rows"].items():
        action=pending.get(s)
        flags=[]
        blocks=list(r["blocks"])
        if r["exit"]:
            flags.append(r["exit"])
        if action and action!="买入":
            flags.append("策略退出 · "+action)
        if s in view["conflicts"]:
            blocks.append("达标策略方向冲突")
        if minute and minute["phase"]=="普跌":
            flags.append("盘中普跌")
        if s in quotes and quotes[s]["group"]=="风险":
            flags.append("个股盘中转弱")
        if not view["market"]["limit"]:
            blocks.append("暂停新增仓位")
        if not preopen and (s not in quotes or minute.get("missing") or set(quotes)!=set(view["pool"])):
            blocks.append("等待有效分钟行情")
        if not model:
            blocks.append("尚无获选策略")
        elif not action:
            blocks.append("获选策略无新信号")
        conclusion=("风险复核" if flags else "信号冲突，暂停" if s in view["conflicts"] else
                    "暂停新开仓" if not view["market"]["limit"] else
                    "待开盘确认" if preopen and action=="买入" and not blocks else
                    "待账户核验" if action=="买入" and not blocks else "观察")
        out[s]=dict(result=conclusion,blocks=blocks,risks=list(dict.fromkeys(flags)),intent=action,
                    sector=r["sector"],support=r["support"],themes=r["themes"])
    return out
