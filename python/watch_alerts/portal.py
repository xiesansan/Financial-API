"""Loopback-only web console. Only static assets are accessible without a bearer token."""
import argparse
import os
import secrets
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

from .__main__ import LocalServer, handler, start_workers
from . import advice, broker, cycle_lab, feishu, library, paper, portfolio, reopen, research, service
from .settings import Settings
from .store import Store, now

ROOT = Path(__file__).parent / "web"
ASSETS = {"/": ("index.html", "text/html"), "/portal.css": ("portal.css", "text/css"),
          "/portal.js": ("portal.js", "text/javascript"),
          "/?view=strategy": ("index.html", "text/html")}


def strategy_status(db):
    """Authenticated research data includes public bars and simulated fills only."""
    from . import cycle_engine as engine, evolution, focus, pulse, stock_names
    pool=sorted(focus.watch(db))
    lab=db.get(cycle_lab.KEY,{})
    state=db.get(evolution.KEY,{})
    signal=evolution.published(db)
    active=signal.get("model") if signal.get("pool")==pool and signal.get("day")==lab.get("day") else None
    rows=[]
    def include(group,tag):
        regular,double=group
        for a,b in zip(regular["accounts"][:-1],double["accounts"][:-1],strict=True):
            uid=[regular.get("serial",0),a["stage"],a["config"]]
            x=engine.summary(a)
            inactive=any(t.get("activity",{}).get("missed") for t in (a,b))
            rows.append(dict(tag=tag,code=a["stage"],config=a["config"],days=x["days"],
                             activity=x.get("activity"),status="半年无成交" if inactive else "生产" if active and active["id"]==uid else x["mode"] if x["mode"]!="正常" else "前向模拟",
                             ret=x["ret"],stress=engine.summary(b)["ret"],dd=x["drawdown"],
                             win=x["win"],trades=x["trades"]))
    aligned=lab.get("pool")==pool and "stress" in lab
    if aligned:
        include([lab,lab["stress"]],"基础")
        if state.get("pool")==pool and state.get("day")==lab["day"]:
            for pair in state.get("groups",[]):
                include(pair,"第 "+str(pair[0]["serial"])+" 代")
    panel=library.panel(db)
    if panel:
        for key in ("pool","events"):
            panel.pop(key,None)
        if panel.get("model"):
            panel["model"]={"id":panel["model"]["id"]}
    health=db.get("health",{}).get("cycles",{})
    lines=db.get(library.CHART)
    if not aligned or not lines or sorted(lines["prices"])!=pool or lines["window"]["end"]!=lab["day"]:
        lines=None
    clock=now()
    from . import session_review, pilot
    minute=pulse.panel(db,clock,pool)
    minute["postclose"]=session_review.panel(db)
    minute["expected"]=pulse.market.trading(clock) and db.get("calendar:"+clock.strftime("%Y%m%d")) is True
    minute["series"]=[]
    if minute["last"]:
        for slot in (571,575,585,600,660,781,840,890):
            point=db.get(pulse.KEY+":minute:"+minute["last"][:10]+":"+str(slot))
            if point and point["pool"]==pool:
                minute["series"].append([point["time"][11:16],point["phase"],point["up"],point["down"],
                                         next((x["code"] for x in point["rows"] if x["group"]=="强势"),None)])
    drivers=db.get("drivers:cn:v1",{})
    macro=db.get("drivers:gold:v1",{})
    if not aligned or drivers.get("pool")!=pool or drivers.get("day")!=lab["day"]:
        drivers=None
    players=db.get("drivers:players:v1",{})
    if not drivers or players.get("pool")!=pool or players.get("day")!=lab["day"] or players.get("baseAt")!=drivers["at"]:
        players=None
    if macro.get("day")!=db.get("gold:v1:panel",{}).get("day"):
        macro=None
    unified=None
    if aligned and signal.get("market") and signal.get("pool")==pool and signal.get("day")==lab["day"]:
        from .unified import resolve
        from . import preopen
        plan=preopen.plan(db,clock,signal,pool)
        frozen=db.get(session_review.KEY+":plan:"+str(clock.date())) if plan and plan["confirmed"] else None
        if frozen and sorted(r["code"] for r in frozen["rows"])!=pool:
            plan=None
        minute["preopen"]=(frozen or plan) if plan else None
        unified={k:signal[k] for k in ("at","start","days","checked","rank","qualified","trials","day")}
        unified.update(rows=resolve(signal,minute["data"]),market={k:v for k,v in signal["market"].items() if k!="rows"})
        if signal.get("pilot"):
            unified["pilot"]={k:v for k,v in signal["pilot"].items() if k!="pending"}
            unified["reference"]=resolve(pilot.reference(signal),minute["data"])
    return dict(time=clock.isoformat(timespec="seconds"),pulse=minute,count=len(pool),day=lab.get("day") if aligned else None,
                unified=unified,
                drivers=drivers,macro=macro or None,archive=db.get("drivers:archive:v1:status"),
                players=players,failures=[s for s in ("cn","gold","players","archive","unified")
                    if db.get(("drivers:" if s!="unified" else "")+s+":v1:job",{}).get("ok") is False],
                names=stock_names.display(db,pool),gold=db.get("gold:v1:panel"),chart=lines,
                cycles=health.get("status"),checked=health.get("at"),
                registry=rows,active=active.get("id") if active and aligned else None,
                library=panel,source=db.get("focus",{}).get("time"))


