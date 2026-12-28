"""Immutable pre-open decisions and paired public-market outcomes, independent of execution."""
from . import cycle_lab, daybook, evolution, focus, library, preopen, stock_names, store, pulse

KEY = "sessions:v1"


def freeze(db, at):
    day = str(at.date())
    if db.get("calendar:"+at.strftime("%Y%m%d")) is not True:
        return
    key = KEY+":plan:"+day
    with db.tx():
        saved = db.get(key)
        if not saved:
            pool = sorted(focus.watch(db))
            saved = preopen.plan(db, at, evolution.published(db), pool)
            if not saved or not saved["confirmed"] or saved["target"] != day:
                return
            stamp = store.now()
            if stamp.date() != at.date() or (stamp.hour, stamp.minute) >= (9, 30):
                return
            saved.update(at=stamp.isoformat(timespec="seconds"), names=stock_names.display(db,pool))
            db.put(key, saved)
            db.put(KEY+":pending", sorted(set(db.get(KEY+":pending", [])) | {day}))
    daybook.save(day, "preopen", saved, saved["at"])


def change(value, base):
    return round((value/base-1)*100, 3)


def review(raw, day, plan, at):
    sessions = {bar[0]:bar[2] for bar in raw["series"]}
    prev = max(d for d in sessions if d < day)
    index = change(sessions[day][cycle_lab.INDEX], sessions[prev][cycle_lab.INDEX])
    valid = bool(plan and plan["day"] == prev and plan["target"] == day
                 and plan["at"][:10] == day and plan["at"][11:16] < "09:30")
    planned = {r["code"]:r for r in plan["rows"]} if valid else {}
    result = []
    for s in sorted(set(raw["pool"]) | set(planned)):
        p = planned.get(s)
        status = p["status"] if p else "无盘前记录"
        row = dict(code=s, status=status, watch=p["watch"] if p else None,
                   buy=p["buy"] if p else None, hold=p["hold"] if p else None,
                   reasons=p["reasons"] if p else [], outcome="行情不足", label=None)
        result.append(row)
        bars = {r[0]:r for r in raw["bars"].get(s, []) if r[0] in (prev, day)}
        if day not in bars or prev not in bars:
            continue
        _, op, hi, lo, close, volume = bars[day]
        base = bars[prev][4]
        if not (volume and volume > 0 and hi and lo and 0 < lo <= min(op,close)
                and max(op,close) <= hi and base > 0):
            continue
        row.update(gap=change(op,base), move=change(close,base), intraday=change(close,op),
                   low=change(lo,base), high=change(hi,base), excess=round(change(close,base)-index,3))
        if status == "候选待确认":
            row.update(label="候选", outcome="收高于开" if close>op else "收低于开" if close<op else "收开持平")
        elif status == "风险优先":
            row.update(label="风险", outcome="触及跌幅 3%" if lo<=base*.97 else "未触及跌幅 3%")
        else:
            row["outcome"] = "仅观察" if p else "仅行情"
    return dict(day=day, previous=prev, at=at.isoformat(timespec="seconds"), index=index,
                planAt=plan["at"] if valid else None, strategy=plan.get("strategy") if valid else None,
                mode=plan["mode"] if valid else "未配对", key=plan.get("key") if valid else None,
                cycle=plan["cycle"] if valid else None, rows=result, source=raw["at"])


def learn(groups, report):
    # One observation per symbol/session. Keep watch-only data out of the denominators.
    for row in report["rows"]:
        kind = row["label"]
        if not kind:
            continue
        fields = {k:report[k] for k in ("key","strategy","cycle","mode")}
        key = store.dump([*fields.values(), kind])
        group = groups.setdefault(key, dict(**fields, kind=kind, count=0, hits=0, total=0, days=0))
        if group.get("last") != report["day"]:
            group["days"] += 1
        group["count"] += 1
        group["last"] = report["day"]
        group["hits"] += row["outcome"] in ("收高于开","触及跌幅 3%")
        group["total"] = round(group["total"] + row["intraday" if kind=="候选" else "low"], 3)
        group["mean"] = round(group["total"]/group["count"], 2)


def minutes(db,day):
    """Inputs only. Future outcomes stay in the independently dated postclose record."""
    samples=[]
    gaps=[]
    for slot in (*range(570,690),*range(780,897)):
        v=db.get(pulse.KEY+":minute:"+day+":"+str(slot))
        if not v or v.get("day")!=day:
            gaps.append(f"{slot//60:02d}:{slot%60:02d}")
            continue
        samples.append(v)
    return dict(version=1,day=day,missing=gaps,samples=samples)


def settle(db, at):
    end = db.get(cycle_lab.KEY, {}).get("day")
    if not end or end > str(at.date()) or (end == str(at.date()) and at.hour*60+at.minute < 930):
        return
    pending = db.get(KEY+":pending", [])
    if db.get(KEY+":end") == end and not any(d <= end for d in pending):
        return
    raw = db.get(library.CACHE, {})
    if raw.get("end") != end or not raw.get("bars") or raw["series"][-1][0] != end:
        return
    available = {r[0] for r in raw["series"][1:]}
    for day in sorted((set(pending) | {end}) & available):
        plan = db.get(KEY+":plan:"+day)
        if plan:
            daybook.save(day, "preopen", plan, plan["at"])
        tape=minutes(db,day)
        daybook.save(day,"intraday",tape,at.isoformat(timespec="seconds"))
        key = KEY+":review:"+day
        with db.tx():
            report = db.get(key)
            if not report:
                report = review(raw,day,plan,at)
                report.update(minutes=len(tape["samples"]),gaps=len(tape["missing"]))
                if report["key"]:
                    times=db.get("pulse:v1:strategy:"+day+":"+report["key"])
                    for r in report["rows"]:
                        if r["label"]=="候选":
                            r["confirmedAt"]=times.get(r["code"],"未确认") if times is not None else "未采样"
                report["names"] = {**stock_names.display(db,raw["pool"]), **(plan or {}).get("names",{})}
                groups = db.get(KEY+":groups", {})
                learn(groups,report)
                db.put(KEY+":groups",groups)
                db.put(key,report)
                db.put(KEY+":dates",sorted(set(db.get(KEY+":dates",[])) | {day})[-10:])
        daybook.save(day, "postclose", report, report["at"])
        with db.tx():
            db.put(KEY+":pending",[d for d in db.get(KEY+":pending",[]) if d != day])
            if day == end:
                db.put(KEY+":end",day)


def tick(db, at):
    if 525 <= at.hour*60+at.minute < 570:
        freeze(db,at)
    settle(db,at)


def panel(db):
    groups = db.get(KEY+":groups", {})
    return dict(reports=[db.get(KEY+":review:"+d) for d in reversed(db.get(KEY+":dates", []))],
                groups=sorted(groups.values(),key=lambda g:g["last"],reverse=True)[:20],
                ok=db.get(KEY+":job",{}).get("ok"))
