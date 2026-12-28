"""Offline deterministic exercise of the cycle engine and its portal renderer."""
import argparse
from collections import defaultdict
from datetime import date, timedelta
import json
from math import sin
from pathlib import Path
from random import Random

from watch_alerts import cycle_engine as engine, cycle_signals as signal
from watch_alerts.paper_engine import INDEX, fee

LINK = {"样本甲":"X", "样本乙":"Y", "样本丙":"Z"}


def bars():
    rng=Random(827)
    days,idx,groups,mood,stocks=[],{},{k:{} for k in LINK.values()},[],[]
    prev={s:1000+400*i for i,s in enumerate(LINK)}
    day=date(2022,1,3)
    while len(days)<820:
        if day.weekday()<5:
            days.append(day.isoformat())
        day+=timedelta(days=1)
    for i,d in enumerate(days):
        move=.0003+.003*sin(i/48)+rng.gauss(0,.006)
        idx[d]=round((idx[days[i-1]] if i else 300000)*(1+move))
        mood.append([rng.randint(18,80),rng.uniform(.35,.9),rng.uniform(.1,.5),rng.randint(1,14)])
        op,close={},{}
        for j,(stock,key) in enumerate(LINK.items()):
            rotation=.004*sin(i/23+j*2)
            industry=groups[key]
            industry[d]=round((industry[days[i-1]] if i else 100000)*(1+move+rotation))
            op[stock]=round(prev[stock]*(1+rng.gauss(0,.006)))
            ret=move+rotation+.009*sin(i/8+3*j)+rng.gauss(0,.019)
            close[stock]=max(100,round(op[stock]*(1+max(-.085,min(.085,ret)))))
        stocks.append((op,dict(close,**{INDEX:idx[d]})))
        prev=close
    regimes=signal.regimes(days,list(idx.values()))
    for i in range(199,len(days)):
        d=days[i]
        long,short=regimes[d]
        ranks=signal.sectors(days[:i+1],idx,groups)
        for k,r in ranks.items():
            r["name"]="行业 "+k
        yield d,*stocks[i],dict(long=long,short=short,sectors=ranks,coverage=61,
                               mood=signal.sentiment(mood[:i+1]))


def replay(stress,series):
    state=engine.experiment(LINK)
    ledger=defaultdict(dict)
    pnl=defaultdict(list)
    charges=defaultdict(int)
    for d,op,close,info in series:
        audit=engine.step(state,d,op,close,info,LINK,stress=stress)
        for key,events in audit["events"].items():
            for s,reason,qty,price,result in events:
                assert s in LINK
                if not qty:
                    continue
                charge=fee(price*qty,result is not None)*stress
                charges[key]+=charge
                if result is None:
                    assert s not in ledger[key]
                    ledger[key][s]=(d,qty,price*qty+charge)
                else:
                    start,held,basis=ledger[key].pop(s)
                    assert d>start and held==qty and result==price*qty-charge-basis
                    pnl[key].append(result)
        for a in state["accounts"]:
            key=a["stage"]+" "+a["config"][0]
            assert a["cash"]>=0 and a["fees"]==charges[key]
            assert a["nav"]==a["cash"]+sum(close[s]*v[1] for s,v in ledger[key].items())
            assert len(pnl[key])==a["trades"] and sum(pnl[key])==a["gain"]-a["loss"]
            assert a["best"]==max([0]+pnl[key])
        yield state


def panel(state,stressed,archive):
    scores=[engine.summary(a) for a in state["accounts"]]
    for s,b in zip(scores,stressed["accounts"],strict=True):
        s["stressRet"]=engine.summary(b)["ret"]
        assert sum(v["days"] for v in s["phases"].values())==s["days"]
    assert all(s["windows"]==10 for s in scores)
    return dict(pool=state["pool"],health="ok",source="合成行情 · 仅验证功能",
                day=state["day"],signals=state["signals"],mapping=LINK,missing=[],
                results=scores,archive=archive)


def preview(runs):
    web=Path(__file__).resolve().parents[1]/"watch_alerts"/"web"
    css=(web/"portal.css").read_text(encoding="utf-8")
    js=(web/"portal.js").read_text(encoding="utf-8")
    helpers="\n".join(row for row in js.splitlines() if row.startswith(("const table=","const esc ")))
    render=js[js.index("let cycleStyle="):js.index("function render(){")]
    data=json.dumps(runs,ensure_ascii=False).replace("<","\\u003c")
    return """<!DOCTYPE html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>周期实验 · 离线演示</title><style>"""+css+"""
body{display:block;padding:3vw;margin:auto;max-width:1500px;overflow:auto;height:auto}
#preview{display:grid;gap:20px;grid-template-columns:minmax(0,1fr)}
select{max-width:240px} article{min-width:0}</style>
<article><div class="line"><h1>自选股周期实验</h1>
<select id="stress" aria-label="选择交易成本"><option value="0">常规费用与滑点</option>
<option value="1">费用与滑点翻倍</option></select></div>
<p>纯合成行情 · 每组独立 15 万元 · 600 个模拟交易日 · 不代表真实自选股收益</p></article>
<div id="preview"></div><script>"""+helpers+"\n"+render+"\nconst runs="+data+""";
const stress=document.getElementById('stress');
const draw=()=>renderCycles(document.getElementById('preview'),runs[Number(stress.value)]);
stress.onchange=draw;draw();</script></html>"""


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--html",type=Path,help="Create a new standalone preview file")
    args=parser.parse_args()
    data=list(bars())
    for normal,stress in zip(replay(1,data),replay(2,data),strict=True):
        engine.review(normal,stress)
    runs=[panel(state,stress,normal["archive"]) for state in (normal,stress)]
    for i,r in enumerate(runs,1):
        print("cost",i,"trades",sum(s["trades"] for s in r["results"]),"records",len(r["archive"]))
        for s in r["results"]:
            if s["stage"] in "BGFHI":
                print(s["stage"],s["config"][0],s["trades"],s["ret"],s["win"],s["payoff"])
    if args.html:
        with args.html.open("x",encoding="utf-8") as f:
            f.write(preview(runs))
