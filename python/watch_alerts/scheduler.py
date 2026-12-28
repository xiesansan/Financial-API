"""One process, separate market and news loops. Persist job slots across restarts."""
import os
import time
from datetime import timedelta

from . import market, network, today
from .portfolio import symbols
from .store import now

INDICES = ["000001.SH", "399001.SZ"]


def due(db, name, minutes, at):
    slot = int(at.timestamp()) // (minutes * 60)
    with db.tx():
        key = "job:" + name
        if db.get(key) == slot:
            return False
        db.put(key, slot)
        return True


def run_job(db, at, label, path, params, consume):
    try:
        data = network.fetch(db, at, path, params)
        with db.tx():
            status = consume(data)
            db.health(label, status or "ok")
    except Exception as exc:
        with db.tx():
            db.health(label, str(exc) if isinstance(exc, network.RemoteError) else type(exc).__name__)


def history_version(at):
    return at.strftime("%Y%m%d") + ("-close" if (at.hour, at.minute) >= (15, 10) else "")


def history(db, at, stocks):
    date = history_version(at)
    closed = date.endswith("-close")

    def save_history(data):
        market.bars(db, data, at, closed)
        for group in data["item"]:
            if any(closed or market.day(row["date_ms"]) < at.date() for row in group["item"]):
                db.put("history:" + group["thscode"], date)

    for i in range(0, len(stocks), 10):
        # Concurrent batches may overlap even when query timestamps differ.
        with db.history_lock:
            with db.tx():
                missing = [s for s in stocks[i:i + 10] if db.get("history:" + s) != date]
            if missing:
                run_job(db, at, "history", "a-share/prices/historical-batch",
                        {"thscodes": ",".join(missing), "interval": "1d",
                         "start": market.millis(at - timedelta(days=130)),
                         "end": market.millis(at), "adjust": "forward"}, save_history)


def prices(db, at):
    with db.tx():
        stocks = symbols(db)
        date = at.strftime("%Y%m%d")
        flag = db.get("calendar:" + date)
    if not stocks:
        from .broker import CONFIG
        if not CONFIG.is_file():
            return
    if (flag is None or (flag is False and at.hour == 9 and at.minute < 30)) and due(db, "calendar", 30, at):
        def save_calendar(data):
            days = {r["date"] for r in data["item"]}
            if not days:
                raise ValueError("empty calendar")
            db.put("calendar:" + date, date in days)

        run_job(db, at, "calendar", "a-share/calendar/trading-days", {}, save_calendar)
        with db.tx():
            flag = db.get("calendar:" + date)
    if not stocks or not flag:
        return
    if market.trading(at) and due(db, "quotes", 1, at):
        for index, wanted in [(False, stocks), (True, INDICES)]:
            def save(data):
                missing = market.quotes(db, data, wanted, max(at, now()), index)
                return "缺少有效数据 " + ",".join(missing) if missing else "ok"
            prefix = "a-share-index" if index else "a-share"
            run_job(db, at, prefix, prefix + "/prices/snapshot", {"thscodes": ",".join(wanted)}, save)
    date = history_version(at)
    with db.tx():
        missing = [s for s in stocks if db.get("history:" + s) != date]
    if missing and due(db, "history:" + ("close" if date.endswith("-close") else "open"), 15, at):
        history(db, at, missing)
    if (at.hour, at.minute) in ((8, 45), (15, 30)) and due(db, "brief", 1, at):
        # The last continuous-session sample is not necessarily the closing price.
        data = {}
        if at.hour == 15:
            run_job(db, at, "brief_snapshot", "a-share/prices/snapshot",
                    {"thscodes": ",".join(stocks)}, lambda response: data.update({"行情": response}))
        as_of = now() if data else at
        if as_of.date() != at.date():
            as_of = at
        with db.tx():
            lines, public, refs = [], [], []
            watch = db.get("watch", {})
            for s in stocks:
                evidence, events, usable = today.evidence(db, s, "当日", max(at, as_of), data)
                detail = evidence[1]
                if events:
                    detail += " · " + today.headline(events[0])[:75]
                name = watch.get(s, {}).get("name")
                lines.append((f"{name}（{s}）" if name else s) + " · " + detail)
                if usable and len(public) < 10:
                    public.append(f"{at:%Y-%m-%d} · {s} · {detail}")
                    refs.append(s)
            db.alert("盘前简报" if at.hour == 8 else "盘后回顾",
                     f"{at:%Y-%m-%d}（上海时间）\n" + "\n".join(lines) + "\n同花顺金融数据 API")
            if public and os.getenv("WATCH_AI_BRIEF") == "1":
                db.put("brief_job", {"expires": at.timestamp() + 300, "lines": public, "refs": refs})


def brief_analysis(db, at):
    with db.tx():
        job = db.get("brief_job")
        if not job:
            return
        db.put("brief_job", None)
    if job["expires"] < at.timestamp() or not job.get("refs"):
        return
    explanation = network.explain(db, job["lines"])
    with db.tx():
        db.alert("简报补充", explanation + "\n证据顺序：" + "、".join(job["refs"]))
        db.health("brief_analysis", "ok")


def news_jobs(stocks, active):
    for tag in (21103, 21105, 21107):
        yield ("flash" + str(tag), 5 if active and tag == 21103 else 30,
               "news/flash/list", {"tag_id": tag, "seq": "0"}, stocks)
    for s in stocks:
        yield ("notice", 5 if active else 120, "news/notice/list",
               {"thscode": s, "ctime": "0"}, [s])
        yield ("timeline", 10 if active else 120, "news/stock/timeline-list",
               {"thscode": s, "offset": "first"}, [s])


def news(db, at):
    with db.tx():
        stocks = symbols(db)
        active = market.trading(at) and db.get("calendar:" + at.strftime("%Y%m%d"))
    if not stocks:
        return
    for label, period, path, params, targets in news_jobs(stocks, active):
        name = label + params.get("thscode", "")
        if due(db, name + ("-open" if active else "-closed"), period, at):
            run_job(db, at, name, path, params,
                    lambda data: market.ingest(db, label, data["items"], targets, at))
            time.sleep(0.5)


def loop(db, task, stop):
    while not stop.is_set():
        try:
            task(db, now())
        except Exception as exc:
            with db.tx():
                db.health(task.__name__, type(exc).__name__)
        stop.wait(2)
