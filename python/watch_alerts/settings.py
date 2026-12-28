"""Portal-only preferences. Persist outside the checkout and never return secrets."""
import ctypes
import importlib.util
import json
import os
import re
import sqlite3
from pathlib import Path

from marketdb.credentials import resolve_api_key
from . import feishu
from .portfolio import check
from .store import dump

FLAGS = ("WATCH_LIVE", "WATCH_AI", "WATCH_AI_BRIEF", "WATCH_DING", "WATCH_STREAM",
         "WATCH_FEISHU", "WATCH_FEISHU_STREAM")
PRIVATE = ("HITHINK_FINANCE_API_KEY", "DEEPSEEK_API_KEY", "OPENAI_API_KEY", "DING_APP_SECRET", "DING_APP_KEY",
           "FEISHU_APP_SECRET")
IDENTIFIERS = ("DING_ROBOT_CODE", "DING_USER_ID", "DING_CORP_ID", "FEISHU_APP_ID", "FEISHU_OPEN_ID")
MAX_CALLS = {"WATCH_DAILY_CALLS": 10000, "WATCH_QPS": 5}
DEFAULTS = {**{k: str(v) for k, v in MAX_CALLS.items()}, "WATCH_MONTHLY_YUAN": "10","WATCH_AI_PROVIDER":"deepseek"}
PROVIDERS={"deepseek":("DEEPSEEK_API_KEY","deepseek-flash"),"openai":("OPENAI_API_KEY","gpt-5-mini")}
_active_path=None


def model_options():
    # Pick up changes from the dedicated settings writer without restarting the workers.
    if _active_path:
        prefs=Settings(_active_path)
        return prefs.base|prefs.saved
    return os.environ
FIELDS = set(FLAGS + PRIVATE + IDENTIFIERS) | set(DEFAULTS)


def call_limit(name, values=None):
    values = os.environ if values is None else values
    raw = values.get(name, DEFAULTS[name])
    if not re.fullmatch(r"[1-9]\d{0,8}", raw):
        raise ValueError("请求上限须为正整数")
    return min(int(raw), MAX_CALLS[name])


def protect(data, encrypt):
    """Windows DPAPI, current-user scope and no interactive prompts."""
    if os.name != "nt":
        return data

    class Blob(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("ptr", ctypes.c_void_p)]

    raw = ctypes.create_string_buffer(data)
    inp = Blob(len(data), ctypes.cast(raw, ctypes.c_void_p))
    out = Blob()
    crypt = ctypes.windll.crypt32
    transform = crypt.CryptProtectData if encrypt else crypt.CryptUnprotectData
    if not transform(ctypes.byref(inp), None, None, None, None, 1, ctypes.byref(out)):
        raise OSError("系统密钥保护不可用")
    try:
        return ctypes.string_at(out.ptr, out.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(out.ptr))


def settings_path():
    if os.name == "nt":
        base = Path(os.getenv("LOCALAPPDATA") or Path.home() / "AppData/Local")
    else:
        base = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "watch-alerts" / "settings.sqlite3"


