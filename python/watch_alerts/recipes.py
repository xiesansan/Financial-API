"""Public metadata to deterministic, inspectable hypotheses. Never execute source text."""
from html import unescape
import http.client
import json
import re
from urllib.parse import urlsplit
from xml.etree import ElementTree

PHASES=("偏强","过渡","偏弱")
SEARCH="https://api.crossref.org/works?rows=35&select=title,DOI,abstract&query.title="
FEEDS={
    "A股动量与反转":SEARCH+"Chinese+stock+market+momentum+reversal",
    "A股波动与趋势":SEARCH+"China+A+shares+stock+low+volatility+returns",
    "沪深最新研究":SEARCH+"Chinese+stock+market&sort=published&order=desc",
    "arXiv":"https://rss.arxiv.org/rss/q-fin.TR",
}
SEEDS=[
    ("A股动量与反转","中国 A 股动量效应的演变与反转","https://www.sciencedirect.com/science/article/pii/S0275531922002197"),
    ("A股波动与趋势","中国 A 股低波动效应","https://papers.ssrn.com/sol3/papers.cfm?abstract_id=3765625"),
    ("沪深最新研究","中国沪深指数均线和区间突破规则的盈利能力","https://arxiv.org/abs/1504.04254"),
]
RULES={"反转":r"reversal|mean.rever|oversold|relative strength index|\brsi\b",
       "突破":r"breakout|donchian|52.week high",
       "均线":r"moving average|\bsma\b|trend.follow",
       "强势":r"momentum|relative strength",
       "低波":r"low.volatility|minimum.variance|defensive equit"}


RULES.update(反转=RULES["反转"]+"|反转|超跌|均值回归",突破=RULES["突破"]+"|突破",
             均线=RULES["均线"]+"|均线|移动平均|趋势跟踪",强势=RULES["强势"]+"|动量|相对强度",
             低波=RULES["低波"]+"|低波动|最小方差|low.risk|volatility effect")


def domestic(title,summary=""):
    t=title+" "+summary[:1000]
    if re.search(r"港股|美股|加密货币|cryptocurrenc|hong kong|taiwan|commodity futures",title,re.I):
        return False
    return bool(re.search(r"A\s*股|沪深|上证|深证|中国股市|中国股票|CSI[ -]?(?:300|500|1000)\b|"
                          r"\b(?:shanghai|shenzhen) stock|\b(?:SSE|SZSE) (?:index|composite)|"
                          r"(?:china(?:'s|’s)?|chinese|mainland).{0,32}(?:stock|a.shares?|equit)|"
                          r"(?:stock market|equity market|stock returns?).{0,18}china\b",t,re.I))


def clean(value):
    return " ".join(re.sub("<[^>]*>"," ",unescape(value or "")).split())


def papers(name):
    url=urlsplit(FEEDS[name])
    conn=http.client.HTTPSConnection(url.hostname,timeout=18)
    try:
        conn.request("GET",url.path+("?"+url.query if url.query else ""),
                     headers={"User-Agent":"PersonalResearchReader/1.0"})
        r=conn.getresponse()
        if r.status!=200:
            raise ValueError("HTTP "+str(r.status))
        raw=r.read(1500001)
    finally:
        conn.close()
    if len(raw)>1500000 or b"<!ENTITY" in raw.upper():
        raise ValueError("size")
    if url.hostname=="api.crossref.org":
        for item in json.loads(raw)["message"]["items"]:
            title=(item.get("title") or [""])[0]
            yield clean(title),"https://doi.org/"+item["DOI"],clean(item.get("abstract"))
    else:
        doc=ElementTree.fromstring(raw)
        if doc.find("channel") is None:
            raise ValueError("expected RSS")
        for i in doc.findall(".//item")[:30]:
            link=(i.findtext("link") or "").strip()
            host=urlsplit(link).hostname
            if host and (host.removeprefix("www.")==url.hostname.removeprefix("www.") or
                         name=="arXiv" and host=="arxiv.org") and link.startswith("https://"):
                yield clean(i.findtext("title")),link,clean(i.findtext("description"))


def infer(title,summary):
    text=(title+" "+summary[:1600]).lower()
    if re.search(r"bitcoin|crypto|option pricing|football|particle|angular momentum",text):
        return
    family=next((k for t in (title.lower(),text) for k,p in RULES.items() if re.search(p,t)),None)
    if not family:
        return
    n=re.search(r"(?<!\d)([3-9]|1[0-9]|20)[ -]?(?:days?\b|日|天)",text)
    n=int(n[1]) if n else 5 if family=="反转" or "short-term" in text else 15
    stage="G" if re.search("trailing|momentum|trend.follow|breakout",text) else "B"
    stop=3 if n<=7 or "low volatility" in text else 5
    gate=bool(re.search("market.regime|bear market|market timing|risk.off",text))
    return dict(family=family,n=n,stage=stage,stop=stop,gate=gate)


def identity(spec):
    return "{family}{n}-{stage}-{stop}-{gate}".format(**spec).replace("True","1").replace("False","0")


def entry(rule,history,prices,signals,benchmark):
    if rule["phase"]!=signals["long"] or rule["gate"] and signals["short"] not in ("修复","上行"):
        return {}
    n=rule["n"]
    past=history[-n:]
    idx=prices[benchmark]/past[0][benchmark]-1
    ranked=[]
    for s,px in prices.items():
        if s==benchmark:
            continue
        series=[r[s] for r in past]
        change=px/series[0]-1
        amplitude=max(series)/min(series)-1
        chosen={"反转":(series[-1]<.96*series[0] and px>series[-1],-change),
                "突破":(px>max(series),change),
                "强势":(change>max(.01,idx+.02),change-idx),
                "低波":(0<change and amplitude<.06,-amplitude),
                "均线":(series[-1]<=sum(series)/n<px,change)}
        ok,score=chosen[rule["family"]]
        if ok:
            ranked.append((score,s))
    return {max(ranked)[1]:"买入"} if ranked else {}
