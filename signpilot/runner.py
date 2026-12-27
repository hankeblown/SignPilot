"""并发执行调度器：支持领取(claim)与纯查询(status)两种模式、二次核验、重试与事件广播。"""
import queue
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed

from .engine import Context
from .models import ALREADY, CLAIMED, FAILED, SKIPPED, TaskResult
from .vault import redact


class Runner:
    def __init__(self, registry, vault, storage, get_config, notify_fn=None):
        self.registry = registry
        self.vault = vault
        self.storage = storage
        self.get_config = get_config
        self.notify_fn = notify_fn
        self.events = queue.Queue()
        self.active = False
        self.mode = "claim"
        self.cancel_flag = threading.Event()
        self._lock = threading.Lock()
        self.recent = {}          # recipe_id -> dict(result + name + ts)
        self.live_log = []        # 最近 300 条实时日志
        self._lock_log = threading.Lock()

    def emit(self, event: dict):
        event = dict(event)
        event.setdefault("ts", time.strftime("%H:%M:%S"))
        self.events.put(event)
        if event.get("type") in ("log", "result", "batch_start", "batch_done"):
            with self._lock_log:
                self.live_log.append(event)
                self.live_log = self.live_log[-300:]

    def _log(self, text, level="info", recipe_id=""):
        self.emit({"type": "log", "level": level, "text": redact(text, self.vault), "recipe_id": recipe_id})

    def run_async(self, ids=None, mode="claim", auto_exit=False):
        with self._lock:
            if self.active:
                return {"ok": False, "message": "已有任务正在运行，请稍候"}
            self.active = True
            self.mode = mode
            self.cancel_flag.clear()
        t = threading.Thread(target=self._worker, args=(ids, mode, auto_exit), daemon=True)
        t.start()
        return {"ok": True, "mode": mode}

    def _exec_one(self, item, mode, timeout, retry):
        ctx = Context(config=self._config_for(item.recipe_id), vault=self.vault, timeout=timeout,
                      logger=lambda m: self._log(f"[{item.name}] {m}", recipe_id=item.recipe_id))
        t0 = time.time()
        try:
            if mode == "status":
                res = item.status(ctx) if hasattr(item, "status") else None
                if res is None:
                    res = TaskResult(SKIPPED, "该配方不支持纯状态查询")
            else:
                res = None
                last_exc = None
                for attempt in range(max(1, retry + 1)):
                    try:
                        res = item.run(ctx)
                        last_exc = None
                        break
                    except Exception as exc:
                        last_exc = exc
                        if attempt < retry:
                            time.sleep(1.5)
                if last_exc is not None:
                    raise last_exc
                # 对成功但标记未核实的本机适配器执行二次核验
                if res.status == CLAIMED and not res.verified and hasattr(item, "verify"):
                    try:
                        v = item.verify(ctx, res)
                        if v is not None:
                            if v.verified and v.status in (CLAIMED, ALREADY):
                                res.verified = True
                                if res.amount is None and v.amount is not None:
                                    res.amount = v.amount
                            elif v.status == FAILED and item.source == "builtin-local":
                                res.status = FAILED
                                res.message = v.message or "二次核验未通过"
                    except Exception as ve:
                        self._log(f"[{item.name}] 二次核验跳过：{ve}", "warn", item.recipe_id)
            if res.amount is None and res.status == ALREADY and getattr(item, "points_value", None):
                res.amount = item.points_value
        except Exception as exc:
            res = TaskResult(FAILED, str(redact(str(exc), self.vault)[:200]))
            self._log(f"[{item.name}] 异常：{exc}", "error", item.recipe_id)
        res.duration_ms = int((time.time() - t0) * 1000)
        return res

    def _config_for(self, recipe_id: str) -> dict:
        cfg = self.get_config()
        per = (cfg.get("recipe_config") or {}).get(recipe_id) or {}
        r = self.registry.get(recipe_id)
        merged = {}
        for s in getattr(r, "config_schema", []) or []:
            if "key" in s and "default" in s:
                merged[s["key"]] = s["default"]
        merged.update(per)
        return merged

    def _worker(self, ids, mode, auto_exit):
        items = self.registry.all()
        cfg = self.get_config()
        disabled_set = set(cfg.get("disabled") or [])
        enabled_override = cfg.get("recipe_enabled") or {}

        selected = []
        for it in items:
            if it.recipe_id.startswith("_broken_"):
                continue
            if ids:
                if it.recipe_id not in ids:
                    continue
            else:
                is_on = enabled_override.get(it.recipe_id, it.enabled and it.recipe_id not in disabled_set)
                if not is_on:
                    continue
            selected.append(it)

        # 把查询模式默认排除本地慢查询之外的策略交给 status 自己决定
        results = []
        self.emit({"type": "batch_start", "mode": mode, "total": len(selected), "auto_exit": auto_exit})
        self._log(f"开始{'状态查询' if mode == 'status' else '自动领取'}，共 {len(selected)} 个任务")
        try:
            if not selected:
                self._log("没有可运行的任务（检查是否全部被禁用）", "warn")
            else:
                workers = max(1, min(8, int(cfg.get("concurrency", 3))))
                timeout = int(cfg.get("timeout_sec", 60))
                retry = int(cfg.get("retry", 1) if mode == "claim" else 0)
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    futs = {pool.submit(self._exec_one, it, mode, timeout, retry): it for it in selected}
                    for fut in as_completed(futs):
                        it = futs[fut]
                        try:
                            res = fut.result()
                        except Exception as exc:
                            res = TaskResult(FAILED, str(exc)[:160])
                        self.recent[it.recipe_id] = {
                            **res.to_dict(), "recipe_id": it.recipe_id, "name": it.name,
                            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                        }
                        results.append({"recipe_id": it.recipe_id, "name": it.name,
                                        **res.to_dict()})
                        if mode == "claim":
                            try:
                                self.storage.record(it.recipe_id, it.name, it.category, mode, res)
                            except Exception as se:
                                self._log(f"写入历史库失败：{se}", "warn")
                        tag = "ok" if res.ok else ("warn" if res.status == "SKIPPED" else "error")
                        self._log(f"[{it.name}] {res.status} · {res.message}" +
                                  (f"（{res.amount} 积分）" if res.amount else ""), tag, it.recipe_id)
                        self.emit({"type": "result", "recipe_id": it.recipe_id, "result": res.to_dict()})
        finally:
            # 先释放 active 再发完成事件，避免前端收到完成立刻发下一轮被拒的竞态
            with self._lock:
                self.active = False
            summary = {
                "ok": sum(1 for r in results if r.get("status") in ("CLAIMED", "ALREADY", "DONE", "READY")),
                "failed": sum(1 for r in results if r.get("status") == "FAILED"),
                "total": len(results),
            }
            self.emit({"type": "batch_done", "mode": mode, "summary": summary, "auto_exit": auto_exit})
            if mode == "claim" and self.notify_fn and (cfg.get("notify_on_run") or auto_exit):
                try:
                    self.notify_fn(results)
                except Exception as exc:
                    self._log(f"推送失败：{exc}", "warn")
