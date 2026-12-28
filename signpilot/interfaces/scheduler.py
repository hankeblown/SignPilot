"""每日多时间点定时调度：持久化防重复触发、错过补跑（只补最近一个槽位，防轰炸）与下次执行预览。"""
import datetime
import json
import os
import threading

from ..core import timeutil


def parse_times(cfg: dict) -> list:
    raw = cfg.get("schedule_times")
    if raw is None or str(raw).strip() == "":
        raw = cfg.get("schedule_time") or "09:05"
    if isinstance(raw, list):
        parts = [str(x).strip() for x in raw]
    else:
        parts = str(raw).replace("，", ",").replace("、", ",").split(",")
    out = []
    for p in parts:
        if not p:
            continue
        seg = p.strip().split(":")
        if len(seg) >= 2 and seg[0].isdigit() and seg[1].isdigit():
            h, m = int(seg[0]), int(seg[1])
            if 0 <= h <= 23 and 0 <= m <= 59:
                norm = f"{h:02d}:{m:02d}"
                if norm not in out:
                    out.append(norm)
    return sorted(out)


def _minutes(hhmm: str) -> int:
    return int(hhmm[:2]) * 60 + int(hhmm[3:])


class RefreshReminders:
    """Opt-in local reminders, independent of scheduled claims and webhooks."""

    def __init__(self, runtime, notify):
        self.runtime = runtime
        self.notify = notify

    def check_once(self, now):
        rt = self.runtime
        if rt.demo:
            return
        candidates = {}
        for cap in rt.registry.list():
            hhmm = cap.raw.get("refresh_at") or getattr(cap, "refresh_at", "")
            if not cap.enabled or not hhmm:
                continue
            offset = timeutil.resolve_offset(cap, rt.settings)
            local = timeutil.now_in(offset, now.astimezone())
            hour, minute = map(int, hhmm.split(":"))
            slot = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if slot > local:
                slot -= datetime.timedelta(days=1)
            if local - slot < datetime.timedelta(minutes=5):
                candidates[cap.id] = slot.isoformat()
        if not candidates:
            return
        services = rt.state_services()
        names = []
        with rt.storage.connect() as conn:
            for svc in services:
                cid = svc["id"]
                if cid not in candidates or not svc["daily"]["can_batch"]:
                    continue
                changed = conn.execute(
                    "INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE "
                    "SET value=excluded.value WHERE meta.value<>excluded.value",
                    ("refresh_reminded:" + cid, candidates[cid]))
                if changed.rowcount:
                    names.append(svc["name"])
        if names:
            label = "、".join(names[:3]) + (f" 等 {len(names)} 个平台" if len(names) > 3 else "")
            self.notify("SignPilot · 平台刷新提醒", f"{label} 已到参考刷新时间。打开控制台查询最新状态。")


class DailyScheduler(threading.Thread):
    def __init__(self, get_config, run_callback, state_file: str = None, reminders=None):
        super().__init__(daemon=True)
        self.get_config = get_config
        self.run_callback = run_callback  # run_callback(reason_str)
        self.state_file = state_file
        self.reminders = reminders
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._fired = self._load_fired()

    def _load_fired(self) -> dict:
        if self.state_file and os.path.isfile(self.state_file):
            try:
                with open(self.state_file, encoding="utf-8") as fh:
                    d = json.load(fh)
                if isinstance(d, dict):
                    return d
            except Exception:
                pass
        return {}

    def _save_fired(self):
        if not self.state_file:
            return
        try:
            os.makedirs(os.path.dirname(os.path.abspath(self.state_file)), exist_ok=True)
            with self._lock:
                snapshot = dict(self._fired)
            tmp = self.state_file + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(snapshot, fh, ensure_ascii=False)
            os.replace(tmp, self.state_file)
        except Exception:
            pass

    def _mark_fired(self, day: str, slots: list):
        with self._lock:
            cur = list(self._fired.get(day, []))
            for s in slots:
                if s not in cur:
                    cur.append(s)
            # 只保留最近 7 天记录
            cutoff = (datetime.date.today() - datetime.timedelta(days=7)).isoformat()
            for k in list(self._fired.keys()):
                if k < cutoff:
                    self._fired.pop(k, None)
            self._fired[day] = cur
        self._save_fired()

    def stop(self):
        self._stop_event.set()

    def check_once(self, now: datetime.datetime = None, boot: bool = False) -> list:
        """执行一次到期判断；返回本次触发的槽位列表（便于测试验证）。"""
        cfg = self.get_config() or {}
        now = now or datetime.datetime.now()
        if self.reminders is not None and cfg.get("refresh_reminders") is True:
            try:
                self.reminders.check_once(now)
            except Exception:
                # A local notification failure must not cancel scheduled work.
                pass
        if not cfg.get("schedule_enabled"):
            return []
        times = parse_times(cfg)
        if not times:
            return []
        today = now.strftime("%Y-%m-%d")
        hhmm = now.strftime("%H:%M")
        with self._lock:
            fired_today = set(self._fired.get(today, []))

        due = [t for t in times if t <= hhmm and t not in fired_today]
        if not due:
            return []

        # 区分刚到点（5 分钟内）与错过很久的槽位
        cur_min = now.hour * 60 + now.minute
        immediate = [t for t in due if cur_min - _minutes(t) <= 5]
        overdue = [t for t in due if cur_min - _minutes(t) > 5]

        if immediate:
            # 到点后，之前错过的时段不再补跑；避免下一轮检查紧接着重复发起。
            self._mark_fired(today, due)
            for slot in immediate:
                self._fire(today, slot, "定时触发")
            return immediate
        elif overdue and cfg.get("schedule_catchup", True):
            # 错过补跑：只补最近一个槽位，并把今天更早的过期槽位标记为已处理，防止开软件一次连跑好几轮
            latest = overdue[-1]
            self._mark_fired(today, overdue)
            self._fire(today, latest, "定时补跑")
            return [latest]

        return []

    def _fire(self, day: str, slot: str, kind: str):
        try:
            self.run_callback(f"{kind}（{day} {slot}）")
        except Exception:
            pass

    def run(self):
        # 启动后先等 20 秒让服务与网络就绪，再检查补跑
        if self._stop_event.wait(20):
            return
        try:
            self.check_once(boot=True)
        except Exception:
            pass
        while not self._stop_event.wait(15):
            try:
                self.check_once()
            except Exception:
                pass


def next_run_info(cfg: dict, now: datetime.datetime = None) -> dict:
    times = parse_times(cfg)
    if not cfg.get("schedule_enabled") or not times:
        return {"enabled": False, "text": "定时未开启"}
    now = now or datetime.datetime.now()
    today = now.date()
    cur_min = now.hour * 60 + now.minute + now.second / 60.0
    future_today = [t for t in times if _minutes(t) > cur_min]
    if future_today:
        t = future_today[0]
        target = now.replace(hour=int(t[:2]), minute=int(t[3:]), second=0, microsecond=0)
        label = f"今天 {t}"
    else:
        t = times[0]
        target = datetime.datetime.combine(today + datetime.timedelta(days=1),
                                           datetime.time(int(t[:2]), int(t[3:])))
        label = f"明天 {t}"
    mins = max(1, int((target - now).total_seconds() // 60))
    if mins >= 60:
        rem = f"还有 {mins // 60} 小时 {mins % 60} 分钟"
    else:
        rem = f"还有 {mins} 分钟"
    return {"enabled": True, "time": label, "next_text": f"{label}（{rem}）"}
