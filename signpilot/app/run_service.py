"""运行服务：计划、授权确认、并发执行、断言分类、二次核验、账本记录与通知。"""
import datetime
import os
import re
import shlex
import subprocess
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed

from ..core.assertion import check_rule, dig, match_any_text
from ..core.errors import HttpError, PolicyError
from ..core.models import (
    ALREADY, CLAIMED, DONE, FAILED, READY, SKIPPED, UNAVAILABLE, UNVERIFIED,
    E_ASSERT, E_AUTH, E_NETWORK, E_NO_ASSERT, E_POLICY, E_RATE, E_REDIRECT,
    E_SCHEMA, E_SERVER, E_UNSUPPORTED, E_VERIFY, Result,
)
from ..infra.vault import redact

_VAR_RE = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_.-]*)\s*\}\}")


def render_value(node, cap, vault):
    """模板插值：{{vault.x}} 必须通过能力的密钥 ACL；禁止未知变量。"""
    if isinstance(node, dict):
        return {k: render_value(v, cap, vault) for k, v in node.items()}
    if isinstance(node, list):
        return [render_value(v, cap, vault) for v in node]
    if not isinstance(node, str):
        return node

    def lookup(expr: str):
        if expr == "date":
            return datetime.date.today().isoformat()
        if expr == "ts":
            return str(int(time.time()))
        if expr.startswith("vault."):
            return vault.get_for(cap, expr[6:])
        if expr.startswith("config."):
            return str(cap.config.get(expr[7:], ""))
        raise PolicyError(f"未知模板变量：{expr}")

    full = _VAR_RE.fullmatch(node.strip())
    if full:
        return lookup(full.group(1))

    def repl(m):
        val = lookup(m.group(1))
        return "" if val is None else str(val)

    return _VAR_RE.sub(repl, node)


