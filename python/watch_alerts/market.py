"""Market signals and public news. Called inside store transactions."""
import hashlib
import json
import math
from datetime import datetime

from .portfolio import account, cents, money, review
from .store import SH


def millis(t):
    return int(t.timestamp() * 1000)


def day(ts):
    return datetime.fromtimestamp(ts / 1000, SH).date()


def trading(t):
    m = t.hour * 60 + t.minute
    return 570 <= m < 690 or 780 <= m < 897


def bars(db, data, at, closed=False):
    for group in data["item"]:
        prices = [v for v in group["item"] if day(v["date_ms"]) < at.date()
                  or (closed and day(v["date_ms"]) == at.date())]
        if prices:
            db.put("bars:" + group["thscode"], prices[-60:])


def quote_values(row, ts, index=False):
    """Parse the same fields for monitoring and read-only, on-demand analysis."""
    def number(key):
        value = row.get(key)
        if type(value) in (int, float) and math.isfinite(value):
            return value

    price, volume, amount = number("last_price"), number("volume"), number("turnover")
    if any(v is None or v <= 0 for v in (price, volume, amount)):
        return None
    try:
        price = cents(round(price, 2) if index else price, 1)
    except ValueError:
        return None
    return {"batch": ts / 1000, "trade": ts / 1000, "price": price,
            "volume": volume, "amount": amount, "prev": number("prev_price") or 0,
            "pct": number("price_change_ratio_pct"), "open": number("open_price"),
            "high": number("high_price"), "low": number("low_price")}


def evaluate(db, s, q, at):
    config = db.get("watch", {}).get(s, {})
    signal = db.get("signal:" + s, {})
    price = q["price"]
    minute = int(q["trade"] // 60)
    consecutive = minute == signal.get("minute", -2) + 1
    risk = config.get("risk")
    messages = []
    if risk and price <= risk:
        if not signal.get("risk"):
            messages.append(("风险线", "触及风险线 " + money(risk) + " 元，复核持仓和风险敞口"))
        signal["risk"] = True
    elif risk and price * 1000 > risk * 1005:
        signal["risk"] = False

    b = [v for v in db.get("bars:" + s, []) if day(v["date_ms"]) < at.date()][-20:]
    target = config.get("target")
    # Only compare adjusted levels if the previous close is aligned.
    if (not target and len(b) == 20 and db.get("history:" + s) == at.strftime("%Y%m%d")
            and abs(b[-1]["close_price"] - q["prev"]) < 0.011):
        target = round(max(x["high_price"] for x in b) * 100 * 1.005)
    if target:
        if signal.get("target") != target:
            signal.update(target=target, count=0, fired=False)
        if price < target:
            signal.update(count=0, fired=False)
        elif not signal.get("risk"):
            signal["count"] = signal.get("count", 0) + 1 if consecutive else 1
            if signal["count"] >= 2 and not signal.get("fired"):
                messages.append(("机会观察", f"连续两分钟采样达到 {money(target)} 元，量能待核实"))
                signal["fired"] = True
    signal["minute"] = minute
    db.put("signal:" + s, signal)
    for kind, reason in messages:
        advice = review(db, at=at, focus=s)["advice"]
        db.alert(kind, f"{s} {money(price)} 元 · {reason}。{advice}。"
                 f"行情批次 {at.fromtimestamp(q['batch'], SH):%m-%d %H:%M} · 同花顺金融数据 API",
                 account(db)["version"] if kind == "机会观察" else None)


def quotes(db, data, wanted, at, index=False):
    ts = data.get("timestamp")
    if (not ts or not 0 <= millis(at) - ts <= 180000 or day(ts) != at.date()
            or not trading(datetime.fromtimestamp(ts / 1000, SH))):
        raise ValueError("stale")
    updated = []
    covered = set()
    for row in data["item"]:
        s = row["thscode"]
        if s not in wanted or s in covered:
            continue
        key = ("index:" if index else "quote:") + s
        old = db.get(key, {})
        if ts / 1000 <= old.get("batch", 0):
            continue
        quote = quote_values(row, ts, index)
        if not quote:
            continue
        price, vol, amount = quote["price"], quote["volume"], quote["amount"]
        same_day = old and day(old["batch"] * 1000) == at.date()
        advanced = not same_day or (vol > old["volume"] and amount > old["amount"])
        if same_day and (vol < old["volume"] or amount < old["amount"]):
            db.put("signal:" + s, {})
            continue
        if not advanced and price != old["price"]:
            continue
        covered.add(s)
        if not advanced:
            quote["trade"] = old["trade"]
        db.put(key, quote)
        if advanced and not index:
            updated.append((s, quote))
    if not index:
        # Record all breaches before evaluating opportunities in the same batch.
        updated.sort(key=lambda pair: pair[1]["price"] > (db.get("watch", {}).get(pair[0], {}).get("risk") or 0))
        for s, q in updated:
            evaluate(db, s, q, at)
        r = review(db, at=at)
        if r.get("evaluated"):
            if set(r["violations"]) - set(db.get("violations", [])):
                db.alert("仓位变化", "价格变动，股数未变。" + r["advice"], r["version"])
            db.put("violations", r["violations"])
    return sorted(set(wanted) - covered)


def event_data(source, row, at):
    return {"title": str(row.get("title") or "").strip()[:240],
            "source": row.get("source") or source,
            "url": row.get("pc_url") or row.get("jump_url") or row.get("encoded_url"),
            "published": row.get("publish_time_ms") or row.get("create_time_ms") or row.get("date"),
            "at": at.isoformat(timespec="seconds")}


def published_today(event, at):
    published = event.get("published")
    if type(published) in (int, float):
        midnight = at.replace(hour=0, minute=0, second=0, microsecond=0)
        return millis(midnight) <= published <= millis(at)
    return published == at.date().isoformat()


def ingest(db, source, items, universe, at):
    """Store the first page without retrospective pushes on initial subscription."""
    watch = db.get("watch", {})
    ready = {s: db.get("seed:" + source + s, False) for s in universe}
    for row in reversed(items):
        title = str(row.get("title") or "").strip()
        eid = str(row.get("id") or row.get("seq") or "")
        if not eid or not title:
            continue
        text = title + " " + str(row.get("summary") or "")
        if source.startswith("flash"):
            matches = [s for s in universe if any(w and w in text for w in
                       [watch.get(s, {}).get("name"), *watch.get(s, {}).get("keywords", [])])]
        else:
            matches = universe
        for s in matches:
            event = event_data(source, row, at)
            revision = hashlib.sha256(title.encode()).hexdigest()[:16]
            changed = db.conn.execute(
                "INSERT OR IGNORE INTO events VALUES(?,?,?,?,?)",
                (s, source, eid + ":" + revision, int(at.timestamp()), json.dumps(event))).rowcount
            if not changed or not ready[s] or not published_today(event, at):
                continue
            key = "headline:" + s + revision
            if at.timestamp() - db.get(key, 0) < 86400:
                continue
            db.put(key, at.timestamp())
            held = s in account(db)["positions"]
            relation = "关键词命中，关联待核实" if source.startswith("flash") else "个股资讯"
            impact = "涉及持仓，先核对实际业务影响" if held else "关注后续披露"
            url = event["url"]
            link = "\n" + url if isinstance(url, str) and url.startswith("https://") else ""
            db.alert("消息预警", f"{s} · {relation} · {title[:160]}\n{impact}。"
                     + review(db, at=at)["advice"]
                     + f"\n{event['source']} · 同花顺金融数据 API · 采集 {at:%m-%d %H:%M}" + link)
    for s in universe:
        db.put("seed:" + source + s, True)
