"""Local Windows launcher for a single interactive SSH login to the strategy viewer."""
import json
import os
import secrets
import subprocess
import threading
import time
import webbrowser

from watch_alerts import portal


class Desktop:
    def __init__(self):
        self.reload = threading.Event()
        self.latest = None
        self.disconnected = threading.Event()
        self.retry = threading.Event()

    def accept(self, line):
        value = json.loads(line)
        if not (isinstance(value, dict) and isinstance(value.get("registry"), list)
                and isinstance(value.get("time"), str)):
            raise ValueError("NAS 返回数据格式异常")
        self.latest = time.monotonic(), value

    def command(self, db, req):
        if req == {"action": "strategy_connect"}:
            if self.disconnected.is_set():
                self.retry.set()
                raise ValueError("已请求重新连接，请在 Windows SSH 窗口完成登录")
            req = {"action": "strategy_status"}
        if req != {"action": "strategy_status"}:
            raise ValueError("此入口仅可查看策略状态")
        if self.disconnected.is_set():
            raise ValueError("SSH 会话已断开，请点击「连接 NAS」")
        if not self.latest:
            raise ValueError("请在 Windows SSH 窗口完成登录")
        when, result = self.latest
        if time.monotonic() - when > 25:
            raise ValueError("已超过 25 秒未收到 NAS 响应")
        return result


def stream(host, viewer, on_ready):
    # Inherit the console for OpenSSH's own password prompt. No credentials enter Python.
    remote = ("cd ~/.local/share/watch-alerts && export PYTHONPATH=current/python && "
              "while python3 -B -m watch_alerts.strategy_view --snapshot; do sleep 10; done")
    command = ["ssh", "-T", "-o", "StrictHostKeyChecking=yes",
               "-o", "ConnectTimeout=7", "-o", "ForwardAgent=no",
               "-o", "ClearAllForwardings=yes", "-o", "ServerAliveInterval=10",
               "-o", "ServerAliveCountMax=2", "--", host, remote]
    viewer.latest = None
    viewer.disconnected.clear()
    try:
        with subprocess.Popen(command, stdout=subprocess.PIPE) as process:
            try:
                first = True
                for line in process.stdout:
                    viewer.accept(line)
                    if first:
                        on_ready()
                        first = False
            finally:
                if process.poll() is None:
                    process.terminate()
    finally:
        viewer.disconnected.set()


def main():
    host = os.environ["WATCH_NAS_SSH"]
    viewer = Desktop()
    token = secrets.token_urlsafe(32)
    handler = portal.portal_handler(None, token, viewer)
    with portal.LocalServer(("127.0.0.1", 0), handler) as server:
        url = f"http://127.0.0.1:{server.server_port}/?view=strategy#{token}"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        opened = False

        def ready():
            nonlocal opened
            print("已收到 NAS 策略数据。请保持此窗口打开，按 Ctrl+C 退出。", flush=True)
            if not opened:
                opened = webbrowser.open_new_tab(url)

        try:
            while True:
                print("正在连接 NAS。若 SSH 提示输入密码，请使用 Ubuntu 登录密码，输入时不会回显。", flush=True)
                try:
                    stream(host, viewer, ready)
                except (OSError, ValueError):
                    print("无法读取 NAS 端的策略数据，请检查 SSH 和工作台版本。")
                print("连接已结束。请在 Portal 点击「连接 NAS」重试，按 Ctrl+C 退出。",flush=True)
                if not opened:
                    opened = webbrowser.open_new_tab(url)
                while not viewer.retry.wait(1):
                    pass
                viewer.retry.clear()
        except (EOFError, KeyboardInterrupt):
            pass
        finally:
            server.shutdown()


if __name__ == "__main__":
    main()
