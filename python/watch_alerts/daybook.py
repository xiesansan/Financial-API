"""Write-once local daily evidence for reproduction, with no broker data."""
from datetime import date
import hashlib
import json
from pathlib import Path
from . import cycle_lab,gold,macro,store

ROOT=Path("ledger/research-days")
KEY="drivers:archive:v1"


def save(day,name,payload,observed,root=ROOT):
    folder=root/date.fromisoformat(day).isoformat()
    folder.mkdir(parents=True,exist_ok=True,mode=0o700)
    target=folder/(name+".json")
    content=dict(day=day,observed=observed,source=name,data=payload)
    text=store.dump(content)
    try:
        with target.open("x",encoding="utf8") as f:
            f.write(text)
    except FileExistsError:
        # Never replace the original observation on a retry or a data revision.
        prior=json.loads(target.read_text("utf8"))
        if prior["day"]!=day or prior["source"]!=name:
            raise ValueError("archive")


def tick(db,at):
    raw=db.get("cn:daily:v1",{})
    bars=db.get(gold.KEY+":bars",[])
    view=db.get("drivers:cn:v1",{})
    if not raw or not bars:
        return
    stamp=[raw["end"],raw["pool"],bars[-1][0],db.get(macro.KEY+":stamp"),view.get("at")]
    if db.get(KEY+":stamp")==stamp:
        return
    token=hashlib.sha256(store.dump(raw["pool"]).encode()).hexdigest()[:12]
    now=at.isoformat(timespec="seconds")
    state=db.get(KEY,{})
    since=state.get(token,"")
    ohlc={}
    for code,rows in raw["bars"].items():
        for d,*b in rows:
            if d>since:
                ohlc.setdefault(d,{})[code]=b
    styles=db.get("drivers:styles:v1",{}).get("data",{})
    sessions={d:dict(openCents=o,closeCents=c,regime=info,style=styles.get(d)) for d,o,c,info,_ in raw["series"]}
    for day,rows in sorted(ohlc.items()):
        save(day,"cn-history-"+token,dict(adjust=raw["adjust"],asOf=raw["end"],ohlcv=rows,
                        indexAndStocks=sessions.get(day)),raw["at"])
    state[token]=raw["end"]
    data={}
    for group in db.get(macro.KEY+":sources",{}).values():
        for field,values in group.items():
            data.setdefault(field,{}).update(values)
    model=macro.factors(data,[r[0] for r in bars])
    frozen=db.get(macro.KEY+":frozen",{})
    for d,o,c in bars:
        if d>state.get("gold",""):
            save(d,"gold-history",dict(symbol=gold.FUND,openMills=o,closeMills=c),now)
        if d>state.get("rates","") and model[d]["signal"]!="缺数据":
            save(d,"macro-history",model[d],now)
        if d in frozen and d>=state.get("gold",""):
            save(d,"gold-forward",frozen[d],frozen[d]["observed"])
    state["gold"]=bars[-1][0]
    if model[bars[-1][0]]["signal"]!="缺数据":
        state["rates"]=bars[-1][0]
    if view.get("pool")==raw["pool"] and view["day"]==raw["end"]:
        save(view["day"],"cn-forward-"+token+"-v"+str(view.get("version",1)),view,view["at"])
    for row in db.conn.execute("SELECT value FROM state WHERE k LIKE ? ORDER BY k DESC",
                               (cycle_lab.KEY+":daily:%",)):
        log=json.loads(row[0])
        if log["day"]>state.get("observations","") and log["pool"]==raw["pool"]:
            save(log["day"],"cn-observed-"+token,log,now)
    state["observations"]=raw["end"]
    dates=sorted(d.name for d in ROOT.glob("????-??-??") if d.is_dir())
    with db.tx():
        db.put(KEY,state)
        db.put(KEY+":stamp",stamp)
        db.put(KEY+":status",dict(count=len(dates),first=dates[0],last=dates[-1],at=now))
