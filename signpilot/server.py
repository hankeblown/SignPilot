"""本地安全 HTTP API：随机会话令牌 + Origin/Host 校验防 CSRF 与 DNS Rebinding + SSE 实时事件。"""
import json
import mimetypes
import os
import queue
import secrets
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import WEB_DIR, VERSION, ensure_dirs
from .config import load_config, save_config
from .curl_import import build_recipe_from_curl, check_secret_leak
from .models import RecipeInfo
from .vault import redact


class ApiServer:
    def __init__(self, registry, vault, storage, runner, notify_test_fn=None, on_shutdown=None, on_open_window=None):
        self.registry = registry
        self.vault = vault
        self.storage = storage
        self.runner = runner
        self.notify_test_fn = notify_test_fn
        self.on_shutdown = on_shutdown
        self.on_open_window = on_open_window
        self.token = secrets.token_urlsafe(32)
        self.httpd = None
        self.port = 0
        self._clients = set()
        self._clients_lock = threading.Lock()
        self._stop_pump = threading.Event()
        self._pump_thread = threading.Thread(target=self._pump_events, daemon=True)
        self._pump_thread.start()

    def _pump_events(self):
        while not self._stop_pump.is_set():
            try:
                ev = self.runner.events.get(timeout=0.5)
            except queue.Empty:
                continue
            msg = f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
            with self._clients_lock:
                dead = []
                for q in list(self._clients):
                    try:
                        q.put_nowait(msg)
                    except Exception:
                        dead.append(q)
                for q in dead:
                    self._clients.discard(q)

    def start(self) -> int:
        handler_cls = self._make_handler()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        t = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        t.start()
        return self.port

    def stop(self):
        self._stop_pump.set()
        if self.httpd:
            try:
                self.httpd.shutdown()
                self.httpd.server_close()
            except Exception:
                pass

    def _make_handler(self):
        srv = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt, *args):
                pass

            def handle(self):
                try:
                    super().handle()
                except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError):
                    pass

            # ---------- 安全校验 ----------
            def _security_ok(self, is_post: bool):
                host = (self.headers.get("Host") or "").split(":")[0].lower()
                if host not in ("127.0.0.1", "localhost"):
                    return False, "非法 Host 头（已拦截 DNS Rebinding）"
                origin = self.headers.get("Origin")
                if origin:
                    oh = urllib.parse.urlparse(origin).hostname or ""
                    if oh.lower() not in ("127.0.0.1", "localhost"):
                        return False, "非法跨站 Origin（已拦截 CSRF）"
                if self.path.startswith("/api/") or is_post:
                    qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                    tok = self.headers.get("X-SignPilot-Token") or (qs.get("token") or [""])[0]
                    if not secrets.compare_digest(tok or "", srv.token):
                        return False, "会话令牌无效或缺失"
                return True, ""

            def _send_json(self, code, obj):
                body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                try:
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.send_header("X-Frame-Options", "DENY")
                    self.end_headers()
                    self.wfile.write(body)
                except Exception:
                    pass

            def _read_body(self):
                n = int(self.headers.get("Content-Length") or 0)
                if n > 2 * 1024 * 1024:
                    raise ValueError("请求体过大")
                raw = self.rfile.read(n) if n else b"{}"
                return json.loads(raw.decode("utf-8") or "{}")

            def do_OPTIONS(self):
                # 明确拒绝跨域预检，绝不返回 Access-Control-Allow-Origin
                self.send_response(405)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_GET(self):
                u = urllib.parse.urlparse(self.path)
                path = u.path
                if path == "/api/stream":
                    ok, msg = self._security_ok(False)
                    if not ok:
                        return self._send_json(403, {"ok": False, "message": msg})
                    return self._handle_sse()

                if path.startswith("/api/"):
                    ok, msg = self._security_ok(False)
                    if not ok:
                        return self._send_json(403, {"ok": False, "message": msg})

                if path == "/" or path == "/index.html":
                    return self._serve_index()
                if path == "/favicon.ico":
                    self.send_response(204)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if path in ("/style.css", "/app.js"):
                    return self._serve_static(path.lstrip("/"))
                if path.startswith("/api/"):
                    return self._handle_get_api(path, urllib.parse.parse_qs(u.query))
                self._send_json(404, {"ok": False, "message": "Not Found"})

            def do_POST(self):
                ok, msg = self._security_ok(True)
                if not ok:
                    return self._send_json(403, {"ok": False, "message": msg})
                path = urllib.parse.urlparse(self.path).path
                try:
                    body = self._read_body()
                except Exception as exc:
                    return self._send_json(400, {"ok": False, "message": f"JSON 解析失败：{exc}"})
                try:
                    return self._handle_post_api(path, body)
                except Exception as exc:
                    return self._send_json(500, {"ok": False, "message": redact(str(exc), srv.vault)[:300]})

            # ---------- 页面与静态资源 ----------
            def _serve_index(self):
                p = os.path.join(WEB_DIR, "index.html")
                with open(p, encoding="utf-8") as fh:
                    html = fh.read()
                inject = f'<script>window.__SP_TOKEN__={json.dumps(srv.token)};window.__SP_VERSION__={json.dumps(VERSION)};</script>'
                html = html.replace("</head>", inject + "</head>", 1)
                data = html.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Security-Policy",
                                 "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self'")
                self.end_headers()
                self.wfile.write(data)

            def _serve_static(self, fn):
                p = os.path.normpath(os.path.join(WEB_DIR, fn))
                if not p.startswith(os.path.normpath(WEB_DIR)) or not os.path.isfile(p):
                    return self._send_json(404, {"ok": False})
                ctype = mimetypes.guess_type(p)[0] or "application/octet-stream"
                data = open(p, "rb").read()
                self.send_response(200)
                self.send_header("Content-Type", ctype + ("; charset=utf-8" if "text" in ctype or "javascript" in ctype else ""))
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                self.wfile.write(data)

            # ---------- SSE ----------
            def _handle_sse(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.end_headers()
                q = queue.Queue(maxsize=500)
                with srv._clients_lock:
                    srv._clients.add(q)
                try:
                    self.wfile.write(b": connected\n\n")
                    self.wfile.flush()
                    while True:
                        try:
                            msg = q.get(timeout=15)
                        except queue.Empty:
                            msg = ": ping\n\n"
                        self.wfile.write(msg.encode("utf-8") if isinstance(msg, str) else msg)
                        self.wfile.flush()
                except Exception:
                    pass
                finally:
                    with srv._clients_lock:
                        srv._clients.discard(q)

            # ---------- API ----------
            def _handle_get_api(self, path, qs):
                if path == "/api/state":
                    return self._send_json(200, srv._state_payload())
                if path == "/api/history":
                    limit = int((qs.get("limit") or ["100"])[0])
                    return self._send_json(200, {"ok": True, "rows": srv.storage.recent(limit)})
                if path == "/api/url/auto_status":
                    from .login_capture import get_task
                    tid = (qs.get("task_id") or [""])[0]
                    t = get_task(tid)
                    # 任务报告中的 Cookie 已在服务端暂存，不重复附带任何明文
                    return self._send_json(200, {"ok": True, "task": t})
                if path == "/api/recipe/yaml":
                    rid = (qs.get("id") or [""])[0]
                    r = srv.registry.get(rid)
                    from .yamlutil import dump_yaml
                    if r is not None and hasattr(r, "spec"):
                        return self._send_json(200, {"ok": True, "yaml": dump_yaml(r.spec)})
                    return self._send_json(404, {"ok": False, "message": "该配方不是 YAML 配方"})
                self._send_json(404, {"ok": False, "message": "未知接口"})

            def _handle_post_api(self, path, body):
                if path == "/api/run":
                    ids = body.get("ids") or None
                    mode = body.get("mode", "claim")
                    if mode not in ("claim", "status"):
                        return self._send_json(400, {"ok": False, "message": "mode 只能为 claim 或 status"})
                    auto_exit = bool(body.get("auto_exit", False))
                    res = srv.runner.run_async(ids=ids, mode=mode, auto_exit=auto_exit)
                    return self._send_json(200, res)

                if path == "/api/config":
                    cfg = save_config(body)
                    return self._send_json(200, {"ok": True, "config": cfg})

                if path == "/api/vault":
                    k = str(body.get("key") or "").strip()
                    v = body.get("value")
                    if not k:
                        return self._send_json(400, {"ok": False, "message": "key 不能为空"})
                    if body.get("delete"):
                        srv.vault.delete(k)
                    elif v is not None and str(v) != "":
                        srv.vault.set(k, str(v))
                    else:
                        return self._send_json(400, {"ok": False, "message": "value 不能为空（删除请传 delete=true）"})
                    return self._send_json(200, {"ok": True, "vault_status": srv.vault.status()})

                if path == "/api/import/curl":
                    curl = str(body.get("curl") or "")
                    out = build_recipe_from_curl(
                        curl, name=body.get("name", ""), recipe_id=body.get("recipe_id", ""),
                        category=body.get("category", "积分"), points_value=body.get("points_value"),
                        idempotency_hint=body.get("idempotency_hint", "已签到"),
                    )
                    leaks = check_secret_leak(out["spec"])
                    if body.get("save"):
                        if leaks:
                            return self._send_json(400, {"ok": False, "message": "配方存在明文密钥风险：" + "; ".join(leaks)})
                        srv.vault.set_many(out["secrets"])
                        from .yamlutil import dump_yaml
                        rid = srv.registry.save_custom_yaml(dump_yaml(out["spec"]))
                        out["recipe_id"] = rid
                        return self._send_json(200, {"ok": True, "saved": True,
                                                     "recipe_id": rid, "secret_keys": out["secret_keys"]})
                    return self._send_json(200, {"ok": True, "saved": False, "yaml": out["yaml"],
                                                 "recipe_id": out["recipe_id"],
                                                 "secret_keys": out["secret_keys"], "leaks": leaks})

                if path == "/api/recipe/save":
                    from .yamlutil import load_yaml, dump_yaml
                    text = str(body.get("yaml") or "")
                    spec = load_yaml(text)
                    if not isinstance(spec, dict):
                        return self._send_json(400, {"ok": False, "message": "YAML 解析结果不是对象"})
                    leaks = check_secret_leak(spec)
                    if leaks:
                        return self._send_json(400, {"ok": False, "message": "安全检查未通过：" + "; ".join(leaks)})
                    rid = srv.registry.save_custom_yaml(dump_yaml(spec))
                    return self._send_json(200, {"ok": True, "recipe_id": rid})

                if path == "/api/recipe/delete":
                    rid = str(body.get("id") or "")
                    ok = srv.registry.delete_custom(rid)
                    return self._send_json(200, {"ok": ok})

                if path == "/api/recipe/toggle":
                    rid = str(body.get("id") or "")
                    enabled = bool(body.get("enabled", True))
                    cfg = save_config({"recipe_enabled": {rid: enabled}})
                    return self._send_json(200, {"ok": True, "config": cfg})

                if path == "/api/recipe/verify_yaml":
                    from .yamlutil import load_yaml
                    try:
                        spec = load_yaml(str(body.get("yaml") or ""))
                        leaks = check_secret_leak(spec) if isinstance(spec, dict) else ["YAML 不是对象"]
                        if not isinstance(spec, dict) or ("request" not in spec and spec.get("kind") != "command"):
                            leaks.append("缺少 request 或 kind: command 定义")
                        return self._send_json(200, {"ok": not leaks, "leaks": leaks})
                    except Exception as exc:
                        return self._send_json(200, {"ok": False, "leaks": [str(exc)]})

                if path == "/api/notify/test":
                    fn = srv.notify_test_fn
                    if not fn:
                        return self._send_json(400, {"ok": False, "message": "推送通道未初始化"})
                    from .models import TaskResult, CLAIMED
                    res = fn([TaskResult(CLAIMED, "这是一条测试推送，你的云端/本地通知已接通", amount=100, verified=True).to_dict() | {"name": "SignPilot"}])
                    return self._send_json(200, res if isinstance(res, dict) else {"ok": True})

                if path == "/api/ai/build":
                    from .ai_builder import generate_with_ai
                    out = generate_with_ai(
                        str(body.get("input") or ""), api_key=srv.vault.get("ai.key"),
                        base_url=body.get("base_url") or load_config().get("ai_base_url", ""),
                        model=body.get("model") or load_config().get("ai_model", ""),
                        name=body.get("name", ""), recipe_id=body.get("recipe_id", ""),
                    )
                    leaks = check_secret_leak(out["spec"])
                    return self._send_json(200, {"ok": True, "yaml": out["yaml"],
                                                 "recipe_id": out["recipe_id"], "leaks": leaks})

                if path == "/api/export":
                    bundle = srv.registry.export_bundle(body.get("ids") or None)
                    os.makedirs(os.path.join(os.path.dirname(srv.vault.path), "exports"), exist_ok=True)
                    out_p = os.path.join(os.path.dirname(srv.vault.path), "exports",
                                         "signpilot_recipes_%s.json" % time.strftime("%Y%m%d_%H%M%S"))
                    json.dump(bundle, open(out_p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
                    return self._send_json(200, {"ok": True, "path": out_p, "count": len(bundle["recipes"])})

                if path == "/api/cloud/prepare":
                    # 为普通用户一键生成：1) 含全部安全 YAML 的 zip 包 2) 需要添加的 GitHub Secret 名称清单
                    import re
                    import zipfile
                    from .yamlutil import dump_yaml
                    from .engine import YamlRecipe
                    recipes = [r for r in srv.registry.all() if isinstance(r, YamlRecipe)]
                    # 收集全部声明的密钥项并关联平台名
                    secret_rows = []
                    seen_keys = set()
                    for r in recipes:
                        for s in getattr(r, "vault_schema", []) or []:
                            k = str(s.get("key") or "").strip()
                            if not k or k in seen_keys:
                                continue
                            seen_keys.add(k)
                            gh = "SIGNPILOT_SECRET_" + re.sub(r"[^A-Za-z0-9]", "_", k).upper()
                            # 简洁名也能被 SECRETS_JSON 自动映射
                            short = re.sub(r"[^A-Za-z0-9]", "_", k).upper()
                            secret_rows.append({
                                "key": k,
                                "github_name": short,
                                "github_name_full": gh,
                                "label": s.get("label") or k,
                                "recipe_name": r.name,
                                "configured": srv.vault.has(k),
                            })
                    # 推送通知密钥也加入提示（不暴露值）
                    secret_rows.append({
                        "key": "notify.webhook", "github_name": "NOTIFY_WEBHOOK",
                        "github_name_full": "SIGNPILOT_SECRET_NOTIFY_WEBHOOK",
                        "label": "手机推送通知地址（不需要推送可不填）", "recipe_name": "全局推送",
                        "configured": srv.vault.has("notify.webhook"),
                    })
                    desktop = os.path.join(os.path.expanduser("~"), "Desktop")
                    out_dir = desktop if os.path.isdir(desktop) else os.path.join(os.path.dirname(srv.vault.path), "exports")
                    os.makedirs(out_dir, exist_ok=True)
                    zip_path = os.path.join(out_dir, "SignPilot云端配置包.zip")
                    guide_lines = [
                        "SignPilot 云端自动签到 - 3 步搞定（电脑关机也能领）",
                        "",
                        "第 1 步：把这个压缩包解压，里面有一个 my_recipes 文件夹。",
                        "        把它放到你 Fork 的 SignPilot 仓库里（和 README.md 同一层），然后提交（git add / commit / push）。",
                        "",
                        "第 2 步：打开 GitHub 仓库网页 -> Settings -> Secrets and variables -> Actions -> New repository secret。",
                        "        按下面清单逐个添加（Name 填英文代号，Secret 粘贴对应的 Cookie/网址）：",
                    ]
                    for s in secret_rows:
                        guide_lines.append(f"          {s['github_name']:<32}  <- {s['recipe_name']} - {s['label']}（本机已填写: {'是' if s['configured'] else '否'}）")
                    guide_lines += [
                        "",
                        "第 3 步：打开仓库上方的 Actions 页面 -> 左侧点 SignPilot Daily Cloud -> 点 Enable workflow（启用）。",
                        "        点右侧 Run workflow 可以先手动测试一次。之后每天会自动运行，失败了会自动发 Issue 提醒你。",
                    ]
                    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                        zf.writestr("操作步骤.txt", "\n".join(guide_lines))
                        for r in recipes:
                            zf.writestr(f"my_recipes/{r.recipe_id}.yaml", dump_yaml(r.spec))
                    return self._send_json(200, {"ok": True, "zip_path": zip_path,
                                                 "recipe_count": len(recipes), "secrets": secret_rows})

                if path == "/api/open_window":
                    if not srv.on_open_window:
                        return self._send_json(400, {"ok": False, "message": "未注册窗口回调"})
                    try:
                        srv.on_open_window()
                        return self._send_json(200, {"ok": True})
                    except Exception as exc:
                        import traceback
                        err_txt = traceback.format_exc()
                        try:
                            with open(os.path.join(os.path.dirname(srv.vault.path), "app_error.log"), "a", encoding="utf-8") as fh:
                                fh.write(err_txt + "\n")
                        except Exception:
                            pass
                        return self._send_json(500, {"ok": False, "message": str(exc), "trace": err_txt[-800:]})

                if path == "/api/agents/scan":
                    from .agent_scan import scan_installed_agents
                    res = scan_installed_agents()
                    # 顺带附上每个内置适配器当前是否已在配方列表里启用
                    return self._send_json(200, {"ok": True, **res})

                if path == "/api/agents/check":
                    # 并发对本机内置适配器执行只读状态查询（不领取、不写历史）
                    from concurrent.futures import ThreadPoolExecutor, as_completed
                    from .engine import Context
                    ids = body.get("ids") or []
                    out = {}

                    def _q(rid):
                        r = srv.registry.get(rid)
                        if r is None or not hasattr(r, "status"):
                            return {"status": "NONE", "message": "无内置检测接口"}
                        try:
                            ctx = Context(vault=srv.vault, timeout=20)
                            res = r.status(ctx)
                            if res is None:
                                return {"status": "NONE", "message": "不支持只读状态查询"}
                            return {"status": res.status, "message": res.message, "amount": res.amount, "ok": res.ok}
                        except Exception as exc:
                            return {"status": "FAILED", "message": str(exc)[:120]}

                    with ThreadPoolExecutor(max_workers=max(1, min(4, len(ids)))) as pool:
                        futs = {pool.submit(_q, rid): rid for rid in ids}
                        for f in as_completed(futs):
                            rid = futs[f]
                            try:
                                out[rid] = f.result(timeout=45)
                            except Exception as exc:
                                out[rid] = {"status": "TIMEOUT", "message": f"查询超时（{str(exc)[:60]}）"}
                    return self._send_json(200, {"ok": True, "results": out})

                if path == "/api/url/detect":
                    from .url_detector import detect_signin_from_url
                    rep = detect_signin_from_url(str(body.get("url") or ""),
                                                name_hint=str(body.get("name") or ""),
                                                try_claim=bool(body.get("try_claim", True)))
                    return self._send_json(200, rep)

                if path == "/api/url/auto_login":
                    from .login_capture import start_auto_login_task
                    try:
                        tid = start_auto_login_task(str(body.get("url") or ""),
                                                    name_hint=str(body.get("name") or ""),
                                                    try_claim=bool(body.get("try_claim", True)))
                        return self._send_json(200, {"ok": True, "task_id": tid})
                    except ValueError as ve:
                        return self._send_json(400, {"ok": False, "message": str(ve)})

                if path == "/api/url/cancel":
                    from .login_capture import cancel_task
                    cancel_task(str(body.get("task_id") or ""))
                    return self._send_json(200, {"ok": True})

                if path == "/api/url/save":
                    from .url_detector import save_detected_session
                    try:
                        rid = save_detected_session(srv.registry, srv.vault,
                                                    str(body.get("session_token") or ""),
                                                    str(body.get("spec_id") or ""),
                                                    str(body.get("yaml") or ""),
                                                    str(body.get("name") or ""))
                    except ValueError as ve:
                        return self._send_json(400, {"ok": False, "message": str(ve)})
                    # 更新开关配置确保启用
                    cfg = load_config()
                    en = dict(cfg.get("recipe_enabled") or {})
                    en[rid] = True
                    save_config({"recipe_enabled": en})
                    return self._send_json(200, {"ok": True, "recipe_id": rid})

                if path == "/api/autostart":
                    from . import autostart
                    try:
                        st = autostart.set_enabled(bool(body.get("enabled", False)))
                        return self._send_json(200, {"ok": True, "enabled": st})
                    except Exception as exc:
                        return self._send_json(500, {"ok": False, "message": str(exc)[:160]})

                if path == "/api/shutdown":
                    self._send_json(200, {"ok": True})
                    if srv.on_shutdown:
                        threading.Thread(target=srv.on_shutdown, daemon=True).start()
                    return

                self._send_json(404, {"ok": False, "message": "未知接口"})

        return Handler

    def _state_payload(self):
        cfg = load_config()
        stats = self.storage.get_stats(cfg.get("minutes_per_platform", 1.5))
        # 每个配方最近一次历史记录
        last_hist = {}
        for row in self.storage.recent(300):
            rid = row["recipe_id"]
            if rid not in last_hist:
                last_hist[rid] = row
        items = []
        enabled_override = cfg.get("recipe_enabled") or {}
        disabled = set(cfg.get("disabled") or [])
        for r in self.registry.all():
            info: RecipeInfo = r.to_info()
            d = info.to_dict()
            d["enabled"] = enabled_override.get(r.recipe_id, r.enabled and r.recipe_id not in disabled)
            rec = self.runner.recent.get(r.recipe_id)
            if rec:
                d["last_status"] = rec.get("status", "")
                d["last_message"] = rec.get("message", "")
                d["last_amount"] = rec.get("amount")
                d["last_verified"] = bool(rec.get("verified"))
                d["last_run_at"] = rec.get("ts", "")
                d["duration_ms"] = rec.get("duration_ms", 0)
            elif r.recipe_id in last_hist:
                h = last_hist[r.recipe_id]
                d["last_status"] = h["status"]
                d["last_message"] = h["message"]
                d["last_amount"] = h["amount"] if h["amount"] else None
                d["last_verified"] = bool(h["verified"])
                d["last_run_at"] = h["ts"]
            items.append(d)
        # 未显式启用过的内置配方排在后面，自定义启用排前面
        items.sort(key=lambda x: (not x["enabled"], x["source"] != "builtin-local", x["recipe_id"]))
        with self.runner._lock_log:
            logs = list(self.runner.live_log[-120:])
        from .scheduler import next_run_info
        from . import autostart
        try:
            auto_on = autostart.is_enabled()
        except Exception:
            auto_on = False
        return {
            "ok": True, "version": VERSION, "active": self.runner.active, "mode": self.runner.mode,
            "recipes": items, "stats": stats, "heatmap": self.storage.heatmap(14),
            "config": cfg, "vault_status": self.vault.status(), "logs": logs,
            "schedule_next": next_run_info(cfg), "autostart": auto_on,
        }