class Settings:
    def __init__(self, path=None):
        self.path = path or settings_path()
        self.saved = {}
        self.revision = ""
        # SQLite treats :memory: as a fresh database, even if a file has that name.
        if str(self.path) != ":memory:" and self.path.exists():
            conn = sqlite3.connect(self.path)
            try:
                conn.execute("BEGIN")
                row = conn.execute("SELECT value FROM settings WHERE id=1").fetchone()
                if row:
                    self.saved = json.loads(protect(row[0], False))
                version=conn.execute("SELECT value FROM settings WHERE id=2").fetchone()
                if version:
                    self.revision=version[0]
            finally:
                conn.close()
        self.base = {k: os.getenv(k, DEFAULTS.get(k, "")) for k in FIELDS}
        if not self.base["HITHINK_FINANCE_API_KEY"]:
            self.base["HITHINK_FINANCE_API_KEY"] = resolve_api_key() or ""
        self.has_stream = importlib.util.find_spec("dingtalk_stream") is not None
        self.has_feishu_stream = importlib.util.find_spec("lark_oapi") is not None

    def public(self):
        effective = self.base | self.saved
        for name in MAX_CALLS:
            effective[name] = str(call_limit(name, effective))
        return {
            "fields": {k: (v == "1" if k in FLAGS else v)
                       for k, v in effective.items() if k not in PRIVATE},
            "configured": {k: bool(effective[k]) for k in PRIVATE},
            "stream_ready": self.has_stream,
            "feishu_stream_ready": self.has_feishu_stream,
            "protected": os.name == "nt",
        }

    def apply(self):
        global _active_path
        _active_path=self.path if str(self.path)!=":memory:" else None
        for k, v in self.saved.items():
            if k in FIELDS:
                os.environ[k] = v
        if not self.has_stream or os.getenv("WATCH_DING") != "1":
            os.environ["WATCH_STREAM"] = "0"
        if not self.has_feishu_stream or os.getenv("WATCH_FEISHU") != "1":
            os.environ["WATCH_FEISHU_STREAM"] = "0"

    def save(self, patch):
        check(isinstance(patch, dict) and not set(patch) - FIELDS, "配置项无效")
        saved = self.saved.copy()
        for key, val in patch.items():
            if key in FLAGS:
                check(type(val) is bool, "开关值无效")
                saved[key] = "1" if val else "0"
                continue
            check(isinstance(val, str) and len(val) <= 1024, "配置值无效")
            val = val.strip()
            if key in PRIVATE and not val:
                continue
            check(not val or (val.isascii() and val.isprintable() and not re.search(r"\s", val)),
                  "凭据或编号不能含空格、中文或换行")
            saved[key] = feishu.app_id(val) if key == "FEISHU_APP_ID" and val else val
        if patch.get("WATCH_FEISHU") and not patch.get("WATCH_DING"):
            saved.update(WATCH_DING="0", WATCH_STREAM="0")
        if patch.get("WATCH_DING") and not patch.get("WATCH_FEISHU"):
            saved.update(WATCH_FEISHU="0", WATCH_FEISHU_STREAM="0")
        effective = self.base | saved
        for name, maximum in MAX_CALLS.items():
            limit = call_limit(name, effective)
            if name in patch:
                check(int(effective[name]) <= maximum, "每秒最多 5 次，每天最多 10000 次")
            saved[name] = str(limit)
        check(re.fullmatch(r"\d{1,6}(\.\d{1,2})?", effective["WATCH_MONTHLY_YUAN"]),
              "模型预算应为非负数，最多两位小数")
        if effective["WATCH_LIVE"] == "1":
            check(effective["HITHINK_FINANCE_API_KEY"], "启用行情前请填写同花顺 API Key")
        provider=effective["WATCH_AI_PROVIDER"]
        check(provider in PROVIDERS,"请选择支持的模型服务")
        if effective["WATCH_AI"] == "1":
            check(effective[PROVIDERS[provider][0]],"请先填写所选服务的 API Key")
        if effective["WATCH_AI_BRIEF"] == "1":
            check(effective["WATCH_AI"] == effective["WATCH_LIVE"] == "1", "自动简报需同时开启行情和模型")
        feishu.validate(effective)
        if effective["WATCH_FEISHU_STREAM"] == "1":
            check(self.has_feishu_stream, "接收飞书指令需要安装 lark-oapi")
        if effective["WATCH_DING"] == "1":
            check(all(effective[k] for k in ("DING_APP_KEY", "DING_APP_SECRET", "DING_ROBOT_CODE",
                                            "DING_USER_ID")), "请补齐钉钉应用凭据、机器人及接收人编号")
        if effective["WATCH_STREAM"] == "1":
            check(effective["WATCH_DING"] == "1" and effective["DING_CORP_ID"], "单聊指令需要推送开关和 Corp ID")
            check(self.has_stream, "接收指令需要安装 dingtalk-stream")
        blob = protect(dump(saved).encode(), True)
        if str(self.path) != ":memory:":
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            if os.name != "nt":
                self.path.touch(mode=0o600, exist_ok=True)
                self.path.chmod(0o600)
        conn = sqlite3.connect(self.path)
        try:
            with conn:
                conn.execute("CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY, value BLOB)")
                conn.execute("BEGIN IMMEDIATE")
                old=conn.execute("SELECT value FROM settings WHERE id=2").fetchone()
                check((old[0] if old else "")==self.revision or str(self.path)==":memory:",
                      "配置已变化，请重新加载后再保存")
                revision=os.urandom(12).hex()
                conn.execute("INSERT OR REPLACE INTO settings VALUES(1,?)", (blob,))
                conn.execute("INSERT OR REPLACE INTO settings VALUES(2,?)", (revision,))
        finally:
            conn.close()
        self.saved = saved
        self.revision=revision
