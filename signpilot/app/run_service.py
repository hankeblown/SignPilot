"""运行服务：计划、授权确认、并发执行、断言分类、二次核验、账本记录与通知。"""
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
from ..core import timeutil
from .approval_service import ApprovalService
from .daily_board import DailyBoard, UNCERTAIN_CLAIMS, period_start, quota_from_response
from .stability import Stability
from ..core.models import (
    ALREADY, BUILTIN_REWARDS, CLAIMED, DONE, FAILED, READY, SKIPPED, UNVERIFIED,
    E_ASSERT, E_AUTH, E_NETWORK, E_NO_ASSERT, E_POLICY, E_RATE, E_REDIRECT,
    E_SCHEMA, E_SERVER, E_UNSUPPORTED, E_VERIFY, Result,
)
from ..infra.vault import redact

_VAR_RE = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_.-]*)\s*\}\}")


def render_value(node, cap, vault, settings=None, now=None):
    """模板插值：{{vault.x}} 必须通过能力的密钥 ACL；{{date}} 按能力 utc_offset 计算；禁止未知变量。"""
    if isinstance(node, dict):
        return {k: render_value(v, cap, vault, settings, now) for k, v in node.items()}
    if isinstance(node, list):
        return [render_value(v, cap, vault, settings, now) for v in node]
    if not isinstance(node, str):
        return node

    def lookup(expr: str):
        if expr == "date":
            offset = timeutil.resolve_offset(cap, settings)
            return timeutil.today_in(offset, now=now).isoformat()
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
    def __init__(self, registry, vault, ledger, policy, settings, http, notifier, approvals=None, daily_targets=None,
                 *, demo=False):
        self.registry = registry
        self.vault = vault
        self.ledger = ledger
        self.policy = policy
        self.settings = settings
        self.http = http
        self.notifier = notifier
        self.approvals = approvals or ApprovalService()
        self.daily_targets = daily_targets
        self.board = DailyBoard(settings, ledger.storage)
        self.stability = Stability(ledger.storage, enabled=not demo)
        self.active = False
        self._exiting = False
        self._lock = threading.Lock()
        self._scanning = set()
        self._cancel = threading.Event()
        self._log_lock = threading.Lock()
        self.logs = deque(maxlen=300)

    def reserve_exit(self):
        with self._lock:
            if self._exiting or self.active or self._scanning or self.approvals.pending_summary():
                return False
            self._exiting = True
            return True

    def cancel_exit(self):
        with self._lock:
            self._exiting = False

    def query_status_one(self, rid: str, timeout: float = 6.0, *, show_client: bool = False) -> Result:
        """公开的只读状态查询入口：不与领取并发执行，避免绕过 active 互斥。"""
        cap = self.registry.get(rid)
        if cap is None:
            return Result(FAILED, "未找到该能力")
        # Scans of different platforms may overlap. A batch must not start
        # halfway through a scan and then be overwritten by its older status.
        with self._lock:
            if self._exiting or self.active or rid in self._scanning:
                return Result(SKIPPED, "已有任务正在运行，请稍后再查询状态")
            self._scanning.add(rid)
        try:
            result = self._execute(cap, "status", "local", status_timeout=timeout, show_client=show_client)
            self._observe_check(cap, result)
            return result
        finally:
            with self._lock:
                self._scanning.discard(rid)

    def _observe_check(self, cap, result):
        self.board.observe(cap, result)
        try:
            self.stability.observe(cap, result)
        except Exception:
            self.log("本次查询未写入运行统计，领取记录不受影响", "warn")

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
    def _build_request(self, cap, step: dict, retries: int = 0, timeout_limit=None):
        method = str(step.get("method") or "GET").upper()
        url = str(render_value(step.get("url") or "", cap, self.vault, self.settings))
        headers = render_value(step.get("headers") or {}, cap, self.vault, self.settings)
        json_body = None
        body = None
        if step.get("json") is not None:
            json_body = render_value(step.get("json"), cap, self.vault, self.settings)
        elif step.get("body") is not None:
            rendered = render_value(step.get("body"), cap, self.vault, self.settings)
            if isinstance(rendered, (dict, list)):
                json_body = rendered
            else:
                body = rendered
        ok, reason = self.policy.check_url(cap, url, method)
        if not ok:
            raise PolicyError(reason)
        timeout = float(self.settings.get("timeout_sec", 15))
        if timeout_limit is not None:
            timeout = min(timeout, timeout_limit)
        return self.http.request(method, url, headers=headers, json_body=json_body, body=body,
                                 timeout=timeout, retries=retries, allow_local=cap.allow_local)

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
    def _execute(self, cap, action: str, runner: str, status_timeout: float = 6.0, show_client: bool = False) -> Result:
        if self._cancel.is_set():
            return Result(SKIPPED, "任务已取消")
        ok, reason = self.policy.check_capability(cap, runner)
        if not ok:
            return Result(FAILED, f"策略拒绝：{reason}", error_code=E_POLICY)
        if cap.runtime == "command":
            if action == "status":
                return Result(SKIPPED, "本地命令不支持只读状态查询")
            return self._execute_command(cap)
        if cap.runtime == "python":
            if cap.trust == "builtin" and hasattr(cap, "run"):
                return self._execute_builtin(cap, action, status_timeout, show_client)
            return Result(FAILED, "python 能力尚未启用，请使用 http 或 command", error_code=E_UNSUPPORTED)
        if action == "status":
            return self._execute_status(cap, status_timeout)
        return self._execute_claim(cap)

    def _builtin_day(self, cap):
        now = timeutil.now_in(timeutil.resolve_offset(cap, self.settings))
        last, proofs = self.ledger.daily_receipts({cap.id: now.date().isoformat()},
                                                   period_starts={cap.id: period_start(cap, now)})
        check = self.board.snapshot({cap.id: now}).get(cap.id)
        return self.board.describe(cap, last.get(cap.id), proofs.get(cap.id), [], now, check)

    def _execute_builtin(self, cap, action: str, status_timeout: float = 6.0, show_client: bool = False) -> Result:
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
        ctx.status_timeout = min(status_timeout, float(self.settings.get("timeout_sec", 15)))
        ctx.show_client = show_client and action == "status" and getattr(cap, "desktop_only", False)

        if action == "status" and cap.id == "workbuddy" and cap.desktop_only and not ctx.show_client:
            if self._builtin_day(cap)["completed"]:
                return Result(ALREADY, "今天已确认领取，沿用本机记录，未访问 WorkBuddy",
                              verified=True, extra={"cached": True})

        def done(res: Result) -> Result:
            res.message = redact(res.message, self.vault)
            res.detail = redact(res.detail, self.vault)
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
                            res.message = v.message
                            res.amount_real = v.amount_real
                            if (cap.id == "trae_cn" and v.amount_real and res.amount_estimated
                                    and v.amount_real != res.amount_estimated):
                                res.amount_real = res.amount_estimated = 0
                                res.message = "已签到，两次返回的奖励数不一致，请在 Trae CN 核对"
                            elif v.amount_real:
                                res.amount_estimated = 0
                                res.message = f"平台已确认领取 {v.amount_real} 积分"
                            else:
                                res.message = "平台已确认领取，奖励数待核对"
                        elif v.status == FAILED:
                            return done(Result(FAILED, v.message or "二次核验未通过", error_code=E_VERIFY))
                except Exception:
                    self.log(f"[{cap.name}] 二次核验暂未完成", "warn")
                if not res.verified:
                    return done(Result(UNVERIFIED, "请求已发送，请在客户端核对，今天不会重复提交",
                                       error_code="CLAIM_UNCERTAIN"))
            return done(res)
        except Exception as exc:
            msg = redact(str(exc), self.vault)[:200]
            try:
                from ..builtin.adapters import AdapterAuthError
                is_auth = isinstance(exc, AdapterAuthError)
            except Exception:
                is_auth = False
            code = E_AUTH if is_auth else E_NETWORK
            return done(Result(FAILED, msg, error_code=code))

    @staticmethod
    def _split_command(command: str) -> list:
        """跨平台命令拆分：Windows 保留反斜杠路径（posix=False）并去掉包裹引号。"""
        cmd = str(command or "")
        if os.name == "nt":
            parts = shlex.split(cmd, posix=False)
            return [p[1:-1] if len(p) >= 2 and p[0] == p[-1] and p[0] in ("'", '"') else p for p in parts]
        return shlex.split(cmd, posix=True)

    def _execute_command(self, cap) -> Result:
        t0 = time.time()
        try:
            cmd_raw = cap.raw.get("command")
            if isinstance(cmd_raw, list):
                argv = [str(render_value(x, cap, self.vault, self.settings)) for x in cmd_raw]
                if not argv or any(not x.strip() for x in argv):
                    return Result(FAILED, "command 能力缺少 command 字段", error_code=E_UNSUPPORTED)
            else:
                # 兼容旧 string 形式（lint 会提示改用 list 形式）
                argv = self._split_command(str(cmd_raw or ""))
            if not argv:
                return Result(FAILED, "command 能力缺少 command 字段", error_code=E_UNSUPPORTED)
            env = {"PATH": os.environ.get("PATH", ""), "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")}
            kwargs = {"capture_output": True, "text": True, "shell": False,
                      "timeout": float(self.settings.get("timeout_sec", 15)), "env": env}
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

    def _execute_status(self, cap, timeout: float = 6.0) -> Result:
        t0 = time.time()

        def done(res: Result) -> Result:
            res.duration_ms = int((time.time() - t0) * 1000)
            return res

        sr = cap.status_request
        if not sr:
            return done(Result(SKIPPED, "该能力不支持只读状态查询"))
        try:
            resp = self._build_request(cap, sr, timeout_limit=timeout)
        except PolicyError as exc:
            return done(Result(FAILED, f"策略拒绝：{exc}", error_code=E_POLICY))
        except HttpError as exc:
            return done(Result(FAILED, redact(str(exc), self.vault)[:200], error_code=E_NETWORK))
        detail = redact((resp.text or "")[:300], self.vault)
        if resp.status in (401, 403):
            return done(Result(FAILED, self._message(cap, resp) or "登录态无效或已过期", error_code=E_AUTH, detail=detail))
        if resp.status == 429:
            return done(Result(FAILED, "触发限流", error_code=E_RATE, detail=detail))
        if resp.status >= 500:
            return done(Result(FAILED, f"服务端异常（HTTP {resp.status}）", error_code=E_SERVER, detail=detail))
        if 200 <= resp.status < 300:
            extra = {"quota": quota_from_response(sr, resp.data)}
            if sr.get("claimed") and check_rule(sr["claimed"], resp.status, resp.data):
                return done(Result(ALREADY, self._message(cap, resp) or "今日已领取",
                                   verified=True, detail=detail, extra=extra))
            if sr.get("ready") and check_rule(sr["ready"], resp.status, resp.data):
                return done(Result(READY, self._message(cap, resp) or "今日待领取", detail=detail, extra=extra))
            return done(Result(UNVERIFIED, "无法判断今天是否可领，请检查状态规则",
                               error_code=E_ASSERT, detail=detail, extra=extra))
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
            confirm: bool = False, runner: str = "local",
            channel: str = "cli", approval_token: str = "", approval_code: str = "",
            approval_id: str = "", pending_only: bool = False) -> dict:
        """执行批次。

        人工审批规则（v2.5）：
        - 唯一人类通道 = 桌面弹窗展示 6 位确认码，人类把码交给调用方，通过 approval_code 输入；
          run 内部用确认码换取一次性 token。confirm 布尔值不产生任何授权效果。
        - medium/high 风险每次领取都必须本次确认码；low 风险已有有效 consent 可直接执行。
        - cloud（GitHub Actions）只允许 low 风险且已有有效 consent 的能力，中高风险一律拒绝。
        """
        channel = str(channel or "cli")
        if channel == "cli" and confirm:
            channel = "cli-auto"
        with self._lock:
            if self._exiting or self.active or self._scanning:
                return {"ok": False, "message": "已有任务正在运行，请稍候"}
            self.active = True
        try:
            self._cancel.clear()
            approval = None
            if approval_token or approval_code:
                try:
                    token = approval_token
                    if not token:
                        token = (self.approvals.confirm(approval_id, approval_code) if approval_id
                                 else self.approvals.confirm_code(approval_code))
                    approval = self.approvals.consume_token(token, ids)
                except PolicyError as exc:
                    return {"ok": False, "message": str(exc)}
            caps = self.registry.list()
            if ids is not None:
                wanted = set(ids)
                selected = [c for c in caps if c.id in wanted]
            else:
                selected = [c for c in caps if c.enabled]

            # The first call may have completed previously authorized actions. A
            # retry must only execute the outstanding portion of that batch.
            if approval is not None:
                selected = [c for c in selected if c.id in approval["ids"]]
            if pending_only and action == "claim":
                # The page or approval prompt may be older than the most recent
                # status. Recheck while this batch owns the runner, never expand it.
                eligible = set(self.daily_targets()) if self.daily_targets else set()
                selected = [c for c in selected if c.id in eligible]
            pre_results = []
            needs_confirmation = []
            runnable = []
            approved_ids = set()
            pending_caps = []
            for cap in selected:
                ok, reason = self.policy.check_capability(cap, runner)
                if not ok:
                    res = Result(FAILED, f"策略拒绝：{reason}", error_code=E_POLICY)
                    pre_results.append((cap, res))
                    self.ledger.audit("runner", "policy.deny", cap.id, "denied", reason)
                    continue
                if action == "claim" and cap.id in BUILTIN_REWARDS and cap.trust == "builtin" and not dry_run:
                    day = self._builtin_day(cap)
                    if day["completed"] or day["error_code"] in UNCERTAIN_CLAIMS:
                        reason = "今天已领，已跳过" if day["completed"] else "上一次结果未确认，请先在客户端核对"
                        pre_results.append((cap, Result(SKIPPED, reason, error_code="SKIP_CONFIRMED"
                                                        if day["completed"] else "SKIP_UNCERTAIN")))
                        continue
                if cap.runtime == "http":
                    missing = [k for k in cap.secrets if not self.vault.has(k)]
                    if missing:
                        pre_results.append((cap, Result(SKIPPED, "缺少密钥：" + ", ".join(missing) + "（请先填入保险箱）")))
                        continue
                phash = self.policy.permission_hash(cap)
                granted = self.ledger.has_consent(cap.id, phash)
                approved_this = bool(
                    channel != "cloud" and approval is not None
                    and cap.id in approval["ids"]
                    and approval["hashes"].get(cap.id) == phash
                )
                if approved_this:
                    approved_ids.add(cap.id)
                need = False
                if action == "claim" and not dry_run and not approved_this:
                    if channel == "cloud":
                        # 云端只允许 low 且已有有效 consent；中高风险一律拒绝
                        need = (cap.risk != "low") or (not granted)
                    elif cap.risk in ("medium", "high"):
                        need = True
                    elif not granted:
                        need = True
                if need:
                    needs_confirmation.append(self.policy.summary(cap))
                    pending_caps.append(cap)
                    continue
                runnable.append(cap)

            if dry_run:
                return {
                    "ok": True, "dry_run": True, "action": action,
                    "plan": [self.policy.summary(c) for c in runnable],
                    "needs_confirmation": needs_confirmation,
                    "results": [self._result_item(c, r) for c, r in pre_results],
                }

            approval_meta = {}
            if needs_confirmation and action == "claim" and not dry_run and channel != "cloud":
                need_ids = [c.id for c in pending_caps]
                hash_map = {c.id: self.policy.permission_hash(c) for c in pending_caps}
                try:
                    req = self.approvals.request(ids=need_ids, hashes=hash_map,
                                                 summary=needs_confirmation, ttl=60.0, channel=channel)
                    approval_meta = {
                        "approval_id": req.get("approval_id"),
                        "expires_in": req.get("expires_in"),
                        "prompt_shown": bool(req.get("prompt_shown")),
                    }
                    self.ledger.audit("user", "approval.requested", ",".join(need_ids)[:120], "pending",
                                      f"channel={channel} expires_in={req.get('expires_in')}")
                except PolicyError as exc:
                    approval_meta = {"approval_error": str(exc)}

            if action == "claim" and approved_ids:
                for cap in runnable:
                    if cap.id not in approved_ids:
                        continue
                    self.ledger.grant_consent(cap.id, self.policy.summary(cap))
                    self.ledger.audit("user", "consent.grant", cap.id, "ok", "人工确认码一次性授权")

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
                # The carousel can rotate during confirmation. No click took
                # place, so replace the stale offer without creating a receipt.
                station_only = (cap.id == "workbuddy" and getattr(cap, "desktop_only", False)
                                and res.status == SKIPPED and res.error_code == "WB_STATION")
                if res.error_code in ("SKIP_CONFIRMED", "SKIP_UNCERTAIN"):
                    pass
                elif action == "status":
                    if runner == "local":
                        self._observe_check(cap, res)
                    else:
                        self.board.observe(cap, res)
                elif station_only:
                    self.board.observe(cap, res)
                elif action == "claim":
                    self.board.forget(cap.id)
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
            if approval_meta:
                payload.update(approval_meta)
            if action == "claim" and final_results:
                try:
                    note = self.notifier.notify(final_results)
                    payload["notification"] = note
                    if note.get("error"):
                        self.log(f"通知发送失败：{note.get('error')}", "warn")
                except Exception as exc:
                    payload["notification"] = {"sent": False, "error": str(exc)[:120]}
                    self.log(f"通知发送失败：{str(exc)[:120]}", "warn")
            if needs_confirmation and not runnable and not final_results:
                payload["ok"] = False
                payload["message"] = "需要用户确认授权后才能执行"
                if channel == "cloud":
                    payload["approval_hint"] = "云端仅允许 risk: low 且已有有效 consent 的能力；中高风险请在本机桌面端确认。"
                elif payload.get("prompt_shown"):
                    payload["approval_hint"] = (
                        "桌面弹窗已显示 6 位确认码，请人类读出确认码告诉你，"
                        "再带 approval_code 重试。AI 不能自行确认。"
                    )
                else:
                    payload["approval_hint"] = (
                        "当前进程无法弹出图形确认窗口：请在有桌面的本机终端交互运行 `signpilot run`，"
                        "或在桌面应用/控制台完成确认；确认码不会通过 API/MCP 返回。"
                    )
            return payload
        finally:
            with self._lock:
                self.active = False
            self._cancel.clear()
