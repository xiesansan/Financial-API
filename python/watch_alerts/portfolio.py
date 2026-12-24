"""Amounts in cents, shares as integers, percentages in basis points."""
import copy
import csv
import io
import re
import secrets
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from .store import dump, now


def check(condition, message):
    if not condition:
        raise ValueError(message)


def code(value):
    s = str(value).upper()
    check(re.fullmatch(r"(?:6\d{5}\.SH|[03]\d{5}\.SZ)", s), "请使用完整沪深 A 股代码")
    return s


def cents(value, minimum=0, maximum=10**14):
    try:
        amount = Decimal(str(value))
        check(amount.is_finite() and 0 <= amount <= maximum, "数值超出范围")
        n = amount * 100
        check(n == n.to_integral_value() and minimum <= n <= maximum, "数值范围错误或超过两位小数")
        return int(n)
    except InvalidOperation:
        raise ValueError("无效金额或比例") from None


def quantity(value):
    check(type(value) is int and 0 < value <= 10**10, "股数应为正整数")
    return value


def money(n):
    return f"{Decimal(n) / 100:.2f}"


def account(db):
    return db.get("account", {"version": 0, "positions": {}, "cash": 0, "realized": 0})


def csv_positions(text):
    check(isinstance(text, str), "CSV 应为文本")
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    check(reader.fieldnames == ["symbol", "shares", "cost"], "CSV 表头须为 symbol,shares,cost")
    rows = []
    for row in reader:
        check(None not in row and row["shares"] and row["shares"].isdigit(), "CSV 行格式错误")
        rows.append({"symbol": row["symbol"], "shares": int(row["shares"]), "cost": row["cost"] or None})
    check(rows, "CSV 中没有持仓")
    return rows


def symbols(db):
    return sorted(set(db.get("watch", {})) | set(account(db)["positions"]))


def set_watch(db, req):
    s = code(req.get("symbol"))
    watch = db.get("watch", {})
    if req.get("remove") is True:
        watch.pop(s, None)
    else:
        old = watch.get(s, {})
        item = {**old}
        for field in ("name", "sector"):
            if field in req:
                v = req[field]
                check(isinstance(v, str) and 0 < len(v.strip()) <= 40, "名称或行业格式错误")
                item[field] = v.strip()
        if "keywords" in req:
            words = req["keywords"]
            check(isinstance(words, list) and len(words) <= 20 and all(
                isinstance(w, str) and 2 <= len(w.strip()) <= 40 for w in words), "关键词格式错误")
            item["keywords"] = [w.strip() for w in words]
        for field in ("risk", "target"):
            if field in req:
                item[field] = cents(req[field], 1) if req[field] is not None else None
        if item.get("risk") and item.get("target"):
            check(item["risk"] < item["target"], "风险线须低于观察价")
        watch[s] = item
    if watch.get(s) != db.get("watch", {}).get(s):
        db.put("signal:" + s, {})
    db.put("watch", watch)
    return watch


def set_limits(db, req):
    limits = {k: cents(req.get(k), 0, 10000) for k in ("stock_pct", "sector_pct", "cash_pct")}
    limits["max_add"] = cents(req.get("max_add"), 1)
    db.put("limits", limits)
    db.put("violations", [])
    return limits


def apply_entry(before, req):
    a = copy.deepcopy(before)
    kind = req.get("kind")
    if kind == "snapshot":
        positions = req.get("positions")
        if "csv" in req:
            check(positions is None, "CSV 和持仓数组只能选一种")
            positions = csv_positions(req["csv"])
        check(isinstance(positions, list), "须提供完整持仓数组")
        check(req.get("complete") is True, "只接受已核对的完整现金账户快照")
        new = {}
        for row in positions:
            check(isinstance(row, dict), "持仓行格式错误")
            s = code(row.get("symbol"))
            check(s not in new, "快照代码重复")
            qty = quantity(row.get("shares"))
            new[s] = {"shares": qty, "basis": cents(row["cost"]) * qty
                      if row.get("cost") is not None else None}
        missing = set(a["positions"]) - set(new)
        check(not missing or req.get("allow_closed") is True,
              "缺少原持仓，请核实清仓后设置 allow_closed=true")
        a.update(positions=new, cash=cents(req.get("cash")), realized=0, reconciled=now().isoformat())
    else:
        check(a["version"], "请先录入完整账户快照")
        if kind == "reconcile":
            check(req.get("verified") is True, "请先核对实际持仓及可用现金")
            a["reconciled"] = now().isoformat()
        elif kind in ("deposit", "withdraw"):
            a["cash"] += cents(req.get("amount"), 1) * (1 if kind == "deposit" else -1)
        else:
            check(kind in ("buy", "sell"), "不支持的流水类型")
            s = code(req.get("symbol"))
            p = a["positions"].setdefault(s, {"shares": 0, "basis": 0})
            if req.get("name"):
                name = req["name"]
                check(isinstance(name, str) and 0 < len(name.strip()) <= 40, "股票名称格式错误")
                p["name"] = name.strip()
            qty = quantity(req.get("shares"))
            total = cents(req.get("price"), 1) * qty
            fee = cents(req.get("fee", 0))
            if kind == "buy":
                a["cash"] -= total + fee
                p["shares"] += qty
                if p["basis"] is not None:
                    p["basis"] += total + fee
            else:
                check(p["shares"] >= qty, "卖出超过已记录持股")
                a["cash"] += total - fee
                if p["basis"] is None:
                    a["realized"] = None
                else:
                    basis = int((Decimal(p["basis"]) * qty / p["shares"]).quantize(
                        Decimal(1), rounding=ROUND_HALF_UP))
                    p["basis"] -= basis
                    if a["realized"] is not None:
                        a["realized"] += total - fee - basis
                p["shares"] -= qty
                if not p["shares"]:
                    a["positions"].pop(s)
    check(a["cash"] >= 0, "可用现金不足")
    a["version"] += 1
    return a


