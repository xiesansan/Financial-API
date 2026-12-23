"""Single-recipient outbox and inbound command worker shared by messaging providers."""
import time

from . import network
from .portfolio import account
from .service import chat


def deliver(db, sender):
    t = int(time.time())
    with db.tx():
        row = db.conn.execute("""SELECT * FROM alerts WHERE status='pending' AND destination=? AND retry<=?
            ORDER BY CASE WHEN kind='风险线' THEN 0 ELSE 1 END,id LIMIT 1""", (db.destination, t)).fetchone()
        if not row:
            return
        if ((row["version"] is not None and row["version"] != account(db)["version"])
                or t - row["ts"] > (300 if row["kind"] == "机会观察" else 3600)):
            db.conn.execute("UPDATE alerts SET status='expired' WHERE id=?", (row["id"],))
            return
        db.conn.execute("UPDATE alerts SET status='sending' WHERE id=?", (row["id"],))
    state = "accepted"
    detail = ""
    try:
        sender.send(f"【{row['kind']} #{row['id']}】{row['body']}")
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
