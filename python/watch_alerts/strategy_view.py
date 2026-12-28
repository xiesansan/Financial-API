"""Read-only desktop view. Only aggregate strategy information crosses SSH."""
import argparse
import json
import os
import secrets
import sqlite3
import subprocess
import threading
from pathlib import Path

from . import portal, store


class ReadOnly:
    get = store.Store.get

    def __init__(self, conn):
        self.conn = conn


def snapshot():
    uri = "file:ledger/watch-alerts.sqlite3?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=2)
    try:
        conn.execute("BEGIN")
        return portal.strategy_status(ReadOnly(conn))
    finally:
        conn.close()


class Viewer:
    def __init__(self, host, identity=None):
        self.host = host
        self.identity = identity
        self.reload = threading.Event()
        self.opened = threading.Event()

    def command(self, db, req):
        from . import model_config
        if isinstance(req,dict) and req.get("action") in model_config.ACTIONS:
            return self.models(req)
        if req not in ({"action": "strategy_status"}, {"action": "strategy_connect"}):
            raise ValueError("此入口仅可查看策略状态")
        self.opened.set()
        # Each read starts an independent, bounded SSH session. There is no
        # persistent child process that can remain stuck on a password prompt.
        options = []
        remote = ("cd ~/.local/share/watch-alerts && "
                  "PYTHONPATH=current/python python3 -B -m watch_alerts.strategy_view --snapshot")
        if self.identity:
            options = ["-o", "IdentitiesOnly=yes", "-o", "IdentityAgent=none",
                       "-o", "ControlPath=none", "-i", self.identity]
            remote = "watch-portal-snapshot"
        try:
            result = subprocess.run(
                ["ssh", "-T", "-n", *options, "-o", "StrictHostKeyChecking=yes", "-o", "BatchMode=yes",
                 "-o", "ConnectTimeout=5", "-o", "ForwardAgent=no", "-o", "ClearAllForwardings=yes",
                 "--", self.host, remote],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                timeout=8, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError:
            raise ValueError("本机无法启动 OpenSSH 客户端")
        except subprocess.TimeoutExpired:
            raise ValueError("NAS 响应超时，请检查局域网或 VPN")
        if result.returncode:
            reason = result.stderr.lower()
            if b"host key verification failed" in reason or b"host identification has changed" in reason:
                raise ValueError("NAS 主机身份校验失败，请先核实主机密钥")
            if b"permission denied" in reason or b"identity file" in reason:
                raise ValueError("NAS 拒绝认证，请检查本机专用密钥和 NAS 的只读授权")
            if result.returncode == 255:
                raise ValueError("无法连接 NAS，请检查局域网或 VPN 和 SSH 服务")
            raise ValueError("NAS 已响应，但读取策略快照失败")
        try:
            data = json.loads(result.stdout)
            if isinstance(data, dict) and "registry" in data and "time" in data:
                if data.get("pulse") and "preopen" not in data["pulse"]:
                    from . import preopen
                    data["pulse"]["preopen"] = preopen.preview(data)
                return data
        except ValueError:
            pass
        raise ValueError("NAS 返回格式异常")

    def models(self,req):
        from . import model_config
        model_config.validate(req)
        identity=Path.home()/".ssh"/"watch_models_ed25519"
        if not identity.exists():
            raise ValueError("未配置模型专用通道")
        if not self.host or self.host!=os.environ.get("WATCH_MODEL_NAS_SSH"):
            raise ValueError("模型通道仅支持已绑定的 NAS")
        try:
            result=subprocess.run(["ssh","-T","-o","StrictHostKeyChecking=yes","-o","BatchMode=yes",
                "-o","ConnectTimeout=5","-o","IdentitiesOnly=yes","-o","ForwardAgent=no",
                "-o","IdentityAgent=none","-o","ControlPath=none","-o","ClearAllForwardings=yes",
                "-i",str(identity),"--",self.host,"watch-model-settings"],
                input=json.dumps(req,ensure_ascii=False).encode(),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                timeout=18,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            if not result.returncode:
                answer=json.loads(result.stdout)
                if isinstance(answer,dict) and "error" not in answer:
                    return answer
        except (OSError,ValueError,subprocess.TimeoutExpired):
            pass
        raise ValueError("NAS 模型配置请求未完成，请重新加载并核对密钥、模型权限或通道状态")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--snapshot", action="store_true")
    parser.add_argument("--host", default=os.getenv("WATCH_NAS_SSH"))
    parser.add_argument("--identity", help="指定受限策略快照密钥文件")
    args = parser.parse_args()
    if args.snapshot:
        data = snapshot()
        data["online"] = subprocess.run(
            ["systemctl", "--user", "is-active", "--quiet", "watch-alerts"],
            timeout=2, stderr=subprocess.DEVNULL).returncode == 0
        print(json.dumps(data, ensure_ascii=True, allow_nan=False))
        return
    if not args.host:
        parser.error("请指定 NAS 的 SSH 地址")
    token = secrets.token_urlsafe(32)
    viewer = Viewer(args.host, args.identity)
    handler = portal.portal_handler(None, token, viewer)
    with portal.LocalServer(("127.0.0.1", 0), handler) as server:
        url = f"http://127.0.0.1:{server.server_port}/?view=strategy#{token}"
        print("正在打开策略仓库。保持此窗口运行，按 Ctrl+C 退出。", flush=True)
        threading.Thread(target=portal.open_browser, args=(url, viewer.opened), daemon=True).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