def dashboard(db):
    from . import stock_names
    with db.tx():
        return {"status": service.status(db), "watch": db.get("watch", {}),
                "names":stock_names.display(db,portfolio.symbols(db)),
                "quotes": {s: db.get("quote:" + s) for s in portfolio.symbols(db)},
                "portfolio": portfolio.review(db),
                "broker": broker.view(db, now()) if broker.CONFIG.is_file() else None,
                "brokerHistory": db.get("broker:history", {}) if broker.CONFIG.is_file() else {},
                "research": research.panel(db) if broker.CONFIG.is_file() else None,
                "paper": paper.panel(db) if paper.ENABLED.is_file() else None,
                "cycles": cycle_lab.panel(db) if cycle_lab.ENABLED.is_file() else None,
                "advice": advice.panel(db,now()),
                "strategies": strategy_status(db),
                "alerts": [dict(r) for r in db.conn.execute(
                    "SELECT id,ts,kind,body,status,channel FROM alerts ORDER BY id DESC LIMIT 50")]}


class Console:
    def __init__(self, settings):
        self.settings = settings
        self.reload = threading.Event()
        self.opened = threading.Event()
        self.version = secrets.token_hex(8)
        self.lock = threading.Lock()

    def command(self, db, req):
        if not isinstance(req, dict):
            raise ValueError("无效请求")
        from . import model_config
        if req.get("action") in model_config.ACTIONS:
            with self.lock:
                if str(self.settings.path)!=":memory:":
                    current=Settings(self.settings.path)
                    if current.revision!=self.settings.revision:
                        self.version=secrets.token_hex(8)
                    self.settings=current
                answer=model_config.command(req,self.settings)
                if req["action"]=="model_save":
                    self.version=secrets.token_hex(8)
                return answer
        if req.get("action") == "fuyi_positions":
            return broker.refresh(db)
        if req.get("action") == "research_refresh":
            return research.request(db)
        if req.get("action") == "dashboard":
            result = dashboard(db)
            self.opened.set()
            return result
        if req.get("action")=="strategy_status":
            with db.tx():
                return strategy_status(db)
        if req.get("action") == "settings":
            if str(self.settings.path)!=":memory:":
                current=Settings(self.settings.path)
                if current.revision!=self.settings.revision:
                    self.version=secrets.token_hex(8)
                    self.settings=current
            return {**self.settings.public(), "version": self.version}
        if req.get("action") == "test_feishu":
            if not db.notify or db.channel != "feishu" or self.reload.is_set() or req.get("version") != self.version:
                raise ValueError("请先保存并启用飞书推送")
            with db.tx():
                db.alert("连接测试", "自选观察台已连接飞书机器人。这是一条测试消息。")
            return {"queued": True}
        if req.get("action") == "save_settings":
            with self.lock:
                if self.reload.is_set() or req.get("version") != self.version:
                    raise ValueError("服务配置已更改，请刷新后重试")
                previous = self.settings.public()["fields"]
                changes = req.get("values", {})
                if isinstance(changes, dict) and any(previous[k] and k in changes and changes[k] != previous[k]
                        for k in ("DING_USER_ID", "DING_ROBOT_CODE", "DING_CORP_ID")):
                    with db.tx():
                        pending = db.conn.execute(
                            "SELECT 1 FROM alerts WHERE status IN ('pending','sending') LIMIT 1").fetchone()
                        if pending:
                            raise ValueError("还有待发消息，暂不能切换钉钉接收目标")
                self.settings.save(changes)
                self.reload.set()
                return {"saved": True}
        return service.command(db, req)


