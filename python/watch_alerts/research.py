"""Private, dated research. Never promote a historical universe to live holdings."""
from datetime import datetime, timedelta
from decimal import Decimal
import os
import re
import threading
from urllib.parse import urlsplit

from . import broker, market, network
from .store import SH, now

BASE = "research:basis"
REPORTS = "research:reports"
SOURCES = (("公告","news/notice/list",{"ctime":"0"}),
           ("新闻","news/stock/timeline-list",{"offset":"first"}))
INDEX = "000001.SH"
WAKE = threading.Event()


def remember(db, snapshot):
    names = {r["symbol"]: (r.get("name") or r["code"]) for r in snapshot["positions"] if r.get("symbol")}
    db.put(BASE, dict(names=names, time=snapshot["asof"], ts=snapshot["ts"],
                      omitted=len(snapshot["positions"])-len(names)))
    if "15:00" <= snapshot["asof"][11:16] <= "15:10":
        db.put("research:close",dict(time=snapshot["asof"], shares={
            r["symbol"]:r["shares"] for r in snapshot["positions"] if r.get("symbol")}))


def phase(at):
    minute = at.hour*60+at.minute
    if minute < 570:
        return "盘前"
    return "盘中" if minute < 900 else "盘后"


def link(raw):
    try:
        u = urlsplit(raw)
        host = (u.hostname or "").lower()
        if u.scheme in ("http","https") and re.fullmatch(r"[a-z0-9.-]+", u.netloc.lower()) and any(
                host == h or host.endswith("."+h) for h in
                ("10jqka.com.cn","ths123.com","cninfo.com.cn","sse.com.cn","szse.cn")):
            return u._replace(scheme="https").geturl()
    except (TypeError, ValueError, AttributeError):
        pass
    return ""


def stories(items, kind, at):
    results = []
    for row in items:
        if not isinstance(row,dict):
            continue
        title = " ".join(str(row.get("title") or "").split())[:180]
        try:
            if kind == "公告":
                dt = datetime.strptime(row["date"],"%Y-%m-%d").replace(tzinfo=SH)
                date = str(dt.date())
            else:
                dt = datetime.fromtimestamp(row["publish_time_ms"]/1000,SH)
                date = dt.strftime("%Y-%m-%d %H:%M")
        except (KeyError, TypeError, OSError, ValueError, OverflowError):
            continue
        if not title or dt.date() < at.date()-timedelta(days=3) or dt > at:
            continue
        tag = next((k for k in ("立案","诉讼","预亏","风险提示","减持","停牌","业绩","分红","回购","增持","重组")
                    if k in title), "")
        results.append(dict(kind=kind, title=title, date=date, tag=tag,
                            source=kind if kind=="公告" else str(row.get("source") or kind)[:40],
                            url=link(row.get("pc_url") or row.get("jump_url"))))
    return results


def events(db, symbol, at, gaps):
    result, seen = [], set()
    for kind, path, params in SOURCES:
        key = "research:"+kind+symbol
        with db.tx():
            cached = db.get(key,{})
        if not 0 <= at.timestamp()-cached.get("ts",0) < 1200 or cached.get("day")!=str(at.date()):
            try:
                rows = network.fetch(db,at,path,dict(params,thscode=symbol))["items"]
                if not isinstance(rows,list):
                    raise ValueError()
                cached = dict(ts=at.timestamp(), day=str(at.date()), items=stories(rows,kind,at))
                with db.tx():
                    db.put(key,cached)
            except Exception:
                gaps.append(symbol+" "+kind)
                continue
        count = 0
        for e in sorted(cached["items"],key=lambda v:v["date"],reverse=True):
            if e["title"] not in seen and e["date"][:10] >= str(at.date()-timedelta(days=3)):
                result.append(e)
                seen.add(e["title"])
                count += 1
                if count == 3:
                    break
    return result


def batch(data, at, index=False):
    stamp = data["timestamp"]/1000
    dt = datetime.fromtimestamp(stamp, SH)
    if dt.date()!=at.date() or dt>at or (dt.hour,dt.minute)<(9,30):
        return {}
    if phase(at)=="盘中" and at.timestamp()-stamp>180:
        return {}
    if phase(at)=="盘后" and dt.hour<15:
        return {}
    result = {}
    for item in data["item"]:
        q = market.quote_values(item,stamp*1000,index)
        if q and item.get("thscode"):
            result[item["thscode"]] = q
    return result


def movement(q, benchmark, shares):
    price = q["price"]/100
    prev, high, low = q["prev"], q["high"], q["low"]
    pct = q["pct"]
    if pct is None and prev>0:
        pct = 100*(price/prev-1)
    diff = None
    if (benchmark and benchmark["batch"]//60 == q["batch"]//60
            and benchmark["pct"] is not None and pct is not None):
        diff = round(pct-benchmark["pct"],2)
    drop = round(100*(1-price/high),2) if high and high>=price else None
    amplitude = round((high-low)/prev*100,2) if high and low and 0<low<=price<=high and prev>0 else None
    impact = None
    if shares is not None and prev>0:
        impact = float(round((Decimal(q["price"])/100-Decimal(str(prev)))*shares,2))
    return dict(price=price, pct=round(pct,2) if pct is not None else None, diff=diff,
                drop=drop, amplitude=amplitude, impact=impact,
                time=datetime.fromtimestamp(q["batch"],SH).strftime("%H:%M:%S"))


