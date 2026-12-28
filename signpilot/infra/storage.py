"""SQLite 存储：schema 初始化、事务连接与迁移版本。"""
import os
import sqlite3
import threading
from contextlib import contextmanager

SCHEMA_VERSION = 1

_DDL = """
CREATE TABLE IF NOT EXISTS runs(
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT UNIQUE NOT NULL,
    ts TEXT NOT NULL,
    date TEXT NOT NULL,
    service_id TEXT NOT NULL,
    service_name TEXT,
    action TEXT,
    status TEXT,
    message TEXT,
    verified INTEGER DEFAULT 0,
    amount_real INTEGER DEFAULT 0,
    amount_estimated INTEGER DEFAULT 0,
    error_code TEXT DEFAULT '',
    detail TEXT DEFAULT '',
    duration_ms INTEGER DEFAULT 0,
    runner TEXT DEFAULT 'local',
    idempotency_key TEXT,
    prev_hash TEXT,
    receipt_hash TEXT,
    signature TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_runs_idem ON runs(idempotency_key) WHERE idempotency_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_runs_date ON runs(date, service_id);
CREATE TABLE IF NOT EXISTS audits(
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    actor TEXT,
    action TEXT,
    target TEXT,
    result TEXT,
    detail TEXT
);
CREATE TABLE IF NOT EXISTS consents(
    capability_id TEXT PRIMARY KEY,
    granted_at TEXT,
    scopes TEXT
);
CREATE TABLE IF NOT EXISTS meta(
    key TEXT PRIMARY KEY,
    value TEXT
);
"""


class Storage:
    def __init__(self, path: str):
        self.path = str(path)
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        self._lock = threading.RLock()
        self._init()

    @contextmanager
    def connect(self):
        with self._lock:
            conn = sqlite3.connect(self.path, timeout=15)
            conn.row_factory = sqlite3.Row
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def _init(self):
        with self.connect() as conn:
            conn.executescript(_DDL)
            conn.execute(
                "INSERT OR IGNORE INTO meta(key, value) VALUES('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )

    def meta_get(self, key: str, default: str = "") -> str:
        with self.connect() as conn:
            row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
            return row["value"] if row else default

    def meta_set(self, key: str, value: str):
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )
