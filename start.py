"""Launch the local portal. The child reloads its credentials on a settings change."""
import os
from pathlib import Path
import secrets
import subprocess
import sys


def main():
    env = dict(os.environ, WATCH_PORTAL_TOKEN=secrets.token_urlsafe(32))
    env.pop("WATCH_PORTAL_RELOADED", None)
    args = [sys.executable, "-X", "utf8", "-m", "watch_alerts.portal", *sys.argv[1:]]
    while True:
        with subprocess.Popen(args, cwd=Path(__file__).resolve().parent / "python", env=env) as child:
            try:
                result = child.wait()
            except KeyboardInterrupt:
                # Windows console signals are delivered to both processes.
                return 0
        if result != 75:
            return result
        env["WATCH_PORTAL_RELOADED"] = "1"


if __name__ == "__main__":
    status = main()
    if status and sys.platform == "win32" and sys.stdin and sys.stdin.isatty():
        # Preserve startup errors if this is a transient Explorer console.
        import ctypes
        pids = (ctypes.c_ulong * 4)()
        if ctypes.windll.kernel32.GetConsoleProcessList(pids, len(pids)) <= 2:
            input("Portal 启动失败，请查看上方提示。按回车关闭。")
    sys.exit(status)