def build(db, basis, at, trading, exposure):
    names = basis["names"]
    gaps, rows, prices, indices = [], [], {}, {}
    stage = phase(at) if trading else "休市" if trading is False else "日历待核实"
    if trading and stage!="盘前" and names:
        for index, path, codes in [(False,"a-share",",".join(sorted(names))), (True,"a-share-index",INDEX)]:
            try:
                data = network.fetch(db,at,path+"/prices/snapshot",{"thscodes":codes})
                received = now()
                values = batch(data,received,index) if phase(received)==stage else {}
                if index:
                    indices = values
                else:
                    prices = values
            except Exception:
                pass
        if INDEX not in indices:
            gaps.append("上证指数")
    for symbol, name in names.items():
        row = dict(symbol=symbol, name=name, events=events(db,symbol,at,gaps))
        if symbol in prices:
            row.update(movement(prices[symbol],indices.get(INDEX),exposure.get(symbol)))
            if row["diff"] is None and INDEX in indices:
                gaps.append(symbol+" 同批次指数对比")
        elif trading and stage!="盘前":
            gaps.append(symbol+" 行情")
        rows.append(row)
    return dict(stage=stage, time=at.strftime("%Y-%m-%d %H:%M:%S"), basis=basis["time"],
                omitted=basis["omitted"], rows=rows, gaps=gaps)


def publish(db, cfg, report, at):
    date = str(at.date())
    slot = date + report["stage"]
    reports = db.get(REPORTS,{})
    reports[slot] = report
    db.put(REPORTS,dict(sorted(reports.items(),key=lambda kv:kv[1]["time"])[-30:]))
    if report["stage"]!="盘中" or not market.trading(at):
        return
    hits = {r["symbol"] for r in report["rows"] if r.get("impact") is not None
            and (abs(r.get("pct") or 0)>=3 or (r.get("drop") or 0)>=2)}
    old = db.get("research:alert",{})
    prior = set(old.get("seen",[])) if old.get("day")==date else set()
    if hits-prior:
        broker.notify(db,cfg,"持仓出现价格异动。请到工作台的持仓投研页核实行情和公告。")
        db.put("research:alert",dict(day=date,seen=sorted(prior|hits)))


def tick(db, at):
    cfg = broker.load()
    if not cfg.get("quotes") or os.getenv("WATCH_LIVE")!="1":
        return
    minute = at.hour*60+at.minute
    with db.tx():
        basis = db.get(BASE)
        live = broker.view(db,at)
        trading = db.get("calendar:"+at.strftime("%Y%m%d"))
        manual = db.get("research:requested",0)
        if not basis or not basis["names"] or not 0 <= at.timestamp()-basis["ts"] < 7*86400:
            return
        fresh = live.get("status") in broker.VERIFIED and live["asof"]==basis["time"] and basis["time"][:10]==str(at.date())
        if minute>=900 and basis["time"][11:16]<"15:00":
            fresh = False
        key = None
        if trading and 525<=minute<570:
            key = "morning"
        elif trading and market.trading(at) and fresh:
            key = basis["time"]
        elif trading and minute>=930:
            key = "evening" if minute>=1230 else "close"
        if manual and not 0<=at.timestamp()-manual<180:
            db.put("research:requested",0)
            manual=0
        if not manual and (not key or db.get("research:slot")==[str(at.date()),key]):
            return
        if manual:
            db.put("research:requested",0)
        db.put("research:running",at.timestamp())
        exposure = {r["symbol"]:r["shares"] for r in live.get("positions",[]) if r.get("symbol")} if fresh else {}
        if trading and minute>=900 and not fresh:
            close = db.get("research:close",{})
            if close.get("time")==basis["time"] and basis["time"][:10]==str(at.date()):
                exposure = close["shares"]
    report = build(db,basis,at,trading,exposure)
    with db.tx():
        db.put("research:running",0)
        current = db.get(BASE)
        if current != basis or now().date()!=at.date() or (now()-at).total_seconds()>180:
            return
        if fresh and broker.view(db,now()).get("status") not in broker.VERIFIED:
            for row in report["rows"]:
                row["impact"] = None
        publish(db,cfg,report,at)
        if key:
            db.put("research:slot",[str(at.date()),key])
        db.health("research","ok" if not report["gaps"] else "投研数据部分缺失")


def panel(db):
    t = now().timestamp()
    basis = db.get(BASE) or {}
    reports = list(db.get(REPORTS,{}).values())
    return dict(reports=reports[::-1], basis=basis.get("time"),
                count=len(basis.get("names",{})), omitted=basis.get("omitted",0),
                working=0<=t-max(db.get("research:requested",0),db.get("research:running",0))<180)


def request(db):
    if not broker.load().get("quotes") or os.getenv("WATCH_LIVE")!="1":
        raise ValueError("请先启用行情和持仓投研")
    with db.tx():
        basis = db.get(BASE) or {}
        t = now().timestamp()
        if not basis.get("names") or not 0<=t-basis["ts"]<7*86400:
            raise ValueError("请先查询券商持仓，最近七天没有可用的研究名单")
        if t-db.get("research:running",0)<180 or t-db.get("research:last",0)<60:
            raise ValueError("正在生成或刚刷新，请稍后查看")
        db.put("research:last",t)
        db.put("research:requested",t)
    WAKE.set()
    return {"queued":True}


def start(db, stop):
    if not broker.CONFIG.is_file():
        return
    def run():
        while not stop.is_set():
            try:
                tick(db,now())
            except Exception:
                with db.tx():
                    db.put("research:running",0)
                    db.health("research","投研未完成")
            WAKE.wait(30)
            WAKE.clear()
    threading.Thread(target=run,daemon=True,name="research").start()
