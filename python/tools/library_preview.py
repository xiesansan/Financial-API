"""Create an offline, synthetic illustration of the real warehouse Portal view."""
from datetime import datetime,timedelta
from math import sin
from pathlib import Path
import sys
from unittest.mock import patch
from watch_alerts import library as lib,recipes,store,cycle_lab as c


def preview():
    db=store.Store(":memory:")
    t=datetime(2026,12,26,10,tzinfo=store.SH)
    days=[str((t-timedelta(days=n)).date()) for n in range(1100,0,-1)
          if (t-timedelta(days=n)).weekday()<5]
    bars=[]
    px={"A":1900,"B":2500,"C":1200}
    for i,d in enumerate(days):
        op=px.copy()
        px={k:round(1600+j*440+185*sin(i/(5+j)+j)+100*sin(i*.7+j))
            for j,k in enumerate(op)}
        info=dict(long=recipes.PHASES[i//56%3],short="上行",mood="中性",sectors={})
        bars.append((d,op,{**px,c.INDEX:300000+round(9400*sin(i/30))},info,{}))
    def feed(data):
        row=data[-1]
        db.put(c.KEY,dict(pool=sorted(px),day=row[0],session=days[0],
                          history=[v[2] for v in data[-20:]],prices={s:row[2][s] for s in px}))
    with db.tx():
        db.put("watch",{k:{} for k in px})
        feed(bars[:-90])
    def examples(source):
        return [(title,url,"") for name,title,url in recipes.SEEDS if name==source]
    with patch.object(recipes,"papers",side_effect=examples),patch.object(lib,"history",return_value=bars[:-90]):
        lib.run(db,t)
        with db.tx():
            feed(bars)
            for d,op,close,info,m in bars[-90:]:
                db.put(c.KEY+":daily:"+d,dict(day=d,opening=op,prices=close,signals=info,
                                             mapping=m,pool=sorted(px)))
        lib.run(db,t)
    data=lib.panel(db)
    db.conn.close()
    data["demo"]=True
    data["status"]["time"]=t.isoformat()
    data["backtest"]=t.isoformat()
    web=Path(__file__).resolve().parents[1]/"watch_alerts"/"web"
    js=(web/"portal.js").read_text(encoding="utf-8")
    css=(web/"portal.css").read_text(encoding="utf-8")
    helpers="\n".join(line for line in js.splitlines() if line.startswith(("const table=","const esc ")))
    render=js[js.index("let labPhase="):js.index("function renderAdvice(")]
    return """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>演进总览 · 本地演示</title><style>"""+css+"""
body{max-width:1100px;margin:auto;padding:3vw}h1{margin-bottom:22px}
</style><h1>策略演进总览</h1><div id="content"></div><script>"""+helpers+"\n"+render+"\nconst demo="+store.dump(data).replace("<","\\u003c")+""";
renderLibrary(document.getElementById("content"),demo);</script></html>"""


if __name__=="__main__":
    html=preview()
    with Path(sys.argv[1]).open("x",encoding="utf-8") as f:
        f.write(html)
