"""Shanghai-day evidence for private chat, the portal and scheduled briefs."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from . import market, network
from .store import SH


def calendar(db, at):
    if at.weekday() >= 5:
        return False
    return db.get("calendar:" + at.strftime("%Y%m%d"))


def refresh(db, symbol, at):
    """Read through the shared cache without advancing alert or news cursors."""
    with db.tx():
        trading_day = calendar(db, at)
    jobs = {
        "新闻": ("news/stock/timeline-list", {"thscode": symbol, "offset": "first"}),
        "公告": ("news/notice/list", {"thscode": symbol, "ctime": "0"}),
    }
    if trading_day is None:
        jobs["日历"] = ("a-share/calendar/trading-days", {})
    if trading_day is not False and (at.hour, at.minute) >= (9, 25):
        jobs["行情"] = ("a-share/prices/snapshot", {"thscodes": symbol})
        jobs["指数"] = ("a-share-index/prices/snapshot", {"thscodes": "000001.SH,399001.SZ"})
    data, failed = {}, []
    with ThreadPoolExecutor(max_workers=4) as pool:
        requests = {key: pool.submit(network.fetch, db, at, path, params)
                    for key, (path, params) in jobs.items()}
        for key, future in requests.items():
            try:
                data[key] = future.result()
            except Exception:
                # A partial outage must not hide other sources or leak request details.
                failed.append(key)
    return data, failed


def snapshot(data, symbol, index=False):
    ts = data.get("timestamp")
    if type(ts) not in (int, float):
        return None
    for row in data.get("item", []):
        if isinstance(row, dict) and row.get("thscode") == symbol:
            return market.quote_values(row, ts, index)


def current_quote(at, *quotes):
    start = at.replace(hour=9, minute=25, second=0, microsecond=0).timestamp()
    return max((q for q in quotes if q and start <= q["batch"] <= at.timestamp()),
               key=lambda q: q["batch"], default=None)


def day_events(db, symbol, at, data, limit=6):
    midnight = at.replace(hour=0, minute=0, second=0, microsecond=0)
    events = db.events_between(symbol, midnight, at)
    for key, source in (("新闻", "timeline"), ("公告", "notice")):
        events.extend(market.event_data(source, item, at) for item in data.get(key, {}).get("items", [])
                      if isinstance(item, dict))
    # A newly fetched article may be days old. Only use its publication date.
    dated = []
    for event in events:
        published = event.get("published")
        if market.published_today(event, at):
            dated.append((0 if isinstance(published, str) else published, event))
    selected, seen = [], set()
    for _, event in sorted(dated, key=lambda pair: pair[0], reverse=True):
        if event["title"] and event["title"] not in seen:
            seen.add(event["title"])
            selected.append(event)
            if len(selected) == limit:
                break
    return selected


def headline(event):
    published = event["published"]
    stamp = (datetime.fromtimestamp(published / 1000, SH).strftime("%H:%M")
             if not isinstance(published, str) else "今日")
    source = {"timeline": "个股新闻", "notice": "公告"}.get(event["source"], event["source"])
    return f"{stamp} · {source} · {event['title']}"


def price_lines(at, q, index=None):
    stamp = datetime.fromtimestamp(q["batch"], SH)
    minutes = at.hour * 60 + at.minute
    batch_minute = stamp.hour * 60 + stamp.minute
    if minutes >= 900:
        label = "盘后快照" if batch_minute >= 900 else "盘中快照，未确认收盘价"
    elif 690 <= minutes < 780:
        label = "午间休市，上午快照"
    elif at.timestamp() - q["batch"] > 180:
        label = "较早快照，行情已延迟"
    else:
        label = "行情快照"
    price = q["price"] / 100
    pct = q.get("pct")
    prev = q.get("prev") or 0
    if pct is None and prev > 0:
        pct = (price / prev - 1) * 100
    change = f"（{pct:+.2f}%）" if pct is not None else ""
    lines = [f"{stamp:%H:%M:%S} {label} · {price:.2f} 元{change}"]
    opening, high, low = (q.get(k) or 0 for k in ("open", "high", "low"))
    details = []
    if opening > 0:
        details.append(f"今开 {opening:.2f}，较开盘 {100 * (price / opening - 1):+.2f}%")
    if 0 < low <= price <= high:
        details.append(f"日内区间 {low:.2f}–{high:.2f} 元")
        if prev > 0:
            details.append(f"振幅 {100 * (high - low) / prev:.2f}%")
        if high > price:
            details.append(f"较日高回落 {100 * (1 - price / high):.2f}%")
    if details:
        lines.append("，".join(details))
    if q.get("volume") and q.get("amount"):
        amount = q["amount"]
        turnover = f"{amount / 1e8:.2f} 亿元" if amount >= 1e8 else f"{amount / 1e4:.2f} 万元"
        lines.append(f"成交 {q['volume'] / 1e4:.2f} 万股，成交额 {turnover}")
    if (index and index["batch"] // 60 == q["batch"] // 60
            and index.get("pct") is not None and pct is not None):
        lines.append(f"同期相对上证指数 {pct - index['pct']:+.2f} 个百分点")
    return lines


def evidence(db, symbol, focus, at, data):
    trading_day = calendar(db, at)
    days = data.get("日历", {}).get("item", [])
    if trading_day is None and days:
        trading_day = any(r.get("date") == at.strftime("%Y%m%d") for r in days)
    q = current_quote(at, db.get("quote:" + symbol), snapshot(data.get("行情", {}), symbol))
    events = day_events(db, symbol, at, data)
    lines = [f"{symbol} · {focus} · {at:%Y-%m-%d}（上海时间）"]
    if trading_day is False:
        lines.append("今日休市，暂无当日交易。")
    elif (at.hour, at.minute) < (9, 25):
        lines.append("盘前，暂无当日成交行情。")
    elif q:
        index = current_quote(at, db.get("index:000001.SH"),
                              snapshot(data.get("指数", {}), "000001.SH", True))
        lines.extend(price_lines(at, q, index))
    else:
        lines.append("暂无今日有效行情，请检查行情授权或稍后重试。")
    lines.extend(headline(event) for event in events)
    return lines, events, bool(events or (q and trading_day is not False))
