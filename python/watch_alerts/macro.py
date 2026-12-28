"""Gold research with lagged public observations and frozen forward decisions."""
import csv
import http.client
import math
import re
from bisect import bisect_right
from datetime import date, datetime, timedelta
import xml.etree.ElementTree as ET
from . import gold,store,activity

KEY="drivers:gold:v1"
FRED=dict(DTWEXBGS="usd",DEXCHUS="cny",DFEDTARU="fed",VIXCLS="vix")
LAGS=dict(real=1,short=1,long=1,usd=10,cny=10,fed=2,vix=2)


def get(host,path):
    c=http.client.HTTPSConnection(host,timeout=8)
    try:
        c.request("GET",path)
        r=c.getresponse()
        raw=r.read(4000001)
        if r.status!=200 or len(raw)>4000000:
            raise ValueError("source")
        return raw
    finally:
        c.close()


def parse_xml(raw,real):
    fields={"TC_10YEAR":"real"} if real else {"BC_2YEAR":"short","BC_10YEAR":"long"}
    data={k:{} for k in fields.values()}
    for entry in ET.fromstring(raw).findall("{*}entry"):
        row={x.tag.split("}")[-1]:x.text for x in entry.find(".//{*}properties")}
        d=date.fromisoformat(row["NEW_DATE"][:10]).isoformat()
        for field,k in fields.items():
            if row.get(field) and -10<float(row[field])<50:
                data[k][d]=float(row[field])
    if not all(data.values()):
        raise ValueError("missing yields")
    return data


def fred(start):
    raw=get("fred.stlouisfed.org","/graph/fredgraph.csv?id="+",".join(FRED)+"&cosd="+start)
    out={k:{} for k in FRED.values()}
    for row in csv.DictReader(raw.decode("utf-8-sig").splitlines()):
        d=date.fromisoformat(next(iter(row.values()))).isoformat()
        for name,k in FRED.items():
            if row.get(name) not in (None,"",".") and math.isfinite(float(row[name])):
                out[k][d]=float(row[name])
    if not any(out.values()):
        raise ValueError("FRED")
    return out


def board(k,raw,start,end):
    page=raw.decode("utf-8","replace")
    values={}
    if k=="fed":
        changes={}
        for year,table in re.findall(r"<h4>(20\d\d)</h4>(.*?)</table>",page,re.S):
            for row in re.findall(r"<tr[^>]*>(.*?)</tr>",table,re.S):
                cells=re.findall(r"<td[^>]*>(.*?)</td>",row,re.S)
                if len(cells)==4 and re.fullmatch(r"[\d.]+-[\d.]+",cells[-1].strip()):
                    try:
                        t=datetime.strptime(year+" "+cells[0].strip(),"%Y %B %d").date()
                        changes[t]=float(cells[-1].split("-")[-1])
                    except ValueError:
                        continue
        t=date.fromisoformat(start)
        last=None
        for d in sorted(changes):
            if d<t:
                last=changes[d]
        while t<=end:
            last=changes.get(t,last)
            if last is not None:
                values[str(t)]=last
            t+=timedelta(days=1)
    else:
        for s,v in re.findall(r"<th[^>]*>\s*(\d{1,2}-[A-Za-z]{3}-\d\d)\s*</th>\s*<td[^>]*>\s*([\d.]+)",page):
            day=datetime.strptime(s,"%d-%b-%y").date()
            if start<=str(day)<=str(end) and 0<float(v)<1000:
                values[str(day)]=float(v)
    if not values:
        raise ValueError("Fed")
    return {k:values}


def download(db,at,start):
    cache=db.get(KEY+":sources",{})
    jobs={"fred":lambda:fred(start)}
    for year in range(int(start[:4]),at.year+1):
        for real in (True,False):
            key=("real" if real else "nominal")+str(year)
            if key in cache and year<at.year and max(next(iter(cache[key].values())))>=str(year)+"-12-28":
                continue
            path=("/resource-center/data-chart-center/interest-rates/pages/xml?data=daily_treasury_"
                  +("real_" if real else "")+"yield_curve&field_tdr_date_value="+str(year))
            jobs[key]=lambda p=path,r=real:parse_xml(get("home.treasury.gov",p),r)
    failures=[]
    for k,job in jobs.items():
        try:
            for field,rows in job().items():
                cache.setdefault(k,{}).setdefault(field,{}).update(rows)
        except Exception:
            failures.append(k)
    for k,path in dict(usd="releases/h10/summary/jrxwtfb_nb.htm",cny="releases/h10/hist/dat00_ch.htm",
                       fed="monetarypolicy/openmarket.htm").items():
        if "fred" not in failures and cache.get("fred",{}).get(k):
            continue
        try:
            data=board(k,get("www.federalreserve.gov","/"+path),start,at.date())
            cache.setdefault("fred",{}).setdefault(k,{}).update(data[k])
        except Exception:
            failures.append(k)
    with db.tx():
        db.put(KEY+":sources",cache)
    data={}
    for group in cache.values():
        for field,rows in group.items():
            data.setdefault(field,{}).update(rows)
    return data,failures


