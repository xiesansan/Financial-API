"""Read-only broker snapshots. Never merge holdings into the manual ledger."""
from datetime import datetime
from decimal import Decimal as D
import json
import os
from pathlib import Path
import subprocess
import threading

from . import market, network
from .portfolio import code as stock
from .store import SH, now

CONFIG = Path(__file__).with_name("broker.json")
LOCK = threading.Lock()
KEY = "broker:latest"
VERIFIED = ("ok", "quantities")
MESSAGES = {
    "settlement": "券商正在清算，暂停使用资产数据",
    "auth": "未能确认富易会话，请检查登录、锁屏或资金股票页面。",
    "capacity": "临时导出目录已满，暂停查询",
    "offline": "富易未启动或窗口不可用",
    "invalid": "账户、页面或导出数据未通过校验",
    "calendar": "交易日历暂不可用，已暂停自动查询",
    "stale": "上次同步已过期",
    "waiting": "等待下次交易时段同步",
    "busy": "正在同步，稍后重试",
}


def active(at):
    minute = at.hour * 60 + at.minute
    return at.weekday() < 5 and (560 <= minute <= 695 or 780 <= minute <= 910)


def load():
    return json.loads(CONFIG.read_text(encoding="utf8")) if CONFIG.is_file() else {}


def capture(config, automatic):
    directory = Path.home() / ".local/share" / config["folder"]
    if directory.parent != Path.home() / ".local/share" or directory.stat().st_mode & 0o077:
        raise ValueError("unsafe")
    result = subprocess.check_output(
        ["/usr/bin/python3", "-I", str(directory / "session.py"), "auto" if automatic else "manual"],
        stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, timeout=32,
        env={"PATH": "/usr/bin:/bin", "HOME": str(Path.home()), "LANG": "C.UTF-8"})
    return json.loads(result)


