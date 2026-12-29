"""SignPilot 命令行入口。"""
import argparse
import json
import os
import re
import sys
import time

from .. import __version__
from ..core.errors import SignPilotError
from ..core.manifest import load_capability_file
from ..core import timeutil
from ..runtime import Runtime, default_home
from .. import yamlutil


def _inject_secrets_from_json():
    """云端支持：把 GitHub Actions 的 SECRETS_JSON 注入为 SIGNPILOT_SECRET_* 环境变量。"""
    raw = os.environ.get("SECRETS_JSON")
    if not raw:
        return
    try:
        data = json.loads(raw)
    except Exception:
        return
    if not isinstance(data, dict):
        return
    for k, v in data.items():
        if not v or not isinstance(v, str):
            continue
        if str(k).startswith("SIGNPILOT_SECRET_"):
            os.environ.setdefault(str(k), v)
        else:
            name = "SIGNPILOT_SECRET_" + re.sub(r"[^A-Za-z0-9]", "_", str(k)).upper()
            os.environ.setdefault(name, v)


def _rt(args):
    return Runtime(args.home or None, extra_dirs=getattr(args, "recipe_dir", None) or None)


def _print_json(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def _selected_ids(value):
    # An omitted filter selects enabled platforms. An explicit empty filter selects none.
    return None if value is None else [x.strip() for x in value.split(",") if x.strip()]


def _print_results(res: dict):
    if not res.get("ok") and res.get("message") and not res.get("needs_confirmation"):
        print(res["message"])
    for item in res.get("results") or []:
        amt = f" · 真实 +{item['amount_real']}" if item.get("amount_real") else ""
        est = f" · 估算 {item['amount_estimated']}" if item.get("amount_estimated") else ""
        quota = (item.get("extra") or {}).get("quota")
        balance = ""
        if quota is not None:
            limit = f" / {quota['limit']}" if quota.get("limit") is not None else ""
            balance = f" · 剩余 {quota['remaining']}{limit} {quota['unit']}"
        print(f"[{item['status']:<10}] {item['name']}：{item['message']}{amt}{est}{balance}")
    if res.get("needs_confirmation"):
        print("\n以下能力需要人工授权确认（首次运行、中高风险或授权已变化）：")
        for s in res["needs_confirmation"]:
            print(f"  - {s['name']}（{s['service']}）：访问 {', '.join(s['hosts'])}，使用 {', '.join(s['secrets']) or '无密钥'}")
        if res.get("approval_id"):
            print(f"授权请求：{res['approval_id']}（{res.get('expires_in', 60)} 秒内有效）")
        if res.get("prompt_shown"):
            print("当前进程未完成确认。请在本机交互终端重新发起领取，并在同一进程内输入新确认码。")
        elif res.get("approval_hint"):
            print(res["approval_hint"])
    summary = res.get("summary")
    if summary:
        print(f"汇总：{summary}")


def _exit_code(res: dict) -> int:
    if any(r.get("status") == "FAILED" for r in res.get("results") or []):
        return 1
    if res.get("needs_confirmation"):
        return 3
    return 0 if res.get("ok") else 1


# ---------------- 子命令 ----------------
def cmd_init(args):
    rt = _rt(args)
    print(f"数据目录已就绪：{rt.home}")
    print("  - capabilities/  能力 manifest")
    print("  - vault.bin      加密保险箱")
    print("  - history.db     回执账本")
    print("  - settings.json  非敏感设置")
    return 0


def _build_doctor_bundle(rt, out_path: str = "") -> dict:
    """生成脱敏诊断包（zip）：系统信息、能力列表、账本校验、最近记录与审计，不含任何密钥明文。"""
    import platform
    import zipfile
    from ..infra.vault import redact

    out_path = (out_path or "").strip()
    if out_path:
        path = os.path.abspath(out_path)
        out_dir = os.path.dirname(path)
    else:
        out_dir = os.path.join(rt.home, "exports")
        path = os.path.join(out_dir, "SignPilot诊断包.zip")
    os.makedirs(out_dir, exist_ok=True)

    caps = []
    for c in rt.registry.list():
        caps.append({
            "id": c.id, "name": c.name, "runtime": c.runtime, "trust": c.trust,
            "risk": c.risk, "enabled": c.enabled, "hosts": c.hosts, "secrets": c.secrets,
        })
    cfg = rt.settings.load()
    safe_cfg = {k: v for k, v in cfg.items() if not any(x in k.lower() for x in ("webhook", "key", "token", "secret"))}
    rep = rt.ledger.report(30)
    runs = []
    for r in rt.ledger.recent(50):
        item = {k: r.get(k) for k in (
            "ts", "service_id", "service_name", "action", "status", "amount_real",
            "amount_estimated", "verified", "error_code", "runner",
        )}
        item["message"] = redact(r.get("message") or "", rt.vault)
        runs.append(item)
    audits = []
    for a in rt.ledger.audits(50):
        item = dict(a)
        item["detail"] = redact(item.get("detail") or "", rt.vault)
        audits.append(item)
    info = {
        "version": __version__,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "home": rt.home,
        "vault_status": rt.vault.status(),
        "registry_errors": rt.registry.errors(),
        "capabilities": caps,
        "settings": safe_cfg,
        "chain": rep.get("chain"),
        "today_real": rep.get("today_real"),
        "total_real": rep.get("total_real"),
        "recent_runs": runs,
        "recent_audits": audits,
    }
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("diagnostics.json", json.dumps(info, ensure_ascii=False, indent=2))
        zf.writestr(
            "README.txt",
            "SignPilot 脱敏诊断包：包含系统信息、能力清单、保险箱 key 状态（仅是否配置，不含值）、"
            "账本哈希链校验、最近运行记录与审计。所有文本已脱敏，不含任何密钥明文。",
        )
    return {"ok": True, "path": path, "size": os.path.getsize(path)}


def cmd_doctor(args):
    rt = _rt(args)
    caps = rt.registry.list()
    report = rt.ledger.report(30)
    print(f"SignPilot {__version__}")
    print(f"home: {rt.home}")
    print(f"capabilities: {len(caps)} 个（registry errors: {len(rt.registry.errors())}）")
    for fn, err in rt.registry.errors().items():
        print(f"  [损坏] {fn}: {err}")
    print(f"vault keys: {len(rt.vault.status())} 个")
    print(f"ledger receipts: {report['chain']['count']} 条，哈希链：{'通过' if report['chain']['ok'] else '异常'}")
    print(f"settings: {json.dumps(rt.settings.load(), ensure_ascii=False)}")
    if getattr(args, "bundle", False):
        try:
            res = _build_doctor_bundle(rt, getattr(args, "out", "") or "")
            print(f"诊断包已生成：{res['path']}（{res['size']} 字节，已脱敏）")
        except Exception as exc:
            print(f"诊断包生成失败：{exc}", file=sys.stderr)
            return 1
    return 0


def cmd_capability(args):
    rt = _rt(args)
    sub = args.cap_cmd or "list"
    if sub == "list":
        caps = rt.registry.list()
        if not caps:
            print("还没有能力。运行 `signpilot demo` 或 `signpilot import-curl` 添加一个。")
            return 0
        print(f"{'ID':<24}{'名称':<20}{'信任':<10}{'风险':<8}{'启用':<6}缺少密钥")
        for c in caps:
            missing = [k for k in c.secrets if not rt.vault.has(k)]
            print(f"{c.id:<24}{c.name:<20}{c.trust:<10}{c.risk:<8}{'是' if c.enabled else '否':<6}{','.join(missing) or '-'}")
        for fn, err in rt.registry.errors().items():
            print(f"[损坏] {fn}: {err}")
        return 0
    if sub == "show":
        cap = rt.registry.get(args.id)
        if cap is None:
            print(f"能力不存在：{args.id}", file=sys.stderr)
            return 2
        print(yamlutil.dump_yaml(cap.raw))
        return 0
    if sub in ("validate", "lint"):
        try:
            cap = load_capability_file(args.file)
        except SignPilotError as exc:
            print(f"[FAIL] {exc}")
            return 1
        if sub == "validate":
            print(f"[OK] {cap.id} manifest 合法")
            return 0
        issues = rt.registry.lint(cap)
        if not issues:
            print(f"[OK] {cap.id} 未发现问题")
            return 0
        for i in issues:
            print(i)
        return 0 if not any(i.startswith("[明文密钥]") or i.startswith("[越权引用]") for i in issues) else 1
    if sub == "add":
        try:
            cap = load_capability_file(args.file)
            saved = rt.registry.save_user(cap.raw)
            rt.ledger.audit("user", "capability.add", saved.id, "ok", args.file)
            print(f"已添加能力：{saved.id}（{saved.name}）")
            return 0
        except Exception as exc:
            print(f"添加失败：{exc}", file=sys.stderr)
            return 1
    if sub == "remove":
        ok = rt.registry.remove_user(args.id)
        if ok:
            rt.ledger.audit("user", "capability.remove", args.id, "ok", "")
        print("已删除" if ok else "未找到该用户能力")
        return 0 if ok else 2
    return 2


def cmd_vault(args):
    rt = _rt(args)
    sub = args.vault_cmd or "status"
    if sub == "set":
        value = args.value
        if value is None:
            value = sys.stdin.readline().rstrip("\n") if not sys.stdin.isatty() else input(f"输入 {args.key} 的值（不回显请用管道）：")
        if not value:
            print("值不能为空", file=sys.stderr)
            return 1
        rt.vault.set(args.key, value)
        rt.invalidate_secret_checks([args.key])
        rt.ledger.audit("user", "vault.set", args.key, "ok", "")
        print(f"已保存密钥：{args.key}（状态：{'已配置' if rt.vault.has(args.key) else '未配置'}）")
        return 0
    if sub == "rm":
        removed = rt.vault.delete(args.key)
        if removed:
            rt.invalidate_secret_checks([args.key])
        print("已删除" if removed else "未找到")
        return 0
    st = rt.vault.status()
    if not st:
        print("保险箱为空")
    for k, v in st.items():
        print(f"{'✓' if v else '·'} {k}")
    return 0


def _write_ledger_export(path: str, res: dict, signing_key: str = "", runtime=None) -> str:
    """把本次运行结果导出为云端账本 JSON（供桌面端 import-ledger 回传合并）。"""
    settings = getattr(runtime, "settings", None)
    registry = getattr(runtime, "registry", None)
    default_offset = timeutil.resolve_offset(None, settings)
    now = timeutil.now_in(default_offset).strftime("%Y-%m-%d %H:%M:%S")
    rows = []
    for item in res.get("results") or []:
        sid = item.get("service_id") or ""
        cap = registry.get(sid) if registry is not None and sid else None
        offset = timeutil.resolve_offset(cap, settings)
        row_now = timeutil.now_in(offset)
        rows.append({
            "ts": row_now.strftime("%Y-%m-%d %H:%M:%S"),
            "date": row_now.strftime("%Y-%m-%d"),
            "service_id": item.get("service_id") or "",
            "service_name": item.get("name") or item.get("service_id") or "",
            "action": item.get("action") or "claim",
            "status": item.get("status") or "",
            "amount_real": int(item.get("amount_real") or 0),
            "amount_estimated": int(item.get("amount_estimated") or 0),
            "verified": bool(item.get("verified")),
            "message": item.get("message") or "",
            "error_code": item.get("error_code") or "",
            "runner": "cloud",
        })
    out_path = os.path.abspath(path)
    parent = os.path.dirname(out_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    payload = {"app": "SignPilot", "version": __version__, "exported_at": now, "runs": rows}
    key = str(signing_key or "").strip()
    if key:
        import hashlib
        import hmac
        blob = json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        payload["signature"] = hmac.new(key.encode("utf-8"), blob.encode("utf-8"), hashlib.sha256).hexdigest()
        payload["sig_alg"] = "HMAC-SHA256"
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    return out_path


def cmd_import_ledger(args):
    rt = _rt(args)
    path = args.path
    if path.startswith(("http://", "https://")):
        try:
            r = rt.http.request("GET", path, timeout=20)
            if not (200 <= r.status < 300):
                raise ValueError(f"HTTP {r.status}")
            data = json.loads(r.text)
        except Exception as exc:
            print(f"下载云端账本失败：{exc}", file=sys.stderr)
            return 1
    else:
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception as exc:
            print(f"读取云端账本失败：{exc}", file=sys.stderr)
            return 1
    rows = data.get("runs") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        print("云端账本格式不正确（需要 {runs: [...]} 或数组）", file=sys.stderr)
        return 1
    signature = str(data.get("signature") or "") if isinstance(data, dict) else ""
    key = rt.ledger.cloud_ledger_key()
    trusted = bool(signature) and rt.ledger.verify_export(rows, signature, key)
    res = rt.ledger.import_cloud_rows(rows, trusted=trusted)
    res["verified"] = trusted
    rt.ledger.audit("user", "ledger.import_cloud", path[:120], "ok",
                    f"inserted={res['inserted']} skipped={res['skipped']} trusted={trusted}")
    if args.json:
        _print_json(res)
    else:
        print(f"云端账本已导入：新增 {res['inserted']} 条，跳过重复 {res['skipped']} 条")
        if not trusted:
            print("提示：该账本未通过签名校验，已按未验签降级导入（verified=False、真实到账清零）。")
    return 0


def _import_cloud_consents(rt):
    """云端模式：从桌面导出的 my_recipes/consents.json 导入 low 风险且权限指纹一致的 consent。"""
    for base in (os.path.join(os.getcwd(), "my_recipes"), os.path.join(rt.home, "my_recipes")):
        path = os.path.join(base, "consents.json")
        if not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception:
            continue
        entries = data.get("consents") if isinstance(data, dict) else data
        if not isinstance(entries, list):
            continue
        for e in entries:
            if not isinstance(e, dict):
                continue
            cid = str(e.get("id") or "")
            cap = rt.registry.get(cid)
            if cap is None or cap.risk != "low":
                continue
            phash = rt.policy.permission_hash(cap)
            if str(e.get("permission_hash") or "") != phash:
                continue
            if not rt.ledger.has_consent(cid, phash):
                rt.ledger.grant_consent(cid, rt.policy.summary(cap))
                rt.ledger.audit("cloud", "consent.import", cid, "ok", "云端配置包预授权（仅 low 风险）")


def cmd_run(args):
    rt = _rt(args)
    ids = _selected_ids(args.ids)
    cloud = bool(getattr(args, "cloud", False))
    if cloud:
        _import_cloud_consents(rt)
    channel = "cloud" if cloud else ("cli-auto" if args.yes else "cli")
    # 独立 CLI 进程同样能弹出原生确认码窗口；人类可在同一交互终端输入确认码后继续
    interactive = not args.json and not args.dry_run and not cloud and sys.stdin is not None and sys.stdin.isatty()
    if interactive and rt.approvals.prompter is None:
        from ..infra.native_dialog import show_approval_code
        rt.approvals.prompter = show_approval_code
    res = rt.runner.run(ids=ids, action="claim", dry_run=args.dry_run, channel=channel,
                        approval_code=str(getattr(args, "approval_code", "") or ""))
    if interactive and res.get("needs_confirmation") and res.get("prompt_shown") and res.get("approval_id"):
        try:
            code = input("请输入桌面弹窗中的 6 位确认码（直接回车取消）：").strip()
        except (EOFError, KeyboardInterrupt):
            code = ""
        if re.match(r"^\d{6}$", code):
            completed = res.get("results") or []
            res = rt.runner.run(ids=ids, action="claim", dry_run=args.dry_run,
                                channel=channel, approval_code=code)
            res["results"] = completed + (res.get("results") or [])
    out_path = getattr(args, "ledger_out", "") or os.environ.get("SIGNPILOT_LEDGER_OUT") or ""
    if out_path and not args.dry_run:
        try:
            res["ledger_out"] = _write_ledger_export(out_path, res, signing_key=rt.ledger.cloud_ledger_key(), runtime=rt)
        except Exception as exc:
            res["ledger_out_error"] = str(exc)[:160]
    if args.json:
        _print_json(res)
    elif res.get("dry_run"):
        print("Dry-run 计划：")
        for s in res.get("plan") or []:
            print(f"  - {s['name']}（{s['service']}）risk={s['risk']} hosts={s['hosts']} secrets={s['secrets']}")
        _print_results(res)
    else:
        _print_results(res)
        note = res.get("notification") or {}
        if note.get("sent"):
            print(f"通知：{note.get('title')}")
    return _exit_code(res)


def cmd_status(args):
    rt = _rt(args)
    ids = _selected_ids(args.ids)
    res = rt.runner.run(ids=ids, action="status")
    if args.json:
        _print_json(res)
    else:
        _print_results(res)
    return _exit_code(res)


def cmd_ledger(args):
    rt = _rt(args)
    if args.verify:
        v = rt.ledger.verify_chain()
        _print_json(v)
        return 0 if v["ok"] else 1
    rows = rt.ledger.recent(args.limit)
    if args.json:
        _print_json({"ok": True, "rows": rows})
        return 0
    if not rows:
        print("账本为空")
        return 0
    print(f"{'时间':<20}{'服务':<16}{'状态':<12}{'真实':<6}{'估算':<6}说明")
    for r in rows:
        print(f"{r['ts']:<20}{r['service_id']:<16}{r['status']:<12}{r['amount_real']:<6}{r['amount_estimated']:<6}{r['message']}")
    return 0


def cmd_stability(args):
    report = _rt(args).runner.stability.report(args.days)
    if args.json:
        _print_json(report)
        return 0
    print(f"本机实际记录 {report['start']} 至 {report['end']}  有样本 {report['covered_days']}/{args.days} 天  "
          f"连续 {report['consecutive_days']} 天  三个平台都有记录 {report['all_platform_days']} 天")
    for p in report["platforms"]:
        print(p["name"], f"有样本 {p['covered_days']} 天，已领 {p['claims']['success']} 笔，已核对积分数 {p['with_amount']} 笔")
        for key, name in (("checks", "查询"), ("claims", "领取")):
            m = p[key]
            rates = (f"成功 {m['success_rate']}% 失败 {m['failure_rate']}%" if m["attempts"] else "暂无样本")
            elapsed = f"平均 {m['mean_ms']} ms  P95 {m['p95_ms']} ms" if m["timed"] else "暂无耗时"
            print(f"  {name} {m['attempts']} 次  {rates}  结果未知 {m['uncertain']}  跳过 {m['skipped']}  {elapsed}")
    return 0


def cmd_report(args):
    rt = _rt(args)
    rep = rt.ledger.report(days=args.days)
    if args.json:
        _print_json(rep)
        return 0
    def points(real, pending):
        if not pending:
            return f"+{real}" if real else "0"
        prefix = f"+{real}，另有 " if real else ""
        return f"{prefix}{pending} 笔积分数量待核对"

    print(f"价值报告（近 {rep['days']} 天）")
    for title, key in (("今日", "today"), ("区间", "period"), ("累计", "total")):
        print(f"  {title}到账 {points(rep[key + '_real'], rep[key + '_pending_amount'])}（估算 {rep[key + '_estimated']}）")
    rate = f"{rep['success_rate']}%" if rep["success_rate"] is not None else "暂无样本"
    print(f"  成功 {rep['success_count']} 次 / 失败 {rep['failure_count']} 次 / 未确认 {rep['uncertain_count']} 次 · 成功率 {rate}")
    print(f"  连续 {rep['streak_days']} 天 · 活跃 {rep['active_days']} 天 · 节省约 {rep['minutes_saved']} 分钟")
    print(f"  账本哈希链：{'通过' if rep['chain']['ok'] else '异常'}（{rep['chain']['count']} 条）")
    for b in rep["by_service"]:
        print(f"  - {b['name']}　到账 {points(b['real'], b['pending_amount'])} / 估算 {b['estimated']} · 最近 {b['last_status']}")
    return 0


def cmd_heal(args):
    rt = _rt(args)
    res = rt.compiler.heal(args.id, apply=args.apply)
    if args.json:
        _print_json(res)
        return 0 if res.get("ok") else 1
    if not res.get("ok"):
        print("自愈失败：", res.get("message"))
        return 1
    print(f"候选修复（dry-run：{res['dry_run']['message']}）")
    for d in res.get("diff") or []:
        print(f"  {d['field']}: {d['old']}  ->  {d['new']}")
    print(res.get("message"))
    return 0


def cmd_import_curl(args):
    from ..app.import_service import build_manifest_from_curl
    rt = _rt(args)
    raw = args.curl or ""
    if not raw:
        if args.source and args.source != "-":
            with open(args.source, encoding="utf-8") as fh:
                raw = fh.read()
        else:
            raw = sys.stdin.read()
    try:
        built = build_manifest_from_curl(raw, cid=args.id or "", name=args.name or "", category=args.category or "积分")
    except Exception as exc:
        print(f"导入失败：{exc}", file=sys.stderr)
        return 1
    rt.save_service_secrets(built["secrets"])
    saved = rt.registry.save_user(built["manifest"])
    rt.ledger.audit("user", "capability.import_curl", saved.id, "ok", f"{len(built['secrets'])} secrets")
    print(f"已导入能力：{saved.id}（{saved.name}），密钥已存入保险箱：{', '.join(built['secrets'].keys()) or '无'}")
    for w in built["warnings"]:
        print("  [提醒]", w)
    for issue in rt.registry.lint(saved):
        print("  [lint]", issue)
    print(f"下一步：signpilot run --ids {saved.id} --dry-run")
    return 0


def cmd_mcp(args):
    from .mcp_server import serve
    rt = _rt(args)
    serve(rt)
    return 0


def cmd_serve(args):
    from .http_api import ApiServer
    from .scheduler import DailyScheduler
    from ..infra.native_dialog import show_approval_code
    rt = _rt(args)
    rt.approvals.prompter = show_approval_code
    srv = ApiServer(rt, port=args.port)
    srv.start()
    print(f"SignPilot 控制台：{srv.url}", flush=True)

    def _scheduled(reason):
        rt.runner.log(f"定时任务触发：{reason}")
        import threading
        threading.Thread(target=lambda: rt.runner.run(pending_only=True, action="claim", channel="schedule"),
                         daemon=True).start()

    scheduler = DailyScheduler(rt.settings.load, _scheduled, state_file=os.path.join(rt.home, "schedule_fired.json"))
    scheduler.start()
    print("按 Ctrl+C 结束。", flush=True)
    if args.open:
        try:
            import webbrowser
            webbrowser.open(srv.url)
        except Exception:
            pass
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        scheduler.stop()
        srv.stop()
    return 0


def cmd_desktop(args):
    from .desktop import hide_console_window, run_desktop
    if getattr(args, "background", False) or getattr(args, "hide_console", False):
        hide_console_window()
    rt = _rt(args)
    return run_desktop(
        rt,
        background=bool(getattr(args, "background", False)),
        open_window=not getattr(args, "no_window", False),
        autorun=bool(getattr(args, "autorun", False)),
        port=int(getattr(args, "port", 0) or 0),
    )


def cmd_export(args):
    from ..app.export_service import export_bundle, prepare_cloud_bundle
    rt = _rt(args)
    if args.cloud:
        res = prepare_cloud_bundle(rt)
        if args.json:
            _print_json(res)
        else:
            print(f"云端配置包已生成：{res['zip_path']}（{res['recipe_count']} 个能力）")
            for s in res["secrets"]:
                print(f"  {s['github_name']:<32} <- {s['recipe_name']} · {s['label']}（本机已填写: {'是' if s['configured'] else '否'}）")
        return 0
    res = export_bundle(rt, ids=[x.strip() for x in (args.ids or "").split(",") if x.strip()] or None)
    if args.json:
        _print_json(res)
    else:
        print(f"能力包已导出：{res['path']}（{res['count']} 个能力）")
    return 0


def cmd_demo(args):
    from .demo import run_demo
    return run_demo(args.home or default_home(), serve=not args.no_serve, open_browser=args.open, port=args.port)


def cmd_config(args):
    rt = _rt(args)
    if args.set:
        updates = {}
        for pair in args.set:
            if "=" not in pair:
                print(f"格式应为 key=value：{pair}", file=sys.stderr)
                return 1
            k, v = pair.split("=", 1)
            if v.lower() in ("true", "false"):
                v = v.lower() == "true"
            elif v.isdigit():
                v = int(v)
            updates[k.strip()] = v
        cfg = rt.settings.update(updates)
        print(json.dumps(cfg, ensure_ascii=False, indent=2))
        return 0
    print(json.dumps(rt.settings.load(), ensure_ascii=False, indent=2))
    return 0


# ---------------- 解析器 ----------------
def build_parser():
    p = argparse.ArgumentParser(
        prog="signpilot",
        description="SignPilot · 本地优先的 AI 工具每日额度管理助手（桌面 / CLI / Web / MCP）",
    )
    p.add_argument("--home", default="", help="数据目录（默认 ~/.signpilot 或 SIGNPILOT_HOME）")
    p.add_argument("--version", action="version", version=f"SignPilot {__version__}")
    p.add_argument("--background", action="store_true", help="后台模式（开机自启用）：不打开窗口，驻留托盘与定时器")
    p.add_argument("--autorun", action="store_true", help="启动后立即领取一次")
    p.add_argument("--recipe-dir", action="append", default=[], help="额外加载 YAML 配方目录（可多次指定）")
    sub = p.add_subparsers(dest="cmd")

    sub.add_parser("init", help="初始化数据目录")
    s = sub.add_parser("doctor", help="自检：能力、保险箱、账本与设置；--bundle 生成脱敏诊断包")
    s.add_argument("--bundle", action="store_true", help="生成脱敏诊断包（zip）")
    s.add_argument("--out", default="", help="诊断包输出路径（默认 ~/.signpilot/exports/SignPilot诊断包.zip）")

    cap = sub.add_parser("capability", help="能力管理：list/show/validate/lint/add/remove")
    csub = cap.add_subparsers(dest="cap_cmd")
    csub.add_parser("list")
    for name, argument in (("show", "id"), ("validate", "file"), ("lint", "file"),
                           ("add", "file"), ("remove", "id")):
        csub.add_parser(name).add_argument(argument)

    vault = sub.add_parser("vault", help="保险箱：set/status/rm")
    vsub = vault.add_subparsers(dest="vault_cmd")
    s = vsub.add_parser("set")
    s.add_argument("key")
    s.add_argument("value", nargs="?")
    vsub.add_parser("rm").add_argument("key")
    vsub.add_parser("status")

    s = sub.add_parser("run", help="领取（需要人工确认时输入桌面弹窗显示的 6 位确认码）")
    s.add_argument("--ids", help="只运行指定能力，逗号分隔")
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--yes", "-y", action="store_true",
                   help="仅复用已有低风险授权（映射 channel=cli-auto，不等同于人工确认）")
    s.add_argument("--approval-code", default="", help="人类从桌面弹窗读出并输入的 6 位确认码")
    s.add_argument("--cloud", action="store_true", help="云端模式：仅允许 risk=low 且已有有效 consent 的能力")
    s.add_argument("--json", action="store_true")
    s.add_argument("--ledger-out", default="", help="把本次运行结果导出为云端账本 JSON（也可用环境变量 SIGNPILOT_LEDGER_OUT）")

    s = sub.add_parser("import-ledger", help="导入云端账本（文件路径或 URL），幂等合并进本地账本与哈希链")
    s.add_argument("path", help="云端账本 JSON 路径或 URL")
    s.add_argument("--json", action="store_true")

    s = sub.add_parser("status", help="只读查询今日状态（不写账本）")
    s.add_argument("--ids", help="只查询指定能力，逗号分隔")
    s.add_argument("--json", action="store_true")

    s = sub.add_parser("ledger", help="查看回执账本 / 校验哈希链")
    s.add_argument("--limit", type=int, default=30)
    s.add_argument("--json", action="store_true")
    s.add_argument("--verify", action="store_true")

    s = sub.add_parser("stability", help="查看本机三平台查询与领取统计")
    s.add_argument("--days", type=int, choices=(7, 14), default=7)
    s.add_argument("--json", action="store_true")

    s = sub.add_parser("report", help="价值报告")
    s.add_argument("--days", type=int, default=30)
    s.add_argument("--json", action="store_true")

    s = sub.add_parser("heal", help="自愈：探测新接口并生成候选修复")
    s.add_argument("id")
    s.add_argument("--apply", action="store_true", help="确认应用候选修复")
    s.add_argument("--json", action="store_true")

    s = sub.add_parser("import-curl", help="从 cURL 导入能力（密钥自动入保险箱）")
    s.add_argument("source", nargs="?", default="-", help="cURL 文本文件路径，或 - 表示标准输入")
    s.add_argument("--curl", default="", help="直接传入 cURL 文本")
    s.add_argument("--id", default="")
    s.add_argument("--name", default="")
    s.add_argument("--category", default="积分")

    sub.add_parser("mcp", help="以 MCP Server 方式运行（stdio）")

    s = sub.add_parser("serve", help="启动本地 Web 控制台")
    s.add_argument("--port", type=int, default=0)
    s.add_argument("--open", action="store_true")

    s = sub.add_parser("demo", help="一键演示：失败 → 自愈 → 领取 → 幂等 → 账本")
    s.add_argument("--no-serve", action="store_true", help="不启动 Web 控制台")
    s.add_argument("--open", action="store_true", help="自动打开浏览器")
    s.add_argument("--port", type=int, default=0)

    s = sub.add_parser("desktop", help="桌面应用模式：托盘 + 独立 Edge 窗口 + 后台定时")
    s.add_argument("--background", action="store_true", help="后台模式：不打开窗口，只驻留托盘与定时器")
    s.add_argument("--no-window", action="store_true", help="启动时不自动打开窗口")
    s.add_argument("--autorun", action="store_true", help="启动后立即领取一次")
    s.add_argument("--hide-console", action="store_true", help="隐藏控制台窗口")
    s.add_argument("--port", type=int, default=0)

    s = sub.add_parser("export", help="导出云端配置包 / 能力包")
    s.add_argument("--cloud", action="store_true", help="生成 GitHub Actions 云端配置包（zip）")
    s.add_argument("--ids", default="", help="只导出指定能力，逗号分隔")
    s.add_argument("--json", action="store_true")

    s = sub.add_parser("config", help="查看或更新设置")
    s.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    return p


def main(argv=None) -> int:
    _inject_secrets_from_json()
    # Windows 控制台 / 管道默认可能是 GBK；统一为 UTF-8，保证中文输出与 JSON / MCP 协议一致
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.cmd:
        # 无参数（例如双击 exe）：启动桌面壳（托盘 + 独立 Edge 窗口 + 后台定时）
        from .desktop import hide_console_window, run_desktop
        hide_console_window()
        rt = _rt(args)
        return run_desktop(
            rt, background=bool(args.background), open_window=not args.background,
            autorun=bool(args.autorun),
        )
    handlers = {
        "init": cmd_init,
        "doctor": cmd_doctor,
        "capability": cmd_capability,
        "vault": cmd_vault,
        "run": cmd_run,
        "status": cmd_status,
        "import-ledger": cmd_import_ledger,
        "ledger": cmd_ledger,
        "report": cmd_report,
        "stability": cmd_stability,
        "heal": cmd_heal,
        "import-curl": cmd_import_curl,
        "mcp": cmd_mcp,
        "serve": cmd_serve,
        "demo": cmd_demo,
        "desktop": cmd_desktop,
        "export": cmd_export,
        "config": cmd_config,
    }
    fn = handlers.get(args.cmd)
    if fn is None:
        parser.print_help()
        return 2
    try:
        return int(fn(args) or 0)
    except SignPilotError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n已取消。", file=sys.stderr)
        return 130
