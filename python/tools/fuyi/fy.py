import os, time, subprocess, hashlib, fcntl, secrets, re
from pathlib import Path
from decimal import Decimal as D
from datetime import datetime, timezone, timedelta
import sys;sys.path.append(str(Path.home()/".local/lib/python3.10/site-packages"))
from PIL import ImageGrab
import openpyxl

base = Path(__file__).resolve().parent
rt = Path('/run/user') / str(os.getuid()) / 'fuyi'
libs = base.parent / 'ths-linux.IrEdqK94/runtime'
env = dict(DISPLAY=':96', XAUTHORITY=str(base/'auth'),
           LD_LIBRARY_PATH=str(libs/'usr/lib/x86_64-linux-gnu')+':'+str(libs/'lib/x86_64-linux-gnu'))
os.environ.update(env)
def check(ok):
    if not ok:
        raise ValueError('unverified')

def digest(b):
    return hashlib.sha256(b).hexdigest()[:20]

def x(*args):
    return subprocess.check_output([libs/'usr/bin/xdotool', *map(str,args)],
        env=env, timeout=4, stderr=subprocess.DEVNULL).decode().strip()

def match(*boxes):
    im = ImageGrab.grab(xdisplay=':96')
    check(im.size==(1366,900))
    return digest(b''.join(im.crop(box).tobytes() for box in boxes))

def client(w):
    pid = x('getwindowpid',w)
    check((Path('/proc')/pid/'exe').resolve()==base/'app/opt/apps/RichEZFast/RichEZFast')

def page():
    x('mousemove',1100,85)
    time.sleep(.35)
    w = x('search','--onlyvisible','--class','^RichEZFast$')
    check(w.isdigit())
    client(w)
    check('Position: 0,0 ' in x('getwindowgeometry',w))
    check('Geometry: 1067x800' in x('getwindowgeometry',w))
    if match((213,425,284,443),(918,427,986,444),(450,520,900,532))=="fb2669259e1ab8d31654" and match((205,741,485,765)) in ("e1ea34a9f1bfc710339d","c4ae350d8a2043ec8fee"): return 436
    check(match((213,491,284,509),(918,493,986,510),(450,586,900,598))=='e1b599d2c9e1f2a7d1f5')
    return 502

def rows(path):
    check(path.stat().st_size<2000000)
    book=openpyxl.load_workbook(path,data_only=True,read_only=True)
    try:
        check(len(book.worksheets)==1)
        return list(book.active.values)
    finally:
        book.close()

def position_rows(a):
    end = -1
    if a[-1][5] == '合计(含今日清仓)':
        check(not a[-1][0].strip() and not a[-1][6].strip())
        end = -2
    check(a[end][5] == '持仓合计' and not a[end][0].strip())
    check(len(a)+end > 8)
    return a[8:end]

def parse(path, start):
    a=rows(path)
    check(9<len(a)<2000 and digest(ascii((a[4],a[7])).encode())=='dcb5da7f6ea25b8b36af')
    check(a[2][1].isdigit() and a[2][1]==rows(base/'verify.xlsx')[2][1])
    t=datetime.strptime(a[3][1],'%Y-%m-%d %H:%M:%S').replace(tzinfo=timezone(timedelta(hours=8))).timestamp()
    check(start-1<=t<=time.time()+1 and time.time()-t<25)
    seen=set()
    items=[]
    total=D(0)
    details=position_rows(a)
    for r in details:
        code=r[0].strip()
        check(re.fullmatch('[0-9]{6}',code) and code not in seen)
        seen.add(code)
        qty,free,price,cost,mv=map(D,r[2:7])
        check(0<=free<=qty and qty==int(qty) and free==int(free))
        check(price>=0 and abs(qty*price-mv)<D('0.005'))
        total+=mv
        items.append(dict(code=code,name=r[1].strip(),shares=int(qty),available=int(free),
                          price=str(price),cost=str(cost),value=str(mv)))
    footer, market = D(a[8+len(details)][6]), D(a[5][5])
    if total != footer or total != market:
        # Intraday prices can update separately. Never export disputed amounts.
        check(total > 0 and max(abs(total-footer), abs(total-market))*100 < total)
        return dict(source='fuyi', asof=a[3][1], quantity_only=True,
                    positions=[{k:r[k] for k in ('code','name','shares','available')} for r in items])
    return dict(source='fuyi',asof=a[3][1],market=str(total),cash=str(D(a[5][1])),
                assets=str(D(a[5][4])),positions=items)

def query():
    if match((205,741,485,765))=="4f6ce5fff9aae908643f": return dict(source="fuyi",status="settlement")
    rt.mkdir(mode=0o700,exist_ok=True)
    check(rt.stat().st_uid==os.getuid() and not rt.stat().st_mode & 0o077)
    with (rt/'lock').open('a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        check(len(list(rt.glob('*.xlsx')))<2000)
        y=page()
        start=time.time()
        x('mousemove',943,y,'click',1)
        time.sleep(2)
        y=page()
        path=rt/(secrets.token_hex(10)+'.xlsx')
        check(not path.exists())
        x('mousemove',976,y,'click',1,'mousemove',1100,85)
        time.sleep(1)
        w=x('getwindowfocus')
        client(w)
        check('Geometry: 631x430' in x('getwindowgeometry',w))
        check(match((220,504,304,550),(754,505,824,551))=='29afd5692ed43df47eda')
        x('type','--delay',35,path)
        check(x('getwindowfocus')==w)
        x('key','Return')
        time.sleep(1.5)
        y=page()
        return parse(path,start)

if __name__=='__main__':
    import json
    print(json.dumps(query()))
