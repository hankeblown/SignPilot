"""SQLite 历史账本：去重收益统计、连续签到 Streak、热力图数据与节省时间账本。"""
import datetime
import os
import sqlite3
import threading
import time
from contextlib import contextmanager

from . import DB_PATH, ensure_dirs
from .models import ALREADY, CLAIMED, OK_STATUSES


class Storage:
    def __init__(self, path: str = None):
        self.path = path or DB_PATH
        self._lock = threading.RLock()
        self._init_db()

    @contextmanager
    def _conn(self):
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        c = sqlite3.connect(self.path, timeout=15)
        c.row_factory = sqlite3.Row
        try:
            yield c
            c.commit()
        finally:
            c.close()

    def _init_db(self):
        with self._lock, self._conn() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS runs(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL, date TEXT NOT NULL,
                recipe_id TEXT NOT NULL, name TEXT, category TEXT,
                mode TEXT, status TEXT, message TEXT,
                amount INTEGER DEFAULT 0, verified INTEGER DEFAULT 0,
                duration_ms INTEGER DEFAULT 0
            )""")
            c.execute("CREATE INDEX IF NOT EXISTS idx_runs_date ON runs(date, recipe_id)")

    def record(self, recipe_id: str, name: str, category: str, mode: str, result):
        now = datetime.datetime.now()
        with self._lock, self._conn() as c:
            c.execute(
                "INSERT INTO runs(ts,date,recipe_id,name,category,mode,status,message,amount,verified,duration_ms) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (now.strftime("%Y-%m-%d %H:%M:%S"), now.strftime("%Y-%m-%d"),
                 recipe_id, name, category or "积分", mode, result.status,
                 result.message or "", int(result.amount or 0),
                 1 if result.verified else 0, int(result.duration_ms or 0)),
            )

    def recent(self, limit: int = 200):
        with self._conn() as c:
            rows = c.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def clear_history(self):
        with self._lock, self._conn() as c:
            c.execute("DELETE FROM runs")

    @staticmethod
    def _day_list(days: int):
        today = datetime.date.today()
        return [(today - datetime.timedelta(days=i)).isoformat() for i in range(days - 1, -1, -1)]

    def get_stats(self, minutes_per_platform: float = 1.5):
        """收益按 (日期, 平台) 取 MAX 去重，避免重复运行/查询把收益刷高。"""
        today = datetime.date.today().isoformat()
        ok_sql = "category='积分' AND status IN ('%s','%s')" % (CLAIMED, ALREADY)
        with self._conn() as c:
            today_amt = c.execute(
                f"SELECT COALESCE(SUM(mx),0) s FROM (SELECT MAX(amount) mx FROM runs WHERE {ok_sql} AND date=? GROUP BY recipe_id)",
                (today,)).fetchone()["s"]
            total_amt = c.execute(
                f"SELECT COALESCE(SUM(mx),0) s FROM (SELECT MAX(amount) mx FROM runs WHERE {ok_sql} GROUP BY date, recipe_id)"
            ).fetchone()["s"]
            total_runs = c.execute("SELECT COUNT(*) n FROM runs").fetchone()["n"]
            ok_rows = c.execute(f"SELECT DISTINCT date, recipe_id FROM runs WHERE {ok_sql}").fetchall()
            all_ok = c.execute("SELECT COUNT(*) n FROM runs WHERE status IN (?,?,?,?)", OK_STATUSES).fetchone()["n"]

        day_map = {}
        for r in ok_rows:
            day_map[r["date"]] = day_map.get(r["date"], 0) + 1
        days_set = sorted(day_map.keys())

        # 连续打卡：今天还没领时不算断签，从昨天往前算
        streak = 0
        cur = datetime.date.today()
        if cur.isoformat() not in day_map:
            cur -= datetime.timedelta(days=1)
        while cur.isoformat() in day_map:
            streak += 1
            cur -= datetime.timedelta(days=1)

        active_days = len(days_set)
        today_count = day_map.get(today, 0)
        minutes_saved = sum(cnt * float(minutes_per_platform) for cnt in day_map.values())
        rate = round(100.0 * all_ok / total_runs, 1) if total_runs else 100.0
        return {
            "today_amount": int(today_amt or 0),
            "total_amount": int(total_amt or 0),
            "total_runs": int(total_runs),
            "today_count": today_count,
            "active_days": active_days,
            "streak_days": streak,
            "minutes_saved": round(minutes_saved, 1),
            "hours_saved": round(minutes_saved / 60.0, 1),
            "success_rate": rate,
        }

    def heatmap(self, weeks: int = 14):
        days = self._day_list(weeks * 7)
        start = days[0]
        ok_sql = "category='积分' AND status IN ('%s','%s')" % (CLAIMED, ALREADY)
        with self._conn() as c:
            rows = c.execute(
                f"SELECT date, COUNT(DISTINCT recipe_id) n FROM runs WHERE date>=? AND {ok_sql} GROUP BY date",
                (start,)).fetchall()
        m = {r["date"]: r["n"] for r in rows}
        return [{"date": d, "count": m.get(d, 0)} for d in days]
