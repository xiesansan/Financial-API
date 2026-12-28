"""Read-only next-session plan from the published close, never a live quote or an account."""
from datetime import date, datetime, timedelta
from math import isfinite

from . import library, unified, pilot


def session(db, day, at):
    """The calendar often only covers today. Never assume a weekday is an open day."""
    base = date.fromisoformat(day)
    if base > at.date() or (base == at.date() and at.hour < 15):
        return None
    for n in range(1, 16):
        d = base + timedelta(days=n)
        if d.weekday() >= 5:
            continue
        trading = db.get("calendar:" + d.strftime("%Y%m%d")) if db is not None else None
        if trading is False:
            continue
        if d < at.date() or (d == at.date() and (at.hour, at.minute) >= (9, 30)):
            return None
        return dict(target=str(d) if trading is True else None,
                    confirmed=trading is True and d == at.date())


def close_range(values, day):
    if not values or values[-1][0] != day or not values[-1][1] or values[-1][1] <= 0:
        return
    mark = dict(close=values[-1][1])
    last = [v for _, v in values[-5:]]
    if len(last) == 5 and all(v and v > 0 for v in last):
        mark.update(upper=max(last), lower=min(last))
    return mark


def levels(bars, day):
    if not bars or bars[-1][0] != day:
        return
    high, low, close = bars[-1][2:5]
    mark = close_range([(b[0], b[4]) for b in bars[-5:]], day)
    if (all(isinstance(x, (float, int)) and isfinite(x) for x in (high, low, close))
            and 0 < low <= close <= high):
        mark.update(high=high, low=low)
    return mark


def preview(snapshot):
    """Read an older NAS snapshot without assuming exchange dates or account state."""
    u = snapshot.get("unified")
    if (not u or not snapshot.get("online") or u["day"] != snapshot.get("day")
            or len(u["rows"]) != snapshot["count"] or snapshot["pulse"].get("data")):
        return
    at = datetime.fromisoformat(snapshot["time"])
    window = session(None, u["day"], at)
    if not window or datetime.fromisoformat(u["at"]) > at:
        return
    active = snapshot.get("active")
    chosen = next((r for r in u["rank"] if active and r["key"] == active[0] and not r["why"]), None)
    prices = (snapshot.get("chart") or {}).get("prices", {})
    marks = {s: close_range([(d, v/100) for d, v in series[-5:]], u["day"])
             for s, series in prices.items()}
    source = snapshot.get("source")
    current = source and 0 <= (at - datetime.fromisoformat(source)).total_seconds() < 7*86400
    return describe(window, u["day"], u["market"], chosen, u["rows"], current, marks)


def plan(db, at, view, pool):
    market = view.get("market")
    if not pool or not market or view.get("pool") != pool or sorted(market["rows"]) != pool:
        return
    day = view["day"]
    window = session(db, day, at)
    if not window or datetime.fromisoformat(view["at"]) > at:
        return
    selected = pilot.reference(view)
    model = selected.get("model")
    source = db.get("focus", {}).get("time")
    current = (db.get("health", {}).get("focus", {}).get("status") == "ok" and source
               and 0 <= (at - datetime.fromisoformat(source)).total_seconds() < 7*86400)
    bars = db.get(library.CACHE, {})
    daily = bars.get("bars", {}) if bars.get("end") == day and bars.get("pool") == pool else {}
    marks = {s: levels(daily.get(s), day) for s in pool}
    result = describe(window, day, market, model, unified.resolve(selected, None, preopen=True), current, marks)
    result.update(mode="正式" if view.get("model") else "试运行" if model else "仅观察",
                  key=(model or {}).get("key"), cycle=market.get("cycle"), flows=market.get("flows"))
    for row in result["rows"]:
        info = market["rows"][row["code"]]
        row["evidence"] = [info["sector"], *info.get("themes", []), *info.get("support", [])]
    return result


def describe(window, day, market, model, inputs, current, marks):
    rows = []
    for code, info in inputs.items():
        # The minute check is deferred until the open. All other entry restrictions still apply.
        blocks = [b for b in info["blocks"] if b != "等待有效分钟行情"]
        if not market["complete"] and "环境数据不完整" not in blocks:
            blocks.append("环境数据不完整")
        if not current:
            blocks.append("自选来源待更新")
        risks = info["risks"]
        if risks:
            status, buy, hold = "风险优先", "回避", "核对可卖份额，优先复核减仓"
        elif "达标策略方向冲突" in blocks:
            status, buy, hold = "信号冲突", "暂停开仓", "等待分歧解除，不加仓"
        elif not market["limit"]:
            status, buy, hold = "市场防御", "暂停开仓", "检查仓位风险，不加仓"
        elif model and info["intent"] == "买入" and not blocks:
            status, buy, hold = "候选待确认", "等开盘量价确认，勿抢竞价", "已有仓位不重复买入"
        else:
            status, buy, hold = "观察", "等待条件改善", "观察，不加仓"
        sector = info["sector"]
        if "资金转弱" in blocks or risks:
            watch = "关注低开后能否收复前收，警惕放量走弱"
        elif "行业未领先" in blocks:
            watch = f"看{sector}能否转强，个股能否跑赢指数"
        elif "缺少资金确认" in blocks:
            watch = "观察放量后能否站稳开盘价，等待资金证据"
        else:
            watch = f"看{sector}能否延续强势，个股是否放量领先"
        mark = marks.get(code)
        if mark and "upper" in mark:
            if risks or not market["limit"] or "资金转弱" in blocks:
                watch += f"。留意能否守住近 5 次收盘低点 {mark['lower']:.2f}"
            else:
                watch += f"。留意能否站稳近 5 次收盘高点 {mark['upper']:.2f}"
        rows.append(dict(code=code, status=status, buy=buy, hold=hold, watch=watch,
                         levels=mark, intent=info["intent"] if model else None,
                         reasons=list(dict.fromkeys(risks + blocks))))
    return dict(**window, day=day, strategy=model["label"] if model else None, rows=rows)
