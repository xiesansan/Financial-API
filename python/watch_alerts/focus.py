"""An optional, explicitly bound THS client list for paper trading only."""
import re
from datetime import datetime
from pathlib import Path
from .store import SH

SOURCE=Path(__file__).with_name("focus.path")


def parse(text):
    items=dict(x.split("=",1) for x in text.strip("\x00").split("&") if "=" in x)
    codes,exchanges=(x.strip("|").split("|") for x in items["SelfStock"].split(","))
    if items["retcode"]!="0" or len(codes)!=len(exchanges) or len(codes)!=int(items["num"]):
        raise ValueError("自选列表不完整")
    names=set()
    for s,m in zip(codes,exchanges):
        if m=="17" and re.fullmatch(r"(60[0135]|688)\d{3}",s):
            names.add(s+".SH")
        if m=="33" and re.fullmatch(r"(00[0123]|30[01])\d{3}",s):
            names.add(s+".SZ")
    if not names:
        raise ValueError("未匹配沪深股票")
    t=datetime.strptime(items["Rtime"],"%Y%m%d%H%M%S").replace(tzinfo=SH)
    return dict(pool=sorted(names),time=t.isoformat(),total=len(codes))


def sync(db):
    if not SOURCE.is_file():
        return
    raw=Path(SOURCE.read_text().strip()).read_text(encoding="utf-8-sig")
    data=parse(raw)
    with db.tx():
        old=db.get("focus",{})
        if data["time"]<old.get("time",""):
            raise ValueError("自选快照回退")
        if data!=old:
            db.put("focus",data)
        db.health("focus","ok")


def watch(db):
    w=db.get("watch",{})
    if not SOURCE.is_file():
        return w
    return {s:w.get(s,{}) for s in db.get("focus",{}).get("pool",[])}
