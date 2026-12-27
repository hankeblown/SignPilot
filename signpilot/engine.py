"""声明式 YAML 配方引擎：HTTP / 本地命令执行、模板插值、幂等判定与二次核验。"""
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Optional

from .models import ALREADY, CLAIMED, DONE, FAILED, READY, UNAVAILABLE, TaskResult
from .vault import redact

_VAR_RE = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_.-]*)\s*\}\}")

# 本地回环地址绕过系统代理，避免本机调试接口被代理拦截
_LOCAL_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class Context:
    """传给执行器的上下文：config 非敏感参数、vault 密钥库、get() 便捷读取。"""

    def __init__(self, config: Optional[dict] = None, vault=None, timeout: int = 30, logger=None):
        self.config = config or {}
        self.vault = vault
        self.timeout = timeout
        self.logger = logger

    def get(self, key, default=None):
        return self.config.get(key, default)

    def log(self, msg: str):
        if self.logger:
            self.logger(msg)


def dig(obj, path: str, default=None):
    if not path:
        return obj
    cur = obj
    for part in str(path).split("."):
        if isinstance(cur, dict):
            if part in cur:
                cur = cur[part]
            else:
                return default
        elif isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError):
                return default
        else:
            return default
    return cur


def render(template, ctx: Context):
    """对字符串/dict/list 做 {{vault.x}} {{config.x}} {{env.X}} {{date}} {{ts}} 插值。"""
    if isinstance(template, dict):
        return {k: render(v, ctx) for k, v in template.items()}
    if isinstance(template, list):
        return [render(v, ctx) for v in template]
    if not isinstance(template, str):
        return template

    full = _VAR_RE.fullmatch(template.strip())
    if full:
        return _lookup(full.group(1), ctx)

    def repl(m):
        val = _lookup(m.group(1), ctx)
        return "" if val is None else str(val)

    return _VAR_RE.sub(repl, template)


def _lookup(expr: str, ctx: Context):
    if expr == "date":
        return time.strftime("%Y-%m-%d")
    if expr == "ts":
        return str(int(time.time()))
    if expr.startswith("vault."):
        key = expr[6:]
        return ctx.vault.get(key, "") if ctx.vault is not None else ""
    if expr.startswith("config."):
        return ctx.config.get(expr[7:], "")
    if expr.startswith("env."):
        return os.environ.get(expr[4:], "")
    return ctx.config.get(expr, "")


def http_request(spec: dict, ctx: Context) -> tuple:
    """执行 HTTP 请求，返回 (status_code, parsed_json_or_text)。"""
    method = str(render(spec.get("method", "GET"), ctx)).upper()
    url = str(render(spec.get("url", ""), ctx))
    if not url:
        raise ValueError("配方缺少 request.url")
    headers = {str(k): str(v) for k, v in (render(spec.get("headers") or {}, ctx) or {}).items() if v is not None}

    data = None
    if "json" in spec and spec["json"] is not None:
        data = json.dumps(render(spec["json"], ctx), ensure_ascii=False).encode("utf-8")
        headers.setdefault("Content-Type", "application/json")
    elif "body" in spec and spec["body"] is not None:
        body = render(spec["body"], ctx)
        if isinstance(body, (dict, list)):
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers.setdefault("Content-Type", "application/json")
        else:
            data = str(body).encode("utf-8")
    elif method in ("POST", "PUT", "PATCH"):
        data = b""

    timeout = int(spec.get("timeout", ctx.timeout or 30))
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    opener = _LOCAL_OPENER if _is_local_url(url) else urllib.request
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read(2 << 20).decode("utf-8", "replace")
            return resp.status, _maybe_json(raw)
    except urllib.error.HTTPError as exc:
        raw = exc.read(2 << 20).decode("utf-8", "replace")
        return exc.code, _maybe_json(raw)


def _is_local_url(url: str) -> bool:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return host in ("127.0.0.1", "localhost", "::1")


def _maybe_json(text: str):
    t = text.strip()
    if t.startswith("{") or t.startswith("["):
        try:
            return json.loads(t)
        except Exception:
            return text
    return text


