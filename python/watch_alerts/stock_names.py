"""Resolve chat names without guessing a market or choosing the first search hit."""
import http.client
import os
import re
import unicodedata

from . import network, portfolio
from .store import now


class StockLookupError(ValueError):
    """A lookup issue safe to display in a private chat."""


def normalized(text):
    return "".join(unicodedata.normalize("NFKC", text).split()).upper()


def known_names(db):
    with db.tx():
        positions = portfolio.account(db)["positions"]
        watch = db.get("watch", {})
    return {s: row["name"] for source in (positions, watch)
            for s, row in source.items() if row.get("name")}


def label(symbol, name):
    return f"{name}（{symbol}）" if name else symbol


KEY="display:names:v1"
CODE=re.compile(r"(?<![A-Za-z0-9_])\d{6}\.(?:SH|SZ)(?![A-Za-z0-9_])")


def display(db,pool):
    cached=db.get(KEY,{})
    watch=db.get("watch",{})
    return {s:n for s in pool if (n:=cached.get(s) or watch.get(s,{}).get("name")) and n!=s}


def tick(db,at):
    """Only query the configured watchlists. Never send broker or ledger holdings."""
    from . import focus
    pool=sorted(set(focus.watch(db))|set(db.get("watch",{})))
    stamp=[str(at.date()),pool]
    if not pool or db.get(KEY+":stamp")==stamp:
        return
    names=db.get(KEY,{})
    fresh={}
    for i in range(0,len(pool),50):
        chunk=pool[i:i+50]
        result=network.fetch(db,at,"a-share/valuations/snapshot",dict(thscodes=",".join(chunk)))
        for row in result.get("item",[]):
            s=row.get("thscode")
            n=row.get("name")
            if s in chunk and isinstance(n,str) and n.isprintable() and 0<len(n.strip())<=40 and n.strip() not in (s,s[:6],"--"):
                fresh[s]=n.strip()
    for s in sorted(set(pool)-fresh.keys()):
        if s not in names:
            try:
                matches,_=search(db,s[:6])
                if s in matches:
                    fresh[s]=matches[s]
            except StockLookupError:
                break
    with db.tx():
        db.put(KEY,{s:fresh.get(s) or names[s] for s in pool if s in fresh or s in names})
        if all(s in fresh or s in names for s in pool):
            db.put(KEY+":stamp",stamp)
    if set(pool)-fresh.keys()-names.keys():
        raise ValueError("missing names")


def message(db,text):
    """Label only codes already present. Keep normal links and existing labels intact."""
    if not CODE.search(text):
        return text
    names=known_names(db)
    with db.tx():
        names={**db.get(KEY,{}),**names}
    def replace(m):
        s=m.group()
        name=names.get(s)
        if not name or name==s or text[:m.start()].rstrip(" （(").endswith(name):
            return s
        if m.start() and text[m.start()-1] in "（(" and text[m.end():m.end()+1] in ("）",")"):
            return s
        return label(s,name)
    return re.sub(r"https?://[^\s，。]+|"+CODE.pattern,replace,text)


def search(db, query):
    def fetch(text):
        return network.fetch(db, now(), "meta/tickers/search",
                             {"q": text, "asset_type": "a-share", "limit": 50})["item"]

    try:
        rows = fetch(query)
        # Several official names end with a full-width Ａ, e.g. 京东方Ａ.
        if not rows and re.fullmatch(r"[\u3400-\u9fff]{2,}A", query):
            rows = fetch(query[:-1] + "Ａ")
    except (network.RemoteError, OSError, http.client.HTTPException, ValueError, KeyError):
        raise StockLookupError("股票名称查询暂不可用，请稍后重试或使用完整股票代码。") from None
    matches = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("asset_type") != "a-share":
            continue
        try:
            symbol = portfolio.code(row.get("thscode"))
        except ValueError:
            continue
        name = row.get("name")
        if not isinstance(name, str) or not 0 < len(name.strip()) <= 40 or not name.isprintable():
            continue
        if query in normalized(name) or query == symbol[:6]:
            matches[symbol] = name.strip()
    return matches, len(rows) >= 50


def resolve(db, text, *, trade=False):
    query = normalized(text)
    known = known_names(db)
    try:
        symbol = portfolio.code(query)
    except ValueError:
        pass
    else:
        return symbol, known.get(symbol)

    if not re.fullmatch(r"[A-Z0-9*\u3400-\u9fff-]{2,40}", query):
        raise StockLookupError("请填写沪深 A 股名称或完整代码，例如 贵州茅台 或 600519.SH。")
    local = {s: name for s, name in known.items() if normalized(name) == query}
    if os.getenv("WATCH_LIVE") == "1" and (not local or trade):
        matches, truncated = search(db, query)
        # A user-edited label must not silently redirect a trade to another security.
        if local and any(s not in matches or normalized(matches[s]) != query for s in local):
            raise StockLookupError("本地名称与同花顺检索结果不一致，请核对后用完整股票代码记账。")
    elif local:
        matches, truncated = local, False
    else:
        raise StockLookupError("本地没有该名称。请开启同花顺取数或使用完整股票代码。")

    exact = {s: name for s, name in matches.items() if normalized(name) == query}
    choices = exact or matches
    if len(choices) == 1 and not truncated and (exact or not trade):
        return next(iter(choices.items()))
    if not choices:
        raise StockLookupError("没有找到该沪深 A 股，请核对股票名称或使用完整代码。")
    candidates = "、".join(label(s, name) for s, name in list(choices.items())[:5])
    if len(choices) > 5 or truncated:
        candidates += "等"
    hint = "记账请填写完整股票名称或代码" if trade else "请用完整股票名称或代码重发指令"
    raise StockLookupError(f"{hint}。候选：{candidates}。")
