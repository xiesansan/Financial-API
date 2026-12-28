"""Read-only production advice. No order interface or access to training returns."""
from datetime import datetime,timedelta
import os
import threading

from . import broker,focus,market,network,evolution
from .store import now,SH

KEY="advice:v1"


def previous(db,at):
    for n in range(1,16):
        d=at.date()-timedelta(days=n)
        if d.weekday()>=5:
            continue
        flag=db.get("calendar:"+d.strftime("%Y%m%d"))
        if flag is True:
            return str(d)
        if flag is None:
            break


def holdings(db,at):
    live=broker.view(db,at)
    if live["status"] in broker.VERIFIED:
        names={r["symbol"]:r for r in live["positions"] if r.get("symbol")}
        return names,live["asof"],live["status"]=="ok" and len(names)==len(live["positions"])
    base=db.get("research:basis",{})
    return {s:dict(name=n) for s,n in base.get("names",{}).items()},base.get("time"),False


def prices(db,at,pool):
    result={}
    for i in range(0,len(pool),10):
        chunk=pool[i:i+10]
        try:
            r=network.fetch(db,at,"a-share/prices/snapshot",dict(thscodes=",".join(chunk)))
            stamp=r["timestamp"]
            if not 0<=at.timestamp()-stamp/1000+15<165 or market.day(stamp)!=at.date():
                continue
            for x in r["item"]:
                s=x["thscode"]
                if s in chunk:
                    q=market.quote_values(x,stamp)
                    if q and q["prev"]>0:
                        result[s]=q
        except Exception:
            continue
    return result


def assess(s,holding,q,rule,model,blocked,held_ok):
    risks=[]
    price=change=None
    held=holding is not None
    if q:
        price=q["price"]/100
        change=round(100*(price/q["prev"]-1),2)
        if rule.get("risk") and q["price"]<=rule["risk"]:
            risks.append("触及风险线")
        if change<=-3:
            risks.append("当日跌幅达 3%")
        if held and held_ok and float(holding.get("cost") or 0)>0 and price<=float(holding["cost"])*.93:
            risks.append("低于成本至少 7%")
    pending=(model or {}).get("pending",{}).get(s)
    if held and pending and pending!="买入":
        risks.append("策略退出 · "+pending)
    if not q:
        action="等待有效报价"
    elif held and not held_ok:
        action="先核实持仓"
    elif risks:
        action="复核减仓，暂停加仓" if held else "回避"
    elif held:
        action="持有观察，暂不加仓"
    elif blocked:
        action="等待条件确认"
    elif pending=="买入":
        action="买入候选，核对开盘偏差"
    else:
        action="观察"
    return dict(symbol=s,name=(holding or {}).get("name") or rule.get("name") or "",
                price=price,change=change,risks=risks,action=action)