def review(db, a=None, at=None, focus=None):
    a = account(db) if a is None else a
    at = at or now()
    watch, limits = db.get("watch", {}), db.get("limits")
    values, sectors, stale, rows = {}, {}, [], {}
    for s, p in a["positions"].items():
        q = db.get("quote:" + s, {})
        sector = watch.get(s, {}).get("sector")
        row = rows[s] = {**p, "sector": sector, "quote": q,
                         "average_cost_yuan": (f"{Decimal(p['basis']) / (p['shares'] * 100):.4f}"
                                               if p["basis"] is not None else None)}
        if not q or not 0 <= at.timestamp() - q["trade"] <= 180:
            stale.append(s)
        if q:
            value = q["price"] * p["shares"]
            row["value"] = values[s] = value
            row["profit"] = value - p["basis"] if p["basis"] is not None else None
            sectors[sector] = sectors.get(sector, 0) + value
    result = {**a, "positions": rows, "stale": stale, "violations": [], "limits": limits}
    if not a["version"] or len(values) != len(rows):
        result["advice"] = "请先核对完整持仓和行情，暂不估算新增空间"
        return result
    nav = result["nav"] = a["cash"] + sum(values.values())
    if not nav:
        result["advice"] = "净值为零，请核对资金"
        return result
    for s, v in values.items():
        rows[s]["weight_pct"] = round(v * 100 / nav, 2)
    result["sector_pct"] = {k or "未分类": round(v * 100 / nav, 2) for k, v in sectors.items()}
    if stale or a["reconciled"][:10] != at.date().isoformat():
        result["advice"] = "行情或持仓对账已过期，仅供复核，暂停新增额度测算"
        return result
    if not limits:
        result["advice"] = "请配置单股、行业及现金限制后再评估仓位"
        return result
    breaches = result["violations"]
    for s, v in values.items():
        if v * 10000 > nav * limits["stock_pct"]:
            breaches.append(s + " 单股超限")
    for sector, v in sectors.items():
        if sector and v * 10000 > nav * limits["sector_pct"]:
            breaches.append(sector + " 行业超限")
    cash_room = a["cash"] - (nav * limits["cash_pct"] + 9999) // 10000
    if cash_room < 0:
        breaches.append("现金低于保留比例")
    result["evaluated"] = True
    risk_active = (focus and db.get("signal:" + focus, {}).get("risk")) or any(
        db.get("signal:" + s, {}).get("risk") for s in values)
    if breaches:
        result["advice"] = "；".join(breaches) + "。暂停新增，复核集中度与现金需求"
    elif risk_active:
        result["advice"] = "已有风险线触发，暂停新增，先复核风险敞口"
    elif None in sectors or (focus and not watch.get(focus, {}).get("sector")):
        result["advice"] = "行业资料缺失，请先补齐后复核集中度"
    else:
        result["advice"] = "未触及已设仓位限制，仍需核实事件和价格风险"
        if focus:
            sector = watch[focus]["sector"]
            result["room"] = max(0, min(
                nav * limits["stock_pct"] // 10000 - values.get(focus, 0),
                nav * limits["sector_pct"] // 10000 - sectors.get(sector, 0),
                cash_room, limits["max_add"]))
            if result["room"]:
                result["advice"] += f"。新增空间上界 {result['room'] * 100 / nav:.2f}% 净值，未扣费"
            else:
                result["advice"] = "已无新增空间，复核单股、行业及现金限制"
    return result


def preview(db, req):
    ref = req.get("ref")
    check(isinstance(ref, str) and 1 <= len(ref) <= 100, "请提供唯一流水编号 ref")
    check(not db.conn.execute("SELECT 1 FROM ledger WHERE ref=?", (ref,)).fetchone(), "流水已入账")
    before = account(db)
    after = apply_entry(before, req)
    token = secrets.token_hex(12)
    db.put("preview:" + token, {"entry": req, "version": before["version"],
                                "expires": now().timestamp() + 300})
    return {"token": token, "before": review(db, before), "after": review(db, after)}


def confirm(db, token):
    item = db.get("preview:" + str(token))
    check(item and now().timestamp() <= item["expires"], "确认编号无效或已过期")
    req, before = item["entry"], account(db)
    check(item["version"] == before["version"], "账本已变更，请重新预览")
    after = apply_entry(before, req)
    db.conn.execute("INSERT INTO ledger VALUES(?,?,?,?,?)",
                    (after["version"], req["ref"], int(now().timestamp()), dump(req), dump(after)))
    db.put("account", after)
    db.put("preview:" + token, None)
    report = review(db, after)
    if report.get("evaluated"):
        db.put("violations", report["violations"])
    db.alert("持仓变动", f"账本 v{after['version']} 已更新，持仓 {len(after['positions'])} 只。"
             + report["advice"], after["version"])
    return report
