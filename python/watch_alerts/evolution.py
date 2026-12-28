"""Forward-only cohorts. The production reader receives a dated signal snapshot."""
from copy import deepcopy
import os
from . import cycle_engine as e,cycle_lab,focus

KEY="trials:v1"
SIGNAL="approved:v1"


def published(db):
    """Expose only current forward-qualified releases, never a historical ranking."""
    lab=db.get(cycle_lab.KEY,{})
    current=db.get("unified:v1")
    if current or (lab.get("session") and "stress" in lab) or os.getenv("WATCH_LIVE")=="1":
        if (not current or any(current[k]!=lab.get(k) for k in ("day","pool","session"))
                or current["pool"]!=sorted(focus.watch(db))
                or db.get("unified:v1:job",{}).get("ok") is False):
            return {}
        from . import pilot
        candidate = pilot.select(db, current)
        return dict(current, pilot=candidate) if candidate else current
    # Offline compatibility with legacy ledgers lacking a dual-cost session.
    base=db.get(SIGNAL,{})
    other=db.get("library:v1:panel",{})
    status=db.get("library:v1:status",{})
    champion=base.get("model")
    if champion and champion.get("id") and champion["id"][0]==0:
        _,stage,config=champion["id"]
        chart=db.get("cn:replay:v1") or {}
        if stage in "ABCDG":
            key=config[0]+" · "+e.STAGES[stage]
            check=next((r.get("activity") for r in chart.get("rows",[]) if r["key"]==key),None)
            if (chart.get("window",{}).get("end")!=base.get("day")
                    or sorted(chart.get("prices",{}))!=base.get("pool")
                    or not check or not e.activity.eligible(check)):
                base=dict(base,model=None)
                champion=None
    candidate=other.get("model")
    if (status.get("ok") and candidate and other.get("day")==base.get("day")
            and other["pool"]==base.get("pool")
            and (not champion or candidate["score"]>champion["score"])):
        return dict(base,model=candidate)
    return base


def spawn(lab,parent,serial):
    # Neighbours of the strongest observed recipe. Change one parameter at a time.
    style,n,_,stop=parent
    horizon=max(2,min(18,n+(2 if serial%2 else -2)))
    width=max(2,min(10,stop+(1 if serial%2 else -1)))
    recipes=[[style,horizon,20,stop],[style,n,20,width]]
    a=e.experiment(lab["pool"])
    a.update(history=deepcopy(lab["history"]),prices=dict(lab["prices"]))
    a["serial"]=serial
    a["accounts"]=[e.new_account(s,c) for c in recipes for s in "BGH"]+[a["accounts"][-1]]
    return [a,deepcopy(a)]


def rank(x,y):
    return min(p["ret"]-p["drawdown"] for p in (x,y))


def select(pairs,day):
    candidates=[]
    parents=[]
    for normal,double in pairs:
        if normal["day"]!=day or double["day"]!=day:
            continue
        controls=[e.summary(v["accounts"][-1]) for v in (normal,double)]
        for a,b in zip(normal["accounts"][:-1],double["accounts"][:-1],strict=True):
            x,y=e.summary(a),e.summary(b)
            if a["config"]!=b["config"] or x["stage"]!=y["stage"]:
                raise ValueError("对照不一致")
            score=rank(x,y)
            if (a["stage"]!="I" and min(x["trades"],y["trades"])>=5
                    and not any((v.get("activity") or {}).get("missed") for v in (x,y))):
                parents.append((score,a["config"]))
            if not all(e.qualifies(s,c) and s["mode"]=="正常" and s["trades"]>=12
                       and score>0 for s,c in zip([x,y],controls)):
                continue
            if any(not v.get("observed") or v["days"]<180 for v in (a,b)):
                continue
            # Promote only on a completed window. Keep the candidate's identity stable.
            candidates.append(dict(id=[normal.get("serial",0),x["stage"],x["config"]],score=score,
                pending=x["pending"],lots=sorted(a["lots"]),days=x["days"],
                ret=x["ret"],stress=y["ret"],dd=x["drawdown"],trades=x["trades"]))
    parent=max(parents,key=lambda t:t[0])[1] if parents else e.CONFIGS[0]
    return candidates,parent


def evaluate(db,lab):
    day,pool=lab["day"],lab["pool"]
    state=db.get(KEY,{})
    if state.get("day")==day and state.get("pool")==pool:
        return
    audit=db.get(cycle_lab.KEY+":daily:"+day)
    if not audit or audit["pool"]!=pool or sorted(focus.watch(db))!=pool:
        return
    if not state or state.get("pool")!=pool or state.get("session")!=lab.get("session"):
        state=dict(pool=pool,session=lab.get("session"),generation=0,groups=[],days=0)
    if lab["accounts"][0]["days"]!=state["days"] and state.get("day"):
        # Do not join separate runs after a missed day.
        state.update(groups=[],days=0,active=None)
    state["groups"]=[g for g in state["groups"] if g[0]["accounts"][0]["days"]<360]
    for g in state["groups"]:
        for cost,a in enumerate(g,1):
            e.step(a,day,audit["opening"],audit["prices"],lab["signals"],lab["mapping"],stress=cost)
    choices,parent=select([[lab,lab["stress"]]]+state["groups"],day)
    age=lab["accounts"][0]["days"]
    if age%60==0:
        best=max(choices,key=lambda c:c["score"],default=None)
        state["active"]=best["id"] if best else None
        state["generation"]+=1
        if not any(c["trades"]>=5 for c in lab["accounts"]):
            parent=e.CONFIGS[(state["generation"]-1)%3]
        state["groups"].append(spawn(lab,parent,state["generation"]))
    active=next((c for c in choices if c["id"]==state.get("active")),None)
    if not active:
        state["active"]=None
    signal=dict(day=day,pool=pool,model=active,days=age,generation=state["generation"],
                trials=len(lab["accounts"])-1+6*len(state["groups"]),
                long=lab["signals"]["long"],short=lab["signals"]["short"])
    state.update(day=day,days=age+1)
    db.put(KEY,state)
    db.put(SIGNAL,signal)
    db.put(SIGNAL+":"+day,signal)


def tick(db):
    with db.tx():
        lab=db.get(cycle_lab.KEY)
        if lab:
            evaluate(db,lab)
