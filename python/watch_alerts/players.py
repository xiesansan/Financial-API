"""Public observations only. Never assign an ETF creation to a particular owner."""
from datetime import date,timedelta
from . import market,network
from .drivers import num

INDEXES={"510050.SH":"上证50","510300.SH":"沪深300","510500.SH":"中证500","512100.SH":"中证1000"}
KEY="drivers:players:v1"


def etf_units(day):
    path=("/commonQuery.do?isPagination=true&pageHelp.pageSize=10000&pageHelp.pageNo=1"
          "&pageHelp.beginPage=1&pageHelp.cacheSize=1&pageHelp.endPage=1"
          "&sqlId=COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L&STAT_DATE="+date.fromisoformat(day).isoformat())
    data=network.https("query.sse.com.cn",path,{"Referer":"https://www.sse.com.cn/",
                       "User-Agent":"Mozilla/5.0"},timeout=7)
    result={}
    for v in data.get("result") or []:
        code=str(v.get("SEC_CODE"))+".SH"
        units=num(v.get("TOT_VOL"))
        if code in INDEXES and v.get("STAT_DATE")==day and units and units>0:
            result[code]=units
    return result


def dated(v,key):
    return str(market.day(v[key])) if v.get(key) else ""


def owners(data,day):
    rows={}
    for v in data.get("item") or []:
        end,pub=dated(v,"report_date_ms"),dated(v,"publish_date_ms")
        if not end or not end<=pub<=day:
            continue
        name=v.get("holder_name") or ""
        group=("汇金/证金" if name.startswith(("中央汇金","中国证券金融")) else
               "险资" if any(w in name for w in ("人寿","保险","财险","寿险")) else None)
        bucket=rows.setdefault(end,{})
        units,rate=num(v.get("hold_share")),num(v.get("hold_rate_pct"))
        if group and units and units>0 and rate and 0<rate<=100:
            bucket[name]=dict(group=group,units=units,rate=rate,published=pub)
    end=max(rows,default=None)
    return end,rows.get(end,{})


def scenarios(owners,change):
    # Counterfactual change in units, in tens of thousands. Neither case bounds actual trades.
    out=[]
    for group in ("汇金/证金","险资"):
        rows=[v for v in owners.values() if v["group"]==group]
        if not rows:
            continue
        units=sum(v["units"] for v in rows)/10000
        out.append(dict(group=group,units=round(units,1),rate=round(sum(v["rate"] for v in rows),2),
                        delta=None if change is None else round(units*change/100,1)))
    return out


def listed(code,pool):
    if code in pool:
        return code
    if isinstance(code,str) and len(code)==6 and code.isascii() and code.isdigit():
        matches=[s for s in pool if s in (code+".SH",code+".SZ")]
        if len(matches)==1:
            return matches[0]


def portfolio(data,pool,end,day):
    out={}
    for v in data.get("item") or []:
        s=listed(v.get("thscode"),pool)
        w=num(v.get("hold_ratio"))
        if (s in pool and v.get("asset_type")=="stock" and dated(v,"end_date_ms")==end
                and dated(v,"publish_date_ms")<=day and w and 0<w<=100):
            out[s]=dict(weight=w,shares=num(v.get("position_count")),published=dated(v,"publish_date_ms"))
    return out


def traders(data,day,pool):
    if data.get("trade_date")!=day or data.get("board_type")!="hot_money" or not isinstance(data.get("hot_money_items"),list):
        return None
    out={}
    for group in data["hot_money_items"]:
        label=(group.get("name") or "").strip()[:48]
        for v in group.get("rows") or []:
            s,n=listed(v.get("thscode"),pool),v.get("range_days")
            value=num(v.get("hot_money_item_net_value"))
            if not label or s not in pool or n not in (1,3) or value is None:
                continue
            book=out.setdefault(s,{"1":{},"3":{}})[str(n)]
            # Multiple reasons can repeat a record. Conflicting duplicates are unusable.
            book[label]=value if book.get(label,value)==value else None
    return out


