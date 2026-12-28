"""Signals computed from completed sessions only. Never extrapolate missing breadth."""
from datetime import date
from math import ceil, isfinite
from statistics import median


def mean(values, n, end):
    return sum(values[end-n:end])/n


def regimes(dates, prices):
    """Use two completed weekly observations. A short holiday week closes on rollover."""
    weekly = []
    week = None
    trend = "未知"
    long = "未知"
    result = {}
    for i, (day, price) in enumerate(zip(dates, prices), 1):
        current = date.fromisoformat(day)
        key = current.isocalendar()[:2]
        if week is not None and week != key and (not weekly or weekly[-1][0] != week):
            weekly.append((week, trend))
        week = key
        if i >= 200:
            slope = mean(prices, 60, i) - mean(prices, 60, i-20)
            gap = price - mean(prices, 200, i)
            trend = "偏强" if slope > 0 and gap > 0 else "偏弱" if slope < 0 and gap < 0 else "过渡"
        if current.weekday() == 4:
            weekly.append((key, trend))
        if len(weekly)>=2 and "未知" not in (weekly[-2][1],weekly[-1][1]):
            long = weekly[-1][1] if weekly[-1][1]==weekly[-2][1] else "过渡"
        short = "未知"
        if i>=25:
            avg = mean(prices,20,i)
            delta = avg - mean(prices,20,i-5)
            if price > avg and prices[i-2] <= mean(prices,20,i-1):
                short = "修复"
            elif price>avg and delta>0:
                short = "上行"
            elif price<avg and delta<0:
                short = "下行"
            else:
                short = "震荡"
        result[day] = (long,short)
    return result


def sentiment(records):
    """Rows are (sealed count, seal rate, two-board promotion rate, limit-down count)."""
    sample = records[-61:]
    if len(sample)<61 or any(not r or len(r)!=4 for r in sample):
        return "未知"
    for r in sample:
        if not all(type(x) in (int,float) and isfinite(x) and x>=0 for x in r):
            return "未知"
        if r[1]>1 or r[2]>1 or type(r[0])!=int or type(r[3])!=int:
            return "未知"
    prev = list(zip(*sample[:-1]))
    def quantile(col, q):
        return sorted(prev[col])[ceil(60*q)-1]
    up,seal,promotion,down = sample[-1]
    if down>quantile(3,.9) or all(sample[-3][i]>sample[-2][i]>sample[-1][i] for i in (0,1)):
        return "退潮"
    if up>quantile(0,.9) and promotion<median(prev[2]):
        return "过热"
    if min(prev[0][-5:])<=quantile(0,.2) and seal>median(prev[1]) and down<prev[3][-1]:
        return "修复"
    if all(sample[-1][j]>median(prev[j]) for j in range(3)):
        return "扩散"
    return "中性"


def sectors(dates, market, industries):
    """Only rank a complete comparison universe. Exclude unobservable days."""
    if len(dates)<61 or len(industries)<3:
        return {}
    end, m20, m60 = dates[-1],dates[-21],dates[-61]
    rows = {}
    for code, series in industries.items():
        if any(not series.get(d) for d in (end,m20,m60)):
            return {}
        rows[code] = {k:round(100*(series[end]/series[d]-market[end]/market[d]),6)
                      for k,d in (("ex20",m20),("ex60",m60))}
    order = sorted(rows, key=lambda k:(-rows[k]["ex20"],k))
    for rank, code in enumerate(order,1):
        row = rows[code]
        row.update(rank=rank, total=len(order),
                   strong=rank<=len(order)//3 and row["ex20"]>0 and row["ex60"]>=0)
    return rows


def ceiling(stage, signals):
    if stage in ("A","等权"):
        return 100
    if stage in ("B","G"):
        return 60
    limit = {"偏强":60,"偏弱":0,"过渡":30}.get(signals["long"],0)
    if stage!="C":
        limit = limit * {"上行":2,"修复":1,"震荡":1}.get(signals["short"],0)//2
    return limit


def reject(stage, signals, sector, style):
    if stage in ("E","F","H"):
        if sector not in signals["sectors"]:
            return "行业缺失"
        if not signals["sectors"][sector]["strong"]:
            return "行业偏弱"
    if stage in ("F","H"):
        if signals["mood"] in ("未知","退潮"):
            return "情绪"+signals["mood"]
        if signals["mood"]=="过热" and style!="回调买入":
            return "过热不追"
    return ""
