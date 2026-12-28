"""One provisional research reference. Only the official release may drive live actions."""
from . import activity


def select(db, view):
    if view.get("model") or view.get("qualified") or not view.get("market", {}).get("complete"):
        return
    chart = db.get("cn:replay:v1", {})
    if (chart.get("window", {}).get("end") != view["day"]
            or sorted(chart.get("prices", {})) != view["pool"]
            or not db.get("library:v1:status", {}).get("ok")):
        return
    # Only original cycle recipes have a one-to-one historical counterpart here.
    ranks = {r["label"]:r for r in view["rank"] if r["source"] == "周期"}
    candidates = []
    for row in chart["rows"]:
        rank = ranks.get(row["key"]+" · 0代")
        if not rank or not row.get("eligible") or not activity.eligible(row.get("activity") or {}):
            continue
        early, late = row["early"], row["late"]
        if (any(x["halted"] or x["trades"] < 12 or x["ret"] <= 0 or x["drawdown"] > 12
                or (x["cover"] or 0) < 95 for x in (early, late))
                or late["withoutBest"] <= 0 or late["ret"] <= late["shadow"]
                or row["stress"] <= 0 or rank["dd"] > 12 or rank["stress"] < -5
                or "半年无成交" in rank["why"]):
            continue
        score = min(late["ret"], row["stress"]) - late["drawdown"]
        if score > 0:
            candidates.append((score, rank["key"], row))
    if not candidates:
        return
    state = db.get("unified:v1:state", {})
    if any(state.get(k) != view[k] for k in ("day", "pool", "session")):
        return
    for _, uid, row in sorted(candidates, reverse=True):
        pair = [a for group in state["pairs"] for sim in group
                for a in sim["accounts"] if a.get("uid") == uid]
        if len(pair) != 2 or any(a["mode"] != "正常" or not a.get("observed") for a in pair):
            continue
        late = row["late"]
        pending = {s:action for s,action in pair[0]["pending"].items()
                   if s in view["pool"] and (action != "买入" or pair[1]["pending"].get(s) == action)}
        return dict(key=uid, label=row["key"], pending=pending, start=chart["window"]["split"],
                    ret=late["ret"], stress=row["stress"], dd=late["drawdown"],
                    win=late["win"], trades=late["trades"])


def reference(view):
    if not view.get("model") and view.get("pilot"):
        return dict(view, model=view["pilot"])
    return view