def validate(data, at):
    if data.get("source") != "fuyi":
        raise ValueError("source")
    ts = datetime.strptime(data["asof"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=SH)
    rows = data["positions"]
    if not 0 <= (at-ts).total_seconds() <= 45 or len({r["code"] for r in rows}) != len(rows):
        raise ValueError("age or duplicate")
    partial = data.get("quantity_only") is True
    if partial:
        first = datetime.strptime(data["confirmed_from"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=SH)
        if not rows or first.date()!=ts.date() or not 0 < (ts-first).total_seconds() <= 30:
            raise ValueError("confirmation")
        if set(data)-{"confirmed_cash"} != {"source","asof","positions","quantity_only","confirmed_from"}:
            raise ValueError("unexpected amounts")
        if "confirmed_cash" in data:
            cash = D(data["confirmed_cash"])
            if not cash.is_finite() or cash < 0:
                raise ValueError("cash")
    elif sum(D(r["value"]) for r in rows) != D(data["market"]) or D(data["assets"]) < 0:
        raise ValueError("total")
    for row in rows:
        if row.get("symbol") and stock(row["symbol"])[:6] != row["code"]:
            raise ValueError("symbol mismatch")
        if partial and (set(row)-{"code","symbol","name","shares","available","confirmed_cost"} or
                        ("confirmed_cost" in row and not D(row["confirmed_cost"]).is_finite()) or
                        any(type(row[k]) is not int for k in ("shares","available"))):
            raise ValueError("quantity")
        if (not 0 <= row["available"] <= row["shares"] or
                (not partial and abs(D(row["value"]) - D(row["price"]) * row["shares"]) >= D(".005"))):
            raise ValueError("row")
    return ts.timestamp()


def quotes(db, at, rows):
    codes = sorted({r["symbol"] for r in rows if r.get("symbol")})
    if not codes or not market.trading(at) or os.getenv("WATCH_LIVE") != "1":
        return {}
    data = network.fetch(db, at, "a-share/prices/snapshot", {"thscodes": ",".join(codes)})
    ts = data["timestamp"]
    trade = datetime.fromtimestamp(ts/1000, SH)
    if not 0 <= market.millis(now()) - ts <= 180000 or trade.date() != at.date() or not market.trading(trade):
        return {}
    result = {}
    for item in data["item"]:
        key = item.get("thscode")
        q = market.quote_values(item, ts)
        if q and key in codes:
            result[key] = {"price": str(D(q["price"])/100), "pct": q["pct"], "time": str(trade.time())[:8]}
    return result


def indicative(rows, updates):
    # No disputed broker prices or totals enter these estimates.
    value = D(0)
    pnl = D(0)
    priced = costed = 0
    for row in rows:
        q = updates.get(row.get("symbol"))
        if not q:
            continue
        row["quote"] = q
        amount = D(q["price"]) * row["shares"]
        row["quote_value"] = f"{amount:.2f}"
        value += amount
        priced += 1
        if "confirmed_cost" in row:
            delta = amount - D(row["confirmed_cost"]) * row["shares"]
            row["quote_pnl"] = f"{delta:.2f}"
            pnl += delta
            costed += 1
    return dict(value=f"{value:.2f}" if priced == len(rows) else None,
                pnl=f"{pnl:.2f}" if costed == len(rows) else None)


def study(snapshot, watch, limits, updates, previous):
    assets = D(snapshot["assets"])
    sizes, sectors, signals = {}, {}, []
    for row in snapshot["positions"]:
        code, n = row["code"], row["shares"]
        sizes[code] = n
        symbol = row.get("symbol")
        rules = watch.get(symbol, {})
        q = updates.get(symbol)
        row["quote"] = q
        p = D(q["price"] if q else row["price"])
        row["pnl"] = f"{(p-D(row['cost']))*n:.2f}"
        value = D(row["value"])
        row["weight"] = f"{100*value/assets:.2f}%" if assets else None
        if rules.get("sector"):
            sector = rules["sector"]
            sectors[sector] = sectors.get(sector, D(0)) + value
        if limits and value*10000 > assets*limits["stock_pct"]:
            signals.append(code + " 单股超限")
        if rules.get("risk") and p*100 <= rules["risk"]:
            signals.append(code + " 触及风险线")
        if rules.get("target") and p*100 >= rules["target"]:
            signals.append(code + " 达到观察价")
    if limits:
        if D(snapshot["cash"])*10000 < assets*limits["cash_pct"]:
            signals.append("可用资金低于保留比例")
        for sector, value in sectors.items():
            if value*10000 > assets*limits["sector_pct"]:
                signals.append(sector + " 已标注行业仓位超限")
    snapshot["estimated"] = f"{sum(D(row['pnl']) for row in snapshot['positions']):.2f}"
    return sizes, sorted(signals), size_changes(sizes,previous)


def size_changes(sizes,previous):
    changes = []
    if previous is not None:
        for k in sorted(set(sizes) | set(previous)):
            diff = sizes.get(k,0) - previous.get(k,0)
            if diff:
                changes.append(f"{k} {diff:+d} 股")
    return changes


def archive(db, data):
    """Keep one successful end-of-session observation per day, never infer returns from cash flow."""
    date = data["asof"][:10]
    history = db.get("broker:history", {})
    history[date] = {k: data[k] for k in ("asof", "assets", "cash", "market", "estimated")}
    history[date]["count"] = len(data["positions"])
    history[date]["warnings"] = len(data["signals"])
    db.put("broker:history", {k: history[k] for k in sorted(history)[-250:]})


def notify(db, config, message):
    if config.get("feishu") and db.notify and db.channel == "feishu":
        db.alert("账户监控", message)
    else:
        db.conn.execute("INSERT INTO alerts(ts,kind,body,status) VALUES(?,?,?,?)",
                        (int(now().timestamp()), "账户监控", message, "local"))


def issue(db, config, status, at):
    if status not in MESSAGES:
        status = "invalid"
    state = dict(source="fuyi", status=status, message=MESSAGES[status], checked=at.isoformat())
    with db.tx():
        old = db.get(KEY, {})
        if old.get("status") != status and status not in ("settlement", "busy"):
            notify(db, config, state["message"])
        db.put(KEY, state)
    return state


def refresh(db, automatic=False):
    from .research import remember
    cfg = load()
    if not cfg:
        raise ValueError("未配置券商同步")
    if not LOCK.acquire(False):
        return dict(status="busy", message=MESSAGES["busy"])
    try:
        data = capture(cfg, automatic)
        at = now()
        if data.get("status"):
            return issue(db, cfg, data["status"], at)
        ts = validate(data, at)
        with db.tx():
            trading_day = db.get("calendar:"+at.strftime("%Y%m%d")) is True
        partial = data.get("quantity_only") is True
        enabled = cfg.get("quotes") and trading_day and market.trading(at) and os.getenv("WATCH_LIVE") == "1"
        try:
            updates = quotes(db, at, data["positions"]) if enabled else {}
        except Exception:
            updates = {}
        with db.tx():
            old = db.get("broker:signals", [])
            previous = db.get("broker:sizes")
            if partial:
                data["indicative"] = indicative(data["positions"],updates)
                sizes = {r["code"]:r["shares"] for r in data["positions"]}
                changes = size_changes(sizes,previous)
                signals = []
                if db.get(KEY,{}).get("status") != "quantities":
                    notify(db,cfg,"券商市值汇总未对齐，已核验股数，仓位监控暂停。")
            else:
                sizes, signals, changes = study(data, db.get("watch",{}), db.get("limits"), updates, previous)
            if changes:
                db.put("broker:change", [data["asof"], changes])
                notify(db, cfg, "持仓数量发生变化，请在本机查看。")
            if set(signals)-set(old):
                notify(db, cfg, "出现新的风险或观察信号，请在本机核实。")
            if not partial and db.get(KEY,{}).get("status") in ("auth","offline","invalid","calendar","quantities"):
                notify(db, cfg, "券商持仓同步已恢复。")
            db.put("broker:sizes", sizes)
            if not partial:
                db.put("broker:signals", signals)
            data.update(status="quantities" if partial else "ok", ts=ts, signals=signals, change=db.get("broker:change"),
                        coverage=len(updates) if enabled else None)
            if not partial and trading_day and (15,0) <= (at.hour, at.minute) <= (15,10):
                archive(db, data)
            db.put(KEY, data)
            try:
                remember(db,data)
            except Exception:
                db.put("research:basis",None)
                db.health("research","更新投研名单失败")
            return data
    except Exception:
        return issue(db, cfg, "invalid", now())
    finally:
        LOCK.release()


def view(db, at):
    state = db.get(KEY, {})
    if state.get("status") in VERIFIED and not 0 <= at.timestamp()-state["ts"] < 360:
        note = MESSAGES["stale"]
        minute = at.hour*60 + at.minute
        trading_day = db.get("calendar:"+at.strftime("%Y%m%d"))
        if trading_day is False or at.weekday() >= 5 or minute > 910:
            note = "已过交易时段，下一交易日 09:20 起自动查询。"
        elif trading_day and 695 < minute < 780:
            note = "午间暂停自动查询，13:00 起恢复。可手动核验当前账户。"
        elif trading_day and minute < 560:
            note = "今日 09:20 起自动查询。"
        return dict(status="stale", message=note, asof=state["asof"])
    return state or dict(status="waiting", message=MESSAGES["waiting"])


def tick(db, at):
    if not active(at):
        return
    slot = int(at.timestamp())//300
    with db.tx():
        open_day = db.get("calendar:"+at.strftime("%Y%m%d"))
        calendar_warning = db.get(KEY,{}).get("status") == "calendar"
        if open_day is False or db.get("broker:slot")==slot:
            return
        if open_day is True or (open_day is None and os.getenv("WATCH_LIVE")!="1"):
            db.put("broker:slot",slot)
    if open_day is None and os.getenv("WATCH_LIVE")=="1":
        if at.minute % 5 >= 2 and not calendar_warning:
            issue(db, load(), "calendar", at)
        return
    refresh(db, True)


def start(db, stop):
    if not CONFIG.is_file():
        return

    def loop():
        while not stop.wait(15):
            try:
                tick(db, now())
            except Exception:
                with db.tx():
                    db.health("broker","同步任务失败")
    threading.Thread(target=loop, daemon=True, name="broker").start()
