"""SQLite 存储：schema 初始化、事务连接与迁移版本。"""
import os
import sqlite3
import threading
from contextlib import contextmanager

SCHEMA_VERSION = 4

# 迁移目标：每张表必须存在的列；旧库缺列时自动 ALTER TABLE 补齐（只增不减，幂等）
_EXPECTED_COLUMNS = {
    "runs": [
        ("runner", "TEXT DEFAULT 'local'"),
        ("idempotency_key", "TEXT"),
        ("prev_hash", "TEXT"),
        ("receipt_hash", "TEXT"),
        ("signature", "TEXT"),
        ("duration_ms", "INTEGER DEFAULT 0"),
        ("detail", "TEXT DEFAULT ''"),
    ],
    "audits": [
        ("actor", "TEXT"),
        ("target", "TEXT"),
        ("result", "TEXT"),
        ("detail", "TEXT"),
    ],
    "consents": [
        ("scopes", "TEXT"),
        ("granted_at", "TEXT"),
    ],
}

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
CREATE INDEX IF NOT EXISTS idx_runs_service_time ON runs(service_id, ts DESC, seq DESC);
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
CREATE TABLE IF NOT EXISTS check_samples(
    day TEXT NOT NULL,
    service_id TEXT NOT NULL,
    outcome TEXT NOT NULL CHECK(outcome IN ('success','failure','skipped')),
    duration_ms INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_check_samples_day ON check_samples(day, service_id);
CREATE TABLE IF NOT EXISTS status_cache(
    service_id TEXT PRIMARY KEY,
    revision TEXT NOT NULL,
    checked_at TEXT NOT NULL,
    status TEXT NOT NULL,
    error_code TEXT NOT NULL,
    hold_at TEXT NOT NULL,
    hold_status TEXT NOT NULL,
    hold_error TEXT NOT NULL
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
            self._migrate(conn)

    def _migrate(self, conn):
        """读取并推进 schema_version；旧库按列清单幂等补列。"""
        row = conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
        try:
            current = int(row["value"]) if row else 0
        except Exception:
            current = 0
        for table, cols in _EXPECTED_COLUMNS.items():
            try:
                existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
            except Exception:
                existing = set()
            for name, decl in cols:
                if name not in existing:
                    try:
                        conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
                    except Exception:
                        pass
        if current < SCHEMA_VERSION:
            conn.execute(
                "INSERT INTO meta(key, value) VALUES('schema_version', ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (str(SCHEMA_VERSION),),
            )

    def schema_version(self) -> int:
        try:
            return int(self.meta_get("schema_version", "0") or 0)
        except Exception:
            return 0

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
