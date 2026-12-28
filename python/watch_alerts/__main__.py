"""Run from python/ with python -m watch_alerts."""
import argparse
import hmac
import json
import os
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import delivery, ding, feishu, scheduler, service
from .store import Store, dump


class LocalServer(ThreadingHTTPServer):
    # Windows SO_REUSEADDR can silently give two live servers the same address.
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def handler(db, token, dispatch=service.command):
    class LocalAPI(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send_json(self, status, result):
            # A Windows socket closed with an unread POST body can reset the
            # connection before the browser receives the rejection.
            if self.command == "POST" and status in (401, 403, 404):
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                    if 0 < size <= 65536:
                        self.connection.settimeout(0.5)
                        self.rfile.read(size)
                except (ValueError, OSError):
                    pass
            body = dump(result).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            if self.path != "/command":
                return self.send_json(404, {"error": "路由不存在"})
            if not hmac.compare_digest(self.headers.get("Authorization", "").encode(),
                                       ("Bearer " + token).encode()):
                return self.send_json(401, {"error": "未授权"})
            try:
                self.connection.settimeout(5)
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 65536:
                    return self.send_json(413, {"error": "请发送不超过 64 KB 的 JSON"})
                result = dispatch(db, json.loads(self.rfile.read(size)))
            except (ValueError, TypeError) as exc:
                return self.send_json(400, {"error": str(exc)[:120]})
            except Exception:
                return self.send_json(500, {"error": "服务异常，请检查本地状态"})
            self.send_json(200, result)

    return LocalAPI


def main():
    parser = argparse.ArgumentParser(description="个人持仓与行情服务")
    parser.add_argument("mode", choices=["serve", "command", "demo"])
    parser.add_argument("--db", default="data/watch-alerts.sqlite3")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if args.mode == "demo":
        from .demo import demo
        return demo()
    notify = args.mode == "serve" and (os.getenv("WATCH_DING") == "1" or os.getenv("WATCH_FEISHU") == "1")
    receive = args.mode == "serve" and os.getenv("WATCH_STREAM") == "1"
    if receive and not notify:
        parser.error("接收指令需同时启用 WATCH_DING")
    if args.mode == "serve":
        try:
            feishu.validate(os.environ)
        except ValueError as exc:
            parser.error(str(exc))
    if notify and os.getenv("WATCH_DING") == "1":
        for key in ["DING_APP_KEY", "DING_APP_SECRET", "DING_ROBOT_CODE", "DING_USER_ID",
                    *(["DING_CORP_ID"] if receive else [])]:
            if not os.getenv(key):
                parser.error("缺少 " + key)
    Path(args.db).parent.mkdir(parents=True, exist_ok=True)
    db = Store(args.db, notify)
    if args.mode == "command":
        try:
            print(dump(service.command(db, json.load(sys.stdin))))
        except (ValueError, TypeError) as exc:
            parser.error(str(exc))
        return

    token = os.getenv("WATCH_TOKEN", "")
    if len(token) < 24 or not token.isascii():
        parser.error("请设置至少 24 位随机 ASCII 字符的 WATCH_TOKEN")
    server = LocalServer(("127.0.0.1", args.port), handler(db, token))
    stop = start_workers(db, receive)
    print(f"本机服务 http://127.0.0.1:{args.port}/command", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()


def start_workers(db, receive):
    stop = threading.Event()
    tasks = []
    if os.getenv("WATCH_LIVE") == "1":
        tasks.extend([scheduler.prices, scheduler.news])
        if os.getenv("WATCH_AI") == "1" and os.getenv("WATCH_AI_BRIEF") == "1":
            tasks.append(scheduler.brief_analysis)
    if db.notify:
        sender = feishu.Sender() if db.channel == "feishu" else ding.Sender()
        db.prepare_delivery()
        tasks.append(lambda store, at: delivery.deliver(store, sender))
    if db.notify and db.channel == "feishu" and os.getenv("WATCH_FEISHU_STREAM") == "1":
        tasks.append(delivery.process)
        threading.Thread(target=feishu.stream, args=(db,), daemon=True).start()
    elif receive and db.channel == "ding":
        import dingtalk_stream
        tasks.append(delivery.process)
        threading.Thread(target=ding.stream, args=(db, dingtalk_stream), daemon=True).start()
    for task in tasks:
        threading.Thread(target=scheduler.loop, args=(db, task, stop), daemon=True).start()
    return stop


if __name__ == "__main__":
    main()
