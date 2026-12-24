"""Shared commands for local HTTP and the optional single-user messaging bot."""
import os
from datetime import datetime

from . import market, network, portfolio as p, scheduler, stock_names
from .store import SH, now
from .settings import call_limit


def status(db):
    t = now()
    day = "calls:" + str(t.date())
    used, limit = db.get(day, 0), call_limit("WATCH_DAILY_CALLS")
    return {"time": t.isoformat(timespec="seconds"), "sources": db.get("health", {}),
            "symbols": p.symbols(db), "calls_today": used, "daily_limit": limit,
            "qps": call_limit("WATCH_QPS"), "daily_blocked": db.get("blocked") == day or used >= limit,
            "market_cache": db.market_cache.stats(), "model_cache": db.model_cache.stats(),
            "model_estimate_yuan": db.get("cost:" + t.strftime("%Y-%m"), 0) / 1000000,
            "notify": db.notify, "channel": db.channel if db.notify else None,
            "live": os.getenv("WATCH_LIVE") == "1",
            "pending": db.conn.execute("SELECT count(*) FROM alerts WHERE status='pending'").fetchone()[0]}


def analysis(db, req):
    s = p.code(req.get("symbol"))
    focus = req.get("focus", "综合")
    p.check(focus in ("综合", "趋势", "风险", "海外"), "可选重点为综合、趋势、风险、海外")
    at = now()
    if os.getenv("WATCH_LIVE") == "1":
        with db.tx():
            version = scheduler.history_version(at)
            need_history = db.get("history:" + s) != version
        if need_history and scheduler.due(db, "lookup:" + s + version[8:], 15, at):
            scheduler.history(db, at, [s])
    with db.tx():
        q = db.get("quote:" + s)
        events = db.recent(s)
        bars = db.get("bars:" + s, [])
        advice = p.review(db, focus=s)["advice"]
        index = db.get("index:000001.SH")
        evidence = [s + " · " + focus + " · " + market.trend(db, s)]
    if q:
        t = datetime.fromtimestamp(q["batch"], SH)
        pct = "" if q.get("pct") is None else f"，涨跌幅 {q['pct']}%"
        evidence.append(f"最近采样 {t:%Y-%m-%d %H:%M} · {p.money(q['price'])} 元{pct}")
        if (index and index["batch"] // 60 == q["batch"] // 60
                and index.get("pct") is not None and q.get("pct") is not None):
            evidence.append(f"同期相对上证指数 {q['pct'] - index['pct']:+.2f} 个百分点")
    for event in events:
        evidence.append(f"{event['source']} · 采集 {event['at'][:16]} · {event['title']}")
    lines = [f"[{i}] {v}" for i, v in enumerate(evidence, 1)]
    if not (q or bars or events):
        lines.append("暂无本地数据，请先关注该股票并检查数据授权及采集状态")
    elif req.get("ai") is True:
        try:
            lines.append(network.explain(db, evidence))
        except Exception:
            lines.append("模型未启用、预算不足或响应不可用，保留本地分析")
    lines.extend(["同花顺金融数据 API · 本地缓存", "组合复核：" + advice])
    return {"text": "\n".join(lines), "events": events}


def command(db, req):
    p.check(isinstance(req, dict), "请求应为 JSON 对象")
    action = req.get("action")
    if action == "analyze":
        return analysis(db, req)
    with db.tx():
        if action == "status":
            return status(db)
        if action == "watch":
            return p.set_watch(db, req)
        if action == "list":
            return {"watch": db.get("watch", {}), "monitored": p.symbols(db)}
        if action == "limits":
            p.set_limits(db, req)
            return p.review(db)
        if action == "preview":
            return p.preview(db, req)
        if action == "confirm":
            return p.confirm(db, req.get("token"))
        if action == "portfolio":
            return p.review(db, focus=p.code(req["symbol"]) if req.get("symbol") else None)
        if action == "ledger":
            return [dict(r) for r in db.conn.execute(
                "SELECT version,ref,ts,entry FROM ledger ORDER BY version DESC LIMIT 50")]
        if action == "alerts":
            return [dict(r) for r in db.conn.execute(
                "SELECT * FROM alerts ORDER BY id DESC LIMIT 50")]
        raise ValueError("未知操作")


def stock_chat(db, verb, args, mid):
    trade = verb in ("已买", "已卖")
    if len(args) not in ((3, 4) if trade else (1, 2)):
        return f"用法：{verb} 贵州茅台" + (" 100 1000 5" if trade else "")
    try:
        symbol, name = stock_names.resolve(db, args[0], trade=trade)
    except stock_names.StockLookupError as exc:
        return str(exc)
    display = stock_names.label(symbol, name)
    if verb in ("分析", "解读"):
        result = analysis(db, {"symbol": symbol, "ai": verb == "解读",
                               "focus": args[1] if len(args) == 2 else "综合"})
        return (name + "\n" if name else "") + result["text"]
    if verb == "关注":
        req = {"symbol": symbol}
        if len(args) == 2:
            req["risk"] = args[1]
        with db.tx():
            # Repeating a follow by short name should preserve custom watch labels.
            if name and not db.get("watch", {}).get(symbol, {}).get("name"):
                req["name"] = name
            p.set_watch(db, req)
        return "已更新关注 " + display
    result = command(db, {"action": "preview", "kind": "buy" if verb == "已买" else "sell",
                          "symbol": symbol, "name": name, "shares": int(args[1]), "price": args[2],
                          "fee": args[3] if len(args) == 4 else 0, "ref": mid})
    return (f"仅记账，不下单。{verb} {display} {' '.join(args[1:])[:120]}\n{result['after']['advice']}\n"
            f"核实后 5 分钟内回复 确认 {result['token']}")


def chat(db, msg, mid):
    msg = msg.strip()
    p.check(msg, "请输入指令")
    if msg[:2] in ("关注", "分析", "解读", "已买", "已卖"):
        return stock_chat(db, msg[:2], msg[2:].split(), mid)
    verb, *args = msg.split()
    if verb == "持仓":
        r = command(db, {"action": "portfolio"})
        names = stock_names.known_names(db)
        return "\n".join([f"账本 v{r['version']}"] + [
            f"{stock_names.label(s, names.get(s))} · {v.get('weight_pct', '未估值')}%"
            for s, v in r["positions"].items()
        ] + [r["advice"]])
    if verb == "对账" and not args:
        result = command(db, {"action": "preview", "kind": "reconcile", "verified": True, "ref": mid})
        return ("请先在本机核对账本股数和可用资金与券商一致。若一致，5 分钟内回复 确认 "
                + result["token"])
    if verb == "确认" and len(args) == 1:
        r = command(db, {"action": "confirm", "token": args[0]})
        return "记账成功，版本 " + str(r["version"])
    if verb in ("状态", "费用"):
        r = command(db, {"action": "status"})
        names = stock_names.known_names(db)
        monitored = "、".join(stock_names.label(s, names.get(s)) for s in r["symbols"])
        return (f"监控 {monitored or '暂无'}，今日数据请求 {r['calls_today']}/{r['daily_limit']}，"
                f"每秒上限 {r['qps']}，本次运行行情与资讯缓存命中 {r['market_cache']['hits']} 次，"
                f"本月模型费用估算 {r['model_estimate_yuan']:.4f} 元")
    return ("可用股票名称或完整代码。示例：关注 贵州茅台、分析 宁德时代、解读 比亚迪 风险、"
            "持仓、对账、已买 贵州茅台 100 1000 5、已卖 贵州茅台 100 1100 5、确认 编号、状态、费用")