def portal_handler(db, token, console):
    class PortalAPI(handler(db, token, console.command)):
        def end_headers(self):
            self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; "
                             "base-uri 'none'; object-src 'none'; form-action 'none'")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            super().end_headers()

        def valid_host(self):
            return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

        def do_GET(self):
            if not self.valid_host() or self.path not in ASSETS:
                return self.send_error(404)
            filename, mime = ASSETS[self.path]
            data = (ROOT / filename).read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            origin = self.headers.get("Origin")
            if not self.valid_host() or (origin and origin != "http://" + self.headers["Host"]):
                return self.send_json(403, {"error": "拒绝跨站请求"})
            super().do_POST()
            if console.reload.is_set():
                self.wfile.flush()
                self.server.shutdown()

    return PortalAPI


def open_browser(link, opened):
    """Consider the portal open only after an authenticated dashboard request."""
    def default_browser():
        try:
            webbrowser.open_new_tab(link)
        except (OSError, webbrowser.Error):
            pass

    # The Windows URL association may block or report success without a visible tab.
    threading.Thread(target=default_browser, daemon=True).start()
    if opened.wait(5):
        return
    if sys.platform == "win32":
        for folder in ("ProgramFiles(x86)", "ProgramFiles"):
            root = os.getenv(folder)
            if not root:
                continue
            edge = Path(root) / "Microsoft/Edge/Application/msedge.exe"
            if edge.is_file():
                try:
                    print("默认浏览器尚未加载页面，尝试在 Edge 中打开。", flush=True)
                    subprocess.Popen([str(edge), "--new-window", link])
                except OSError:
                    continue
                break
    if not opened.wait(6):
        print("尚未检测到页面连接，请把启动窗口中的完整本机链接复制到浏览器。", flush=True)


def main():
    parser = argparse.ArgumentParser(description="自选股与持仓监控 Portal")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--db", default="data/watch-alerts.sqlite3", type=Path)
    args = parser.parse_args()
    token = os.environ.pop("WATCH_PORTAL_TOKEN", None)
    if not token:
        parser.error("请从仓库根目录运行 py start.py")
    reloaded = bool(os.getenv("WATCH_PORTAL_RELOADED"))
    if not args.no_browser and not reloaded and reopen.request(args.port, args.db):
        print("Portal 已在运行，已请求原服务重新打开页面。", flush=True)
        return 0
    try:
        settings = Settings()
    except Exception:
        parser.error("无法读取用户配置，请使用原 Windows 账户并检查本机配置文件权限")
    settings.apply()
    args.db.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        feishu.validate(os.environ)
    except ValueError as exc:
        parser.error(str(exc))
    try:
        # Reserve the port before opening the ledger or starting any workers.
        server = LocalServer(("127.0.0.1", args.port), None)
    except OSError:
        parser.error(f"端口 {args.port} 不可用。如果旧版 Portal 正在运行，请在旧窗口按 Ctrl+C 停止后重试。")
    with server:
        return serve(server, args, settings, token, reloaded)


def serve(server, args, settings, token, reloaded):
    db = Store(args.db, os.getenv("WATCH_DING") == "1" or os.getenv("WATCH_FEISHU") == "1")
    console = Console(settings)
    server.RequestHandlerClass = portal_handler(db, token, console)
    stop = start_workers(db, os.getenv("WATCH_STREAM") == "1")
    broker.start(db, stop)
    research.start(db, stop)
    advice.start(db, stop)
    paper.start(db, stop)
    cycle_lab.start(db, stop)
    url = f"http://127.0.0.1:{server.server_port}/"
    link = url + "#" + token

    def show():
        console.opened.clear()
        open_browser(link, console.opened)

    try:
        if not args.no_browser:
            reopen.listen(server.server_port, args.db, stop, show)
        if not reloaded:
            print("本机 Portal 已启动。按 Ctrl+C 退出。", flush=True)
            print("手动打开请复制下面的完整链接（含本机管理权限，请勿分享）。", flush=True)
            print(link, flush=True)
            if not args.no_browser:
                threading.Thread(target=show, daemon=True).start()
        else:
            print("配置已生效。", flush=True)
        server.serve_forever(poll_interval=0.1)
    except KeyboardInterrupt:
        return 0
    finally:
        stop.set()
    return 75 if console.reload.is_set() else 0


if __name__ == "__main__":
    sys.exit(main())