def build(db,at,quotes):
    from . import pulse,unified
    src=db.get("focus",{})
    pool=sorted(focus.watch(db))
    watch=db.get("watch",{})
    names,asof,verified=holdings(db,at)
    sign=evolution.published(db)
    issues=[]
    if not verified:
        issues.append("持仓或资产未实时核验")
    if db.get("health",{}).get("focus",{}).get("status")!="ok" or not src or not (
            0<=(at-datetime.fromisoformat(src["time"])).total_seconds()<7*86400):
        issues.append("自选来源待更新")
    if pool!=sign.get("pool") or not sign.get("day") or sign["day"]!=previous(db,at):
        issues.append("缺少上一交易日策略")
        sign={}
    model=sign.get("model")
    if not model:
        issues.append("暂无通过验证的策略")
    account=db.get(broker.KEY,{})
    if verified and account.get("signals"):
        issues.append("账户风险规则触发")
    if verified and float(account.get("cash") or 0)<=0:
        issues.append("可用资金不足")
    symbols=sorted(set(pool)|set(names))
    fresh={s:q for s,q in quotes.items() if 0<=at.timestamp()-q["trade"]<180}
    if set(symbols)-fresh.keys():
        issues.append("报价不完整")
    minute=pulse.panel(db,at,pool)["data"]
    inputs=unified.resolve(sign,minute)
    from . import pilot
    reference=unified.resolve(pilot.reference(sign),minute) if sign.get("pilot") else {}
    use_shared=bool(sign.get("market") or db.get("unified:v1"))
    rows=[]
    for s in symbols:
        row=assess(s,names.get(s),fresh.get(s),watch.get(s,{}),model,bool(issues),verified)
        public=inputs.get(s)
        row["evidence"]=[]
        if s in reference:
            trial=reference[s]
            intent=trial["intent"]
            label="暂无信号"
            if trial["risks"]:
                label="优先复核风险"
            elif intent=="买入":
                blocked=(trial["blocks"] or any(x!="暂无通过验证的策略" for x in issues)
                         or row["risks"] or s in names or row["price"] is None
                         or abs(row["change"])>=3 or row["price"]*100+10>float(account.get("cash") or 0))
                label="条件未齐，观察" if blocked else "仅模拟跟踪"
            row["evidence"].append("试运行 · "+label)
        if public:
            row["evidence"]+=[sign["day"],sign["market"]["cycle"],sign["market"]["flows"],public["sector"],
                             *public["themes"],*public["support"],*public["blocks"],*public["risks"]]
            if public["risks"] and s in fresh and (not names.get(s) or verified):
                row["action"]="复核减仓，暂停加仓" if s in names else "回避"
            elif public["blocks"] and row["action"].startswith("买入"):
                row["action"]="等待条件确认"
        elif s not in pool:
            row["evidence"]=["仅持仓风险检查，未纳入自选模拟"]
        elif use_shared:
            row["evidence"]=["统一证据未对齐"]
            if row["action"].startswith("买入"):
                row["action"]="等待条件确认"
        if row["action"].startswith("买入") and (row["price"]*100+10>float(account["cash"])
                or abs(row["change"])>=3):
            row["action"]="资金或开盘偏差待核实"
        if s not in pool and row["action"].startswith("买入"):
            row["action"]="观察"
        row.update(watched=s in pool,held=s in names)
        rows.append(row)
    return dict(time=at.isoformat(timespec="seconds"),asof=asof,verified=verified,issues=issues,
                model=model,source=src,rows=rows)


def tick(db,at):
    if not market.trading(at):
        return
    with db.tx():
        if db.get("calendar:"+at.strftime("%Y%m%d")) is not True:
            return
        pool=sorted(set(focus.watch(db))|set(holdings(db,at)[0]))
    q=prices(db,at,pool)
    at=now()
    if not market.trading(at):
        return
    with db.tx():
        for s,v in q.items():
            if s in focus.watch(db):
                old=db.get("trial:q:"+s,{})
                if old.get("volume")!=v["volume"] or old.get("amount")!=v["amount"]:
                    db.put("trial:q:"+s,v)
        report=build(db,at,q)
        day=at.strftime("%Y%m%d")
        key=KEY+":"+day
        db.put(KEY,report)
        db.put(key,report)
        tags={r["symbol"]+x for r in report["rows"] for x in r["risks"]}
        if not report["verified"]:
            tags.add("unverified")
        if any(r["action"].startswith("买入") for r in report["rows"]):
            tags.add("candidate")
        notified=db.get(key+":sent")
        if notified is None or tags-set(notified):
            msg="今日监控已更新"
            if any(r["risks"] for r in report["rows"]):
                msg="检测到风险信号"
            elif report["issues"]:
                msg="监控已更新，部分条件待核实"
            broker.notify(db,broker.load() or {},msg+"，请在 NAS 查看。")
            db.put(key+":sent",sorted(tags|set(notified or [])))
        db.health("advice","ok" if len(q)==len(pool) else "行情部分缺失")


def panel(db,at):
    if not focus.SOURCE.is_file():
        return
    saved=db.get(KEY)
    if (not saved or not market.trading(at) or saved["source"]!=db.get("focus",{})
            or saved["verified"]!=holdings(db,at)[2]
            or not 0<=(at-datetime.fromisoformat(saved["time"])).total_seconds()<60):
        saved=build(db,at,{})
    latest=db.get(KEY)
    history=latest if latest and latest["time"]!=saved["time"] else None
    signal=evolution.published(db)
    return dict(report=saved,history=history,signal=signal if signal.get("pool")==sorted(focus.watch(db)) else {},
                health=db.get("health",{}).get("advice",{}).get("status"))


def start(db,stop):
    if not focus.SOURCE.is_file() or os.getenv("WATCH_LIVE")!="1":
        return
    def run():
        while not stop.is_set():
            for name,job in (("focus",lambda:focus.sync(db)),("advice",lambda:tick(db,now())),
                             ("evolution",lambda:evolution.tick(db))):
                try:
                    job()
                except Exception as exc:
                    with db.tx():
                        db.health(name,"暂停 · "+type(exc).__name__)
            stop.wait(60)
    threading.Thread(target=run,name="advice",daemon=True).start()
