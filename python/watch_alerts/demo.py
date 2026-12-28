"""Hermetic preview using a fictional ticker and an in-memory ledger."""
from datetime import timedelta

from .market import quotes, millis, ingest
from .service import command
from .store import Store, now


def demo():
    db = Store(":memory:")
    s = "699999.SH"
    print("离线演示 · 虚构数据 · 不发送消息")
    command(db, {"action": "watch", "symbol": s, "sector": "示例行业",
                 "target": 20, "risk": 18, "name": "示例甲"})
    command(db, {"action": "limits", "stock_pct": 20, "sector_pct": 35, "cash_pct": 10,
                 "max_add": 3000})
    ticket = command(db, {"action": "preview", "kind": "snapshot", "ref": "demo", "cash": 82000,
                          "complete": True, "positions": [{"symbol": s, "shares": 1000, "cost": 18}]})
    command(db, {"action": "confirm", "token": ticket["token"]})
    start = now().replace(hour=10, minute=0, second=0)
    with db.tx():
        ingest(db, "flash21107", [], [s], start)
        for i, price in enumerate((19, 20, 20.5, 17.9)):
            t = start + timedelta(minutes=i)
            quotes(db, {"timestamp": millis(t), "item": [{"thscode": s, "last_price": price,
                   "volume": 100 + i, "turnover": 1900 + 20 * i}]}, [s], t)
        ingest(db, "flash21107", [{"id": 1, "title": "示例甲海外客户调整订单计划",
                                   "create_time_ms": millis(t)}], [s], t)
    for event in reversed(command(db, {"action": "alerts"})):
        print(f"【{event['kind']}】{event['body']}")