def factors(series,days):
    index={k:sorted(v) for k,v in series.items()}
    out={}
    for day in days:
        dt=date.fromisoformat(day)
        x={}
        for k,dates in index.items():
            cutoff=str(dt-timedelta(days=LAGS[k]))
            i=bisect_right(dates,cutoff)-1
            if i<20 or dates[i]<str(dt-timedelta(days=LAGS[k]+6)):
                continue
            if dates[i-20]<str(dt-timedelta(days=LAGS[k]+40)):
                continue
            v=series[k][dates[i]]
            old=series[k][dates[i-20]]
            delta=(v/old-1)*100 if k in ("usd","cny") and old else v-old
            x[k]=dict(date=dates[i],value=v,delta=round(delta,4))
        score=0
        signal="缺数据"
        if "real" in x and "short" in x and x["real"]["date"]==x["short"]["date"]:
            for k,w,minchange in (("real",-2,.1),("short",-1,.15),("usd",-1,1),
                                  ("cny",1,1),("fed",-1,.25)):
                if k in x and abs(x[k]["delta"])>=minchange:
                    score+=w if x[k]["delta"]>0 else -w
            signal="顺风" if score>=2 else "逆风" if score<=-2 else "中性"
        out[day]=dict(signal=signal,score=score,values=x)
    return out


def compare(bars,model,live,rules):
    end=len(bars)
    split=121+(end-121)*2//3
    start=next((i for i in range(121,end) if bars[i-1][0] in live),end)
    def coverage(a,b,source):
        return round(100*sum(source.get(bars[i-1][0],{}).get("signal","缺数据")!="缺数据"
                             for i in range(a,b))/max(1,b-a),1)
    early_cov=coverage(121,split,model)
    late_cov=coverage(split,end,model)
    base=gold.replay(bars,split,end,"持有",1)["ret"]
    rows=[]
    for kind,n in rules:
        def run(a,b,filters=None,cost=1):
            return gold.replay(bars,a,b,kind,n,cost,filters)
        early=run(121,split,model)
        old=run(split,end)
        late=run(split,end,model)
        stress=run(split,end,model,2)
        forward=run(start,end,live)
        control=run(start,end)
        passed=(min(early_cov,late_cov)>=95 and min(early["trades"],late["trades"])>=6
                and early["ret"]>max(0,run(121,split)["ret"]) and late["ret"]>max(base,old["ret"])
                and stress["ret"]>max(0,run(split,end,None,2)["ret"])
                and max(early["dd"],late["dd"],stress["dd"])<=15)
        check=activity.gold_check(bars,early,late,forward)
        passed=passed and activity.eligible(check)
        rows.append(dict(key=kind+" "+str(n),activity=check,old=old["ret"],oldDD=old["dd"],ret=late["ret"],
                         early=early["ret"],dd=late["dd"],win=late["win"],trades=late["trades"],
                         stress=stress["ret"],passed=passed,live=forward["ret"],control=control["ret"],
                         fills=late["fills"]))
    return dict(rows=rows,base=base,split=bars[split][0],coverage=late_cov,earlyCoverage=early_cov,
                days=end-start,liveCoverage=coverage(start,end,live))


def tick(db,at):
    bars=db.get(gold.KEY+":bars",[])
    if len(bars)<650:
        return
    day=bars[-1][0]
    stamp=[day,str(at.date()),"activity"]
    if db.get(KEY+":stamp")==stamp:
        return
    data,failures=download(db,at,bars[0][0])
    model=factors(data,[b[0] for b in bars])
    frozen=db.get(KEY+":frozen",{})
    now=store.now()
    next_day=date.fromisoformat(day)+timedelta(days=1)
    while next_day.weekday()>4 or db.get("calendar:"+next_day.strftime("%Y%m%d")) is False:
        next_day+=timedelta(days=1)
    if day<=str(now.date()) and (now.date()<next_day or
            (now.date()==next_day and (now.hour,now.minute)<(9,30))):
        frozen.setdefault(day,dict(model[day],observed=now.isoformat(timespec="seconds")))
    # A missed pre-open observation cannot be recreated from later data.
    result=compare(bars,model,frozen,gold.RULES)
    with db.tx():
        if not db.get(KEY+":before-activity") and db.get(KEY):
            db.put(KEY+":before-activity",db.get(KEY))
        db.put(KEY+":frozen",frozen)
        db.put(KEY,dict(result,day=day,current=model[day],failures=failures,at=now.isoformat(timespec="seconds")))
        db.put(KEY+":stamp",stamp)