class RunService:
    def __init__(self, registry, vault, ledger, policy, settings, http, notifier):
        self.registry = registry
        self.vault = vault
        self.ledger = ledger
        self.policy = policy
        self.settings = settings
        self.http = http
        self.notifier = notifier
        self.active = False
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._log_lock = threading.Lock()
        self.logs = deque(maxlen=300)

    # ---------- 日志 ----------
    def log(self, text: str, level: str = "info"):
        entry = {
            "ts": time.strftime("%H:%M:%S"),
            "level": level,
            "text": redact(text, self.vault),
        }
        with self._log_lock:
            self.logs.append(entry)

    def logs_list(self):
        with self._log_lock:
            return list(self.logs)

    def cancel(self):
        self._cancel.set()

    # ---------- 渲染与请求 ----------
    def _build_request(self, cap, step: dict, retries: int = 0):
        method = str(step.get("method") or "GET").upper()
        url = str(render_value(step.get("url") or "", cap, self.vault))
        headers = render_value(step.get("headers") or {}, cap, self.vault)
        json_body = None
        body = None
        if step.get("json") is not None:
            json_body = render_value(step.get("json"), cap, self.vault)
        elif step.get("body") is not None:
            rendered = render_value(step.get("body"), cap, self.vault)
            if isinstance(rendered, (dict, list)):
                json_body = rendered
            else:
                body = rendered
        ok, reason = self.policy.check_url(cap, url, method)
        if not ok:
            raise PolicyError(reason)
        timeout = float(self.settings.get("timeout_sec", 15))
        return self.http.request(method, url, headers=headers, json_body=json_body, body=body,
                                 timeout=timeout, retries=retries)

    # ---------- 辅助解析 ----------
    def _message(self, cap, resp) -> str:
        mf = cap.raw.get("message_field")
        if mf and isinstance(resp.data, (dict, list)):
            val = dig(resp.data, mf)
            if val not in (None, ""):
                return str(val)[:200]
        if isinstance(resp.data, dict):
            for k in ("msg", "message", "error_msg", "error"):
                v = resp.data.get(k)
                if isinstance(v, str) and v:
                    return v[:200]
        return ""

    def _extract_amount(self, cap, resp):
        cfg = cap.amount
        field = cfg.get("field")
        if not field:
            return 0, 0
        val = dig(resp.data, field) if isinstance(resp.data, (dict, list)) else None
        if isinstance(val, bool):
            return 0, 0
        num = None
        if isinstance(val, (int, float)):
            num = int(val)
        elif isinstance(val, str) and val.isdigit():
            num = int(val)
        if num is None:
            return 0, 0
        kind = str(cfg.get("kind") or "real").lower()
        if kind == "estimated":
            return 0, num
        return num, 0

    # ---------- 单能力执行 ----------
    def _execute(self, cap, action: str, runner: str) -> Result:
        if self._cancel.is_set():
            return Result(SKIPPED, "任务已取消")
        ok, reason = self.policy.check_capability(cap, runner)
        if not ok:
            return Result(FAILED, f"策略拒绝：{reason}", error_code=E_POLICY)
        if cap.runtime == "command":
            return self._execute_command(cap)
        if cap.runtime == "python":
            if cap.trust == "builtin" and hasattr(cap, "run"):
                return self._execute_builtin(cap, action)
            return Result(FAILED, "python 能力尚未启用，请使用 http 或 command", error_code=E_UNSUPPORTED)
        if action == "status":
            return self._execute_status(cap)
        return self._execute_claim(cap)

    def _execute_builtin(self, cap, action: str) -> Result:
        """执行内置本机适配器（WorkBuddy / Trae CN / Qoder CN），并做二次核验。"""
        t0 = time.time()
        adapter = cap.adapter

        class _Ctx:
            def __init__(self, vault):
                self.vault = vault
                self.config = {}
                for s in getattr(adapter, "config_schema", []) or []:
                    if isinstance(s, dict) and "key" in s and "default" in s:
                        self.config[s["key"]] = s["default"]

            def get(self, key, default=None):
                return self.config.get(key, default)

            def log(self, msg):
                pass

        ctx = _Ctx(self.vault)

        def done(res: Result) -> Result:
            res.duration_ms = int((time.time() - t0) * 1000)
            return res

        try:
            if action == "status":
                res = cap.status(ctx) if hasattr(cap, "status") else None
                if res is None:
                    return done(Result(SKIPPED, "该能力不支持只读状态查询"))
                return done(res)
            res = cap.run(ctx)
            if res.status == CLAIMED and not res.verified and hasattr(cap, "verify"):
                try:
                    v = cap.verify(ctx, res)
                    if v is not None:
                        if v.verified and v.status in (CLAIMED, ALREADY):
                            res.verified = True
                            if res.amount_real == 0 and res.amount_estimated > 0:
                                res.amount_real = res.amount_estimated
                                res.amount_estimated = 0
                        elif v.status == FAILED:
                            return done(Result(FAILED, v.message or "二次核验未通过", error_code=E_VERIFY))
                except Exception as exc:
                    self.log(f"[{cap.name}] 二次核验跳过：{exc}", "warn")
            return done(res)
        except Exception as exc:
            msg = redact(str(exc), self.vault)[:200]
            code = E_AUTH if any(k in msg for k in ("登录", "未找到", "失效")) else E_NETWORK
            return done(Result(FAILED, msg, error_code=code))

    def _execute_command(self, cap) -> Result:
        t0 = time.time()
        try:
            argv = shlex.split(str(cap.raw.get("command") or ""))
            if not argv:
                return Result(FAILED, "command 能力缺少 command 字段", error_code=E_UNSUPPORTED)
            env = {"PATH": os.environ.get("PATH", ""), "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")}
            kwargs = {"capture_output": True, "text": True, "timeout": float(self.settings.get("timeout_sec", 15)), "env": env}
            if os.name == "nt":
                kwargs["creationflags"] = 0x08000000
            proc = subprocess.run(argv, **kwargs)
            out = redact(((proc.stdout or "") + (proc.stderr or "")).strip()[:500], self.vault)
            ms = int((time.time() - t0) * 1000)
            if proc.returncode == 0:
                return Result(DONE, "命令执行成功", verified=True, detail=out, duration_ms=ms)
            return Result(FAILED, f"命令退出码 {proc.returncode}", error_code=E_UNSUPPORTED, detail=out, duration_ms=ms)
        except Exception as exc:
            return Result(FAILED, redact(f"命令执行失败：{exc}", self.vault)[:200], error_code=E_UNSUPPORTED,
                          duration_ms=int((time.time() - t0) * 1000))

    def _execute_claim(self, cap) -> Result:
        t0 = time.time()

        def done(res: Result) -> Result:
            res.duration_ms = int((time.time() - t0) * 1000)
            return res

        try:
            resp = self._build_request(cap, cap.request, retries=0)
        except PolicyError as exc:
            return done(Result(FAILED, f"策略拒绝：{exc}", error_code=E_POLICY))
        except HttpError as exc:
            return done(Result(FAILED, redact(str(exc), self.vault)[:200], error_code=E_NETWORK))

        rules = cap.assert_rules
        status, body, text = resp.status, resp.data, resp.text
        detail = redact((text or "")[:300], self.vault)

        if check_rule(rules.get("auth_expired"), status, body) or status in (401, 403):
            return done(Result(FAILED, self._message(cap, resp) or "登录态无效或已过期", error_code=E_AUTH, detail=detail))
        if (check_rule(rules.get("already"), status, body)
                or match_any_text(rules.get("already_text"), text)):
            return done(Result(ALREADY, self._message(cap, resp) or "今日已领取", verified=True, detail=detail))
        if status in (301, 302, 303, 307, 308):
            return done(Result(FAILED, "目标返回重定向，已拒绝跟随（防止密钥外泄）", error_code=E_REDIRECT, detail=detail))
        if status == 429:
            return done(Result(FAILED, self._message(cap, resp) or "触发限流，请稍后重试", error_code=E_RATE, detail=detail))
        if status in (404, 405):
            return done(Result(FAILED, f"接口可能已变更（HTTP {status}），可运行 signpilot heal {cap.id} 生成候选修复",
                               error_code=E_SCHEMA, detail=detail))
        if status >= 500:
            return done(Result(FAILED, self._message(cap, resp) or f"服务端异常（HTTP {status}）", error_code=E_SERVER, detail=detail))

        success_rule = rules.get("success")
        if not success_rule:
            return done(Result(UNVERIFIED, "能力未声明成功断言，拒绝判定成功", error_code=E_NO_ASSERT, detail=detail))
        if not check_rule(success_rule, status, body):
            return done(Result(FAILED, self._message(cap, resp) or f"响应不符合成功断言（HTTP {status}）",
                               error_code=E_ASSERT, detail=detail))

        # 断言命中：进入二次核验
        verified = False
        if cap.verify:
            v = cap.verify
            expect = v.get("expect")
            try:
                vr = self._build_request(cap, v.get("request") or {}, retries=1)
                ok = check_rule(expect, vr.status, vr.data) if expect else (200 <= vr.status < 300)
            except Exception:
                ok = False
            if not ok:
                return done(Result(FAILED, "领取请求已发送但二次核验未通过", error_code=E_VERIFY, detail=detail))
            verified = True

        ar, ae = self._extract_amount(cap, resp)
        if not verified:
            # 未核验的金额只能算估算，绝不进真实到账
            ae = max(ae, ar) if ar else ae
            ar = 0
        if ar == 0 and ae == 0 and cap.points_value:
            ae = cap.points_value
        return done(Result(
            CLAIMED,
            self._message(cap, resp) or "领取成功",
            amount_real=ar,
            amount_estimated=ae,
            verified=verified,
            detail=detail,
        ))

    def _execute_status(self, cap) -> Result:
        t0 = time.time()

        def done(res: Result) -> Result:
            res.duration_ms = int((time.time() - t0) * 1000)
            return res

        sr = cap.status_request
        if not sr:
            return done(Result(SKIPPED, "该能力不支持只读状态查询"))
        try:
            resp = self._build_request(cap, sr, retries=1)
        except PolicyError as exc:
            return done(Result(FAILED, f"策略拒绝：{exc}", error_code=E_POLICY))
        except HttpError as exc:
            return done(Result(FAILED, redact(str(exc), self.vault)[:200], error_code=E_NETWORK))
        detail = redact((resp.text or "")[:300], self.vault)
        if resp.status in (401, 403):
            return done(Result(FAILED, self._message(cap, resp) or "登录态无效或已过期", error_code=E_AUTH, detail=detail))
        if sr.get("claimed") and check_rule(sr["claimed"], resp.status, resp.data):
            return done(Result(ALREADY, self._message(cap, resp) or "今日已领取", verified=True, detail=detail))
        if sr.get("ready") and check_rule(sr["ready"], resp.status, resp.data):
            return done(Result(READY, self._message(cap, resp) or "今日待领取", detail=detail))
        if resp.status == 429:
            return done(Result(FAILED, "触发限流", error_code=E_RATE, detail=detail))
        if resp.status >= 500:
            return done(Result(FAILED, f"服务端异常（HTTP {resp.status}）", error_code=E_SERVER, detail=detail))
        if 200 <= resp.status < 300:
            return done(Result(READY, self._message(cap, resp) or "状态正常", detail=detail))
        return done(Result(FAILED, self._message(cap, resp) or f"状态查询失败（HTTP {resp.status}）",
                           error_code=E_ASSERT, detail=detail))

    # ---------- 批次执行 ----------
    def _result_item(self, cap, res: Result) -> dict:
        return {
            "service_id": cap.id,
            "name": cap.name,
            "category": cap.category,
            "trust": cap.trust,
            **res.to_dict(),
        }

    def run(self, ids=None, action: str = "claim", dry_run: bool = False,
            confirm: bool = False, runner: str = "local") -> dict:
        with self._lock:
            if self.active:
                return {"ok": False, "message": "已有任务正在运行，请稍候"}
            self.active = True
        try:
            self._cancel.clear()
            caps = self.registry.list()
            if ids is not None:
                wanted = set(ids)
                selected = [c for c in caps if c.id in wanted]
            else:
                selected = [c for c in caps if c.enabled]

            pre_results = []
            needs_confirmation = []
            runnable = []
            for cap in selected:
                ok, reason = self.policy.check_capability(cap, runner)
                if not ok:
                    res = Result(FAILED, f"策略拒绝：{reason}", error_code=E_POLICY)
                    pre_results.append((cap, res))
                    self.ledger.audit("runner", "policy.deny", cap.id, "denied", reason)
                    continue
                if cap.runtime == "http":
                    missing = [k for k in cap.secrets if not self.vault.has(k)]
                    if missing:
                        pre_results.append((cap, Result(SKIPPED, "缺少密钥：" + ", ".join(missing) + "（请先填入保险箱）")))
                        continue
                if (action == "claim" and not dry_run and not confirm
                        and self.policy.needs_confirmation(cap, self.ledger.has_consent(cap.id))):
                    needs_confirmation.append(self.policy.summary(cap))
                    continue
                runnable.append(cap)

            if dry_run:
                return {
                    "ok": True, "dry_run": True, "action": action,
                    "plan": [self.policy.summary(c) for c in runnable],
                    "needs_confirmation": needs_confirmation,
                    "results": [self._result_item(c, r) for c, r in pre_results],
                }

            if confirm and action == "claim":
                for cap in runnable:
                    self.ledger.grant_consent(cap.id, self.policy.summary(cap))
                    self.ledger.audit("user", "consent.grant", cap.id, "ok", "用户确认授权")

            self.log(f"开始{'领取' if action == 'claim' else '状态查询'}：{len(runnable)} 个能力")
            executed = []
            if runnable:
                workers = max(1, min(int(self.settings.get("concurrency", 4)), len(runnable)))
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    futs = {pool.submit(self._execute, c, action, runner): c for c in runnable}
                    for fut in as_completed(futs):
                        cap = futs[fut]
                        try:
                            res = fut.result()
                        except Exception as exc:
                            res = Result(FAILED, redact(str(exc), self.vault)[:200], error_code=E_NETWORK)
                        executed.append((cap, res))

            final_results = []
            for cap, res in pre_results + executed:
                if action == "claim":
                    try:
                        self.ledger.record(cap, res, action=action, runner=runner)
                    except Exception as exc:
                        self.log(f"写入账本失败：{exc}", "warn")
                item = self._result_item(cap, res)
                final_results.append(item)
                level = "ok" if res.ok else ("warn" if res.status == SKIPPED else "error")
                amt = f"（真实 +{res.amount_real}）" if res.amount_real else ""
                self.log(f"[{cap.name}] {res.status} · {res.message}{amt}", level)

            payload = {
                "ok": True,
                "action": action,
                "results": final_results,
                "needs_confirmation": needs_confirmation,
            }
            if action == "claim" and final_results:
                try:
                    payload["notification"] = self.notifier.notify(final_results)
                except Exception as exc:
                    payload["notification"] = {"sent": False, "error": str(exc)[:120]}
            if needs_confirmation and not runnable and not final_results:
                payload["ok"] = False
                payload["message"] = "需要用户确认授权后才能执行"
            return payload
        finally:
            with self._lock:
                self.active = False
            self._cancel.clear()
