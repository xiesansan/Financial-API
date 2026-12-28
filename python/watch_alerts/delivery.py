"""Single-recipient outbox and inbound command worker shared by messaging providers."""
import time
from datetime import datetime

from . import network, stock_names
from .portfolio import account
from .service import chat
from .store import SH

MORNING="日内研判 · 盘前"
EVENING="日内研判 · 复盘"


def period(at):
    minute=at.hour*60+at.minute
    if 525<=minute<570:
        return MORNING
    if minute>=930:
        return EVENING


def digest(kind, report):
    morning=kind==MORNING
    day=report["target"] if morning else report["day"]
    lines=[day+" · "+report["mode"]+" · "+(report["strategy"] or "仅观察")]
    if morning:
        lines.extend([report["cycle"]+" · "+report["flows"],"空仓和持仓为两种假设。开盘后先核实行情与风险。"])
    else:
        lines.append(f"上证指数 {report['index']:+.2f}% · 开收变化仅供复盘")
        if not report["planAt"]:
            lines.append("缺少盘前留档，仅回顾行情，不计策略成绩。")
    parts=[]
    for row in report["rows"]:
        name=report["names"].get(row["code"]) or row["code"]
        if morning:
            msg=f"{name} · {row['status']}。空仓{row['buy']}，持仓{row['hold']}。{row['watch']}"
        elif row.get("move") is not None:
            msg=(f"{name} · {row['status']} → {row['outcome']}。收盘 {row['move']:+.2f}%，"
                 f"开至收 {row['intraday']:+.2f}%，最低 {row['low']:+.2f}%")
            if row.get("confirmedAt"):
                msg+=" · 盘中 "+row["confirmedAt"]
        else:
            msg=name+" · 行情不足，跳过评估"
        if sum(len(s)+1 for s in lines)+len(msg)>3000:
            parts.append("\n".join(lines))
            lines=[day+" · 续"]
        lines.append(msg)
    return parts+["\n".join(lines)]


def queue_digest(db,at):
    # Caller holds the outbox transaction. Never read the account or a past day's log.
    kind=period(at)
    if not kind or db.channel!="feishu" or not db.notify or at.weekday()>4:
        return
    day=str(at.date())
    key="sessions:v1:"+("plan:" if kind==MORNING else "review:")+day
    if db.get(key+":queued") or db.get("calendar:"+at.strftime("%Y%m%d")) is not True:
        return
    report=db.get(key)
    if (not report or report.get("target",report["day"])!=day or report["at"][:10]!=day
            or report["at"]>at.isoformat(timespec="seconds")):
        return
    for body in digest(kind,report):
        db.alert(kind,body)
    db.put(key+":queued",True)


def deliver(db, sender):
    t = int(time.time())
    at = datetime.fromtimestamp(t,SH)
    with db.tx():
        queue_digest(db,at)
        row = db.conn.execute("""SELECT * FROM alerts WHERE status='pending' AND destination=? AND retry<=?
            ORDER BY CASE WHEN kind='风险线' THEN 0 ELSE 1 END,id LIMIT 1""", (db.destination, t)).fetchone()
        if not row:
            return
        if ((row["kind"] in (MORNING,EVENING) and (period(at)!=row["kind"]
                or not row["body"].startswith(str(at.date())) or db.channel!="feishu"))
                or (row["version"] is not None and row["version"] != account(db)["version"])
                or t - row["ts"] > (300 if row["kind"] == "机会观察" else 3600)):
            db.conn.execute("UPDATE alerts SET status='expired' WHERE id=?", (row["id"],))
            return
        db.conn.execute("UPDATE alerts SET status='sending' WHERE id=?", (row["id"],))
    state = "accepted"
    detail = ""
    try:
        body=row["body"]
        if db.channel=="feishu" and row["kind"] not in (MORNING,EVENING):
            body=stock_names.message(db,body)
        sender.send(f"【{row['kind']} #{row['id']}】{body}")
    except network.RemoteError as exc:
        state = "pending" if row["attempts"] < 3 else "failed"
        if db.channel == "feishu" and exc.code:
            detail = f" · 飞书错误码 {exc.code}"
    except Exception:
        state = "unknown"
    with db.tx():
        db.conn.execute("UPDATE alerts SET status=?,attempts=attempts+1,retry=? WHERE id=?",
                        (state, t + 10 * 3 ** row["attempts"], row["id"]))
        db.health(db.channel, state + detail)


def process(db, at):
    with db.tx():
        row = db.conn.execute("""SELECT * FROM inbox WHERE status='new' AND destination=?
                              ORDER BY rowid LIMIT 1""", (db.destination,)).fetchone()
        if not row:
            return
        db.conn.execute("UPDATE inbox SET status='processing' WHERE mid=?", (row["mid"],))
    try:
        reply = chat(db, row["command"], row["mid"])
    except Exception:
        reply = "操作未完成，请核对格式、账户余额和确认编号，发送 帮助 查看指令"
    with db.tx():
        db.alert("回复", reply)
        db.conn.execute("UPDATE inbox SET status='done' WHERE mid=?", (row["mid"],))
