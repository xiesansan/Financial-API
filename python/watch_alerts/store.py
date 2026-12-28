"""Small atomic SQLite transactions. Keep network I/O outside the lock."""
import json
import os
from hashlib import sha256
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from .request_cache import RequestCache

SH = timezone(timedelta(hours=8))


def now():
    return datetime.now(SH)


def dump(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


class Store:
    def __init__(self, path, notify=False):
        self.notify = notify
        self.channel = "feishu" if os.getenv("WATCH_FEISHU") == "1" else "ding"
        keys = (("FEISHU_APP_ID", "FEISHU_OPEN_ID") if self.channel == "feishu"
                else ("DING_APP_KEY", "DING_ROBOT_CODE", "DING_USER_ID", "DING_CORP_ID"))
        self.destination = sha256(dump([self.channel, *(os.getenv(k, "") for k in keys)]).encode()).hexdigest()
        self.lock = threading.RLock()
        self.history_lock = threading.Lock()
        self.market_cache = RequestCache()
        self.model_cache = RequestCache(capacity=32)
        self.conn = sqlite3.connect(path, check_same_thread=False, timeout=5)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS state(k TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS ledger(
                version INTEGER PRIMARY KEY, ref TEXT UNIQUE, ts INTEGER, entry TEXT, account TEXT);
            CREATE TABLE IF NOT EXISTS alerts(
                id INTEGER PRIMARY KEY, ts INTEGER, kind TEXT, body TEXT, version INTEGER,
                status TEXT, attempts INTEGER DEFAULT 0, retry INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS events(
                symbol TEXT, source TEXT, eid TEXT, ts INTEGER, payload TEXT,
                PRIMARY KEY(symbol, source, eid));
            CREATE INDEX IF NOT EXISTS by_symbol ON events(symbol,ts);
            CREATE TABLE IF NOT EXISTS inbox(mid TEXT PRIMARY KEY, command TEXT, status TEXT);
        """)
        with self.tx():
            # Never assign pre-migration pending messages to an unverified recipient.
            for table in ("alerts", "inbox"):
                fields = {r["name"] for r in self.conn.execute(f"PRAGMA table_info({table})")}
                if "destination" not in fields:
                    self.conn.execute(f"ALTER TABLE {table} ADD COLUMN destination TEXT")
            if "channel" not in {r["name"] for r in self.conn.execute("PRAGMA table_info(alerts)")}:
                self.conn.execute("ALTER TABLE alerts ADD COLUMN channel TEXT")
                self.conn.execute("UPDATE alerts SET channel='ding' WHERE status!='local'")

    def prepare_delivery(self):
        with self.tx():
            self.conn.execute("UPDATE alerts SET status='unknown' WHERE status='sending'")
            self.conn.execute("UPDATE alerts SET status='expired' WHERE status='pending' AND destination IS NOT ?",
                              (self.destination,))
            self.conn.execute("UPDATE inbox SET status='expired' WHERE status='new' AND destination IS NOT ?",
                              (self.destination,))

    def enqueue(self, mid, text):
        with self.tx():
            self.conn.execute("INSERT OR IGNORE INTO inbox(mid,command,status,destination) VALUES(?,?,'new',?)",
                              (mid, text, self.destination))

    @contextmanager
    def tx(self):
        with self.lock, self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            yield self

    def get(self, key, default=None):
        row = self.conn.execute("SELECT value FROM state WHERE k=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def put(self, key, value):
        self.conn.execute("INSERT OR REPLACE INTO state VALUES(?,?)", (key, dump(value)))

    def alert(self, kind, body, version=None):
        self.conn.execute(
            "INSERT INTO alerts(ts,kind,body,version,status,channel,destination) VALUES(?,?,?,?,?,?,?)",
            (int(now().timestamp()), kind, body, version, "pending" if self.notify else "local",
             self.channel if self.notify else None, self.destination if self.notify else None),
        )

    def events_between(self, symbol, start, end):
        return [json.loads(r[0]) for r in self.conn.execute(
            "SELECT payload FROM events WHERE symbol=? AND ts BETWEEN ? AND ? ORDER BY ts DESC,rowid DESC",
            (symbol, int(start.timestamp()), int(end.timestamp())))]

    def health(self, source, status):
        health = self.get("health", {})
        health[source] = {"at": now().isoformat(timespec="seconds"), "status": status}
        self.put("health", health)