def _check_rules(body, code: int, rules) -> bool:
    """rules 支持 dict（多条全满足）或 list（任一满足）。"""
    if not rules:
        return False
    if isinstance(rules, list):
        return any(_check_rules(body, code, r) for r in rules)
    if not isinstance(rules, dict):
        return False

    http_codes = rules.get("http_in")
    if http_codes is not None and code not in http_codes:
        return False
    if "field" in rules:
        val = dig(body, rules["field"])
        if "equals" in rules and val != rules["equals"] and str(val) != str(rules["equals"]):
            return False
        if "in" in rules and val not in rules["in"]:
            return False
        if "contains" in rules and str(rules["contains"]).lower() not in str(val).lower():
            return False
        if "truthy" in rules and bool(val) != bool(rules["truthy"]):
            return False
    for k, v in rules.items():
        if k not in ("field", "equals", "in", "contains", "truthy", "http_in") and k in ("code", "status"):
            actual = body.get(k) if isinstance(body, dict) else None
            if actual != v and str(actual) != str(v):
                return False
    return True


def _match_already_text(body, patterns) -> bool:
    if not patterns:
        return False
    text = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
    return any(str(p).lower() in text.lower() for p in patterns)


class YamlRecipe:
    """加载后的声明式配方对象。"""

    kind = "yaml"
    source = "recipe"

    def __init__(self, spec: dict, recipe_id: str, source: str = "builtin-recipe"):
        if not isinstance(spec, dict):
            raise ValueError("配方内容必须是 YAML 对象")
        self.spec = spec
        self.recipe_id = str(spec.get("id") or recipe_id)
        self.name = str(spec.get("name") or self.recipe_id)
        self.description = str(spec.get("description") or "")
        self.category = str(spec.get("category") or "积分")
        self.icon = str(spec.get("icon") or self.name[:1].upper())
        self.color = str(spec.get("color") or "#4f7cff")
        self.version = str(spec.get("version") or "1.0")
        self.enabled = spec.get("enabled", True) is not False
        self.source = source
        self.points_value = spec.get("points_value")
        self.config_schema = spec.get("config_schema") or []
        self.vault_schema = spec.get("vault_schema") or []
        self.doc = str(spec.get("doc") or "")

    def to_info(self):
        from .models import RecipeInfo
        return RecipeInfo(
            recipe_id=self.recipe_id, name=self.name, description=self.description,
            category=self.category, icon=self.icon, color=self.color,
            source=self.source, kind=self.kind, version=self.version, enabled=self.enabled,
            config_schema=self.config_schema, vault_schema=self.vault_schema,
            points_value=self.points_value, doc=self.doc,
        )

    def _classify(self, code: int, body, step: dict, is_claim: bool, vault=None) -> TaskResult:
        already = step.get("already_json") or self.spec.get("already_json")
        if _check_rules(body, code, already):
            msg = self._message(body, "今日已领取（幂等命中）")
            amt = self._amount(body)
            return TaskResult(ALREADY, msg, amount=amt if amt is not None else self.points_value, verified=True)
        if _match_already_text(body, step.get("already_text") or self.spec.get("already_text")):
            amt = self._amount(body)
            return TaskResult(ALREADY, self._message(body, "今日已领取"),
                              amount=amt if amt is not None else self.points_value, verified=True)

        status_ok = step.get("status_ok") or self.spec.get("status_ok") or [200]
        expect = step.get("expect_json") or (self.spec.get("expect_json") if is_claim else None)
        if expect and _check_rules(body, code, expect):
            if self.category == "积分":
                return TaskResult(CLAIMED, self._message(body, "领取成功"), amount=self._amount(body))
            return TaskResult(DONE, self._message(body, "执行成功"), verified=True)
        if not expect and code in status_ok:
            if self.category == "积分" and is_claim:
                return TaskResult(CLAIMED, self._message(body, "请求成功（未配置断言）"))
            return TaskResult(DONE if self.category != "积分" else ALREADY,
                              self._message(body, "操作完成"), amount=self._amount(body))

        if code in (401, 403):
            return TaskResult(FAILED, "登录态无效或已过期（HTTP %d），请更新 Cookie/Token" % code)
        msg = self._message(body, "") or ("请求未满足成功条件（HTTP %d）" % code)
        if code >= 400:
            msg = "HTTP %d: %s" % (code, msg)
        return TaskResult(FAILED, redact(msg, vault))

    def _message(self, body, default: str) -> str:
        mf = self.spec.get("message_field")
        if mf and isinstance(body, dict):
            v = dig(body, mf)
            if v is not None and v != "":
                return str(v)[:200]
        if isinstance(body, dict):
            for k in ("message", "msg", "error_msg", "error"):
                if isinstance(body.get(k), str) and body[k]:
                    return body[k][:200]
        return default

    def _amount(self, body):
        af = self.spec.get("amount_field")
        val = dig(body, af) if af else None
        if isinstance(val, bool):
            return None
        if isinstance(val, (int, float)):
            return int(val)
        if isinstance(val, str) and val.isdigit():
            return int(val)
        return None

    def run(self, ctx: Context) -> TaskResult:
        if self.spec.get("kind", "http") == "command":
            return self._run_command(ctx)
        res = self._exec_http_step(self.spec.get("request") or {}, ctx, is_claim=True)
        if res.status == CLAIMED and self.spec.get("verify"):
            vstep = self.spec["verify"]
            try:
                vcode, vbody = http_request(vstep.get("request") or {}, ctx)
                v_expect = vstep.get("expect_json") or self.spec.get("expect_json")
                ok = _check_rules(vbody, vcode, v_expect) if v_expect else (200 <= vcode < 300)
            except Exception as exc:
                ok = False
                res.detail = redact("二次核验异常：%s" % exc, ctx.vault)
            if ok:
                res.verified = True
            else:
                res.status = FAILED
                res.message = "领取请求已发但二次核验未通过：" + res.message
        return res

    def status(self, ctx: Context):
        step = self.spec.get("status_request")
        if step:
            code, body = http_request(step, ctx)
            if _check_rules(body, code, step.get("claimed_json") or self.spec.get("claimed_json")):
                return TaskResult(ALREADY, self._message(body, "今日已领取"), amount=self._amount(body), verified=True)
            if _match_already_text(body, step.get("claimed_text")):
                return TaskResult(ALREADY, self._message(body, "今日已领取"), amount=self._amount(body), verified=True)
            if step.get("ready_text") and _match_already_text(body, step["ready_text"]):
                return TaskResult(READY, self._message(body, "今日待领取"), amount=self._amount(body))
            if step.get("expect_json"):
                return TaskResult(READY if _check_rules(body, code, step["expect_json"]) else UNAVAILABLE,
                                  self._message(body, "查询完成"), amount=self._amount(body))
            if 200 <= code < 300:
                return TaskResult(READY, self._message(body, "当前状态可领取/可执行"), amount=self._amount(body))
            return TaskResult(FAILED, self._message(body, "状态查询失败 HTTP %d" % code))
        if self.spec.get("readonly") is True:
            code, body = http_request(self.spec.get("request") or {}, ctx)
            res = self._classify(code, body, self.spec.get("request") or {}, is_claim=False, vault=ctx.vault)
            if res.status == ALREADY and self.category == "积分":
                return TaskResult(READY, res.message or "接口正常（只读探测）", amount=res.amount)
            return res
        return None

    def _exec_http_step(self, step: dict, ctx: Context, is_claim: bool) -> TaskResult:
        code, body = http_request(step, ctx)
        res = self._classify(code, body, step, is_claim, vault=ctx.vault)
        # 把原始返回（脱敏后）写入 detail 供排错查看
        raw = json.dumps(body, ensure_ascii=False) if not isinstance(body, str) else body
        res.detail = redact(raw[:600], ctx.vault)
        return res

    def _run_command(self, ctx: Context) -> TaskResult:
        cmd = render(self.spec.get("command", ""), ctx)
        if not cmd:
            return TaskResult(FAILED, "command 配方缺少 command 字段")
        timeout = int(self.spec.get("timeout", ctx.timeout or 60))
        kwargs = {"capture_output": True, "text": True, "timeout": timeout, "shell": isinstance(cmd, str)}
        if os.name == "nt":
            kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
        proc = subprocess.run(cmd, **kwargs)
        out = (proc.stdout or "") + (proc.stderr or "")
        clean = redact(out.strip()[:800], ctx.vault)
        if proc.returncode == 0:
            if self.category == "积分":
                return TaskResult(CLAIMED, "命令执行成功", amount=self.points_value, detail=clean)
            return TaskResult(DONE, "命令执行成功", detail=clean)
        return TaskResult(FAILED, "退出码 %d" % proc.returncode, detail=clean)