def alert(history,s,bars):
    day=history[-1][0]
    recent={}
    for t,book in history[:-1]:
        for label,v in (book or {}).get(s,{}).get("1",{}).items():
            if v:
                recent[label]=(t,v)
    book=history[-1][1]
    row=(book or {}).get(s,{})
    flow={k:v for k,v in row.get("1",{}).items() if v}
    multi={k:v for k,v in row.get("3",{}).items() if v}
    buy=sum(v>0 for v in flow.values())
    sell=len(flow)-buy
    flips=[k+"（"+recent[k][0]+" 净买）" for k,v in flow.items() if v<0 and recent.get(k,("",0))[1]>0]
    notes=[]
    if flips:
        notes.append("短线由买转卖 · "+"、".join(flips))
    if sell and buy:
        notes.append("多路游资分歧")
    elif sell:
        notes.append("榜上净卖，留意抛压")
    elif buy:
        notes.append("多路净买，防次日兑现" if buy>1 else "单日净买，留意次日反转")
    elif multi:
        notes.append("仅见三日净额，方向待核实")
    elif book is None:
        notes.append("游资榜未取得")
    elif row:
        notes.append("净额为零或数据冲突")
    elif recent:
        notes.append("近期上榜，今日动向未知")
    volume=None
    if len(bars)>=6 and bars[-1][0]==day:
        _,_,high,_,close,vol=bars[-1]
        base=sum(b[-1] for b in bars[-6:-1])
        volume=round(vol*5/base,2) if base>0 else None
        if (flow or recent or multi) and volume and volume>=2 and high and close<=high*.96:
            notes.append("成交量翻倍且较高点回落至少4%")
    return dict(text=" · ".join(notes) or "未见单日证据",flow=flow,multi=multi,previous=recent,volume=volume,
                level=2 if sell or len(notes)>1 else int(bool(flow or multi or recent)),reversal=bool(flips))


def collect(db,at,raw,x):
    day,pool=raw["end"],raw["pool"]
    days=[r[0] for r in raw["series"] if r[0]<=day]
    errors={}
    def get(path,**params):
        try:
            return network.fetch(db,at,path,params)
        except Exception:
            errors[path]=errors.get(path,0)+1
            return {}
    def cache(key,fn):
        key=KEY+":"+key
        result=db.get(key)
        if result is None:
            result=fn()
            if result is not None and (result or key.startswith(KEY+":hot:")):
                with db.tx():
                    db.put(key,result)
        return result
    token=",".join(pool)
    history=[]
    for t in days[-4:]:
        book=cache("hot:"+token+":"+t,lambda:traders(get("a-share/special-data/dragon-tiger-list",
                   board_type="hot_money",date=t),t,pool))
        history.append([t,book])
    units={}
    for t in [days[-7],days[-2]]:
        try:
            units[t]=cache("units:"+t,lambda:etf_units(t))
        except Exception:
            units[t]={}
        if len(units[t])!=len(INDEXES):
            errors["上交所份额 "+t]=1
    period=x.get("period")
    previous=period
    if period:
        for _ in range(3):
            previous=str(date.fromisoformat(previous).replace(day=1)-timedelta(days=1))
    def holdings(f,end,prior=False):
        path="fund/portfolio/stock-history" if prior else "fund/portfolio/holdings"
        report="year" if end.endswith("-12-31") else "quarter"
        args=dict(report_type=report,end_date=end) if prior else {}
        def load():
            data=get(path,thscode=f,**args)
            if any(dated(v,"end_date_ms")==end for v in data.get("item") or []):
                return dict(rows=portfolio(data,pool,end,day))
        return (cache("fund2:"+token+":"+f+":"+end+":"+str(prior),load) or {}).get("rows",{})
    funds={s:[] for s in pool}
    if period and period<=day:
        for f in sorted({k for s in pool for k in x["rows"][s]["funds"]}):
            now=holdings(f+".OF",period)
            then=holdings(f+".OF",previous,True)
            for s,v in now.items():
                w=then.get(s,{}).get("weight")
                funds[s].append(dict(v,code=f,prior=w,delta=round(v["weight"]-w,2) if w else None))
    etfs=[]
    for f,name in INDEXES.items():
        start,last=units[days[-7]].get(f),units[days[-2]].get(f)
        change=round(100*(last/start-1),4) if start and last else None
        end,book=owners(get("fund/holders/top",thscode=f,limit=10),day)
        stocks=holdings(f,end,True) if end and book else {}
        latest=holdings(f,period) if period and period<=day else {}
        etfs.append(dict(code=f,name=name,change=change,start=start,last=last,period=end,owners=book,
                         groups=scenarios(book,change),stocks=stocks,latest=latest))
    return dict(etfs=etfs,fromDay=days[-7],until=days[-2],funds=funds,period=period,previous=previous,
                hotDays=[t for t,b in history if b is not None],errors=errors,
                alerts={s:alert(history,s,raw["bars"].get(s,[])) for s in pool})
