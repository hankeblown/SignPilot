"""一键 Demo：启动本地演示平台，完整演示 失败 → 自愈 → 领取 → 幂等 → 账本 的闭环。

演示环境与正式环境完全隔离：演示能力、演示密钥、演示账本都写入 <home>/demo（CLI）
或 <home>/demo-sandbox（控制台试用演示），不会进入真实收益统计。
"""
import os
import tempfile
import time
from .. import __version__

from ..infra.demo_platform import DEMO_CREDITS, DEMO_READ_CREDITS, DEMO_TOKEN, DemoPlatform

DEMO_ID = "demo_station"
READER_ID = "demo_reader"


def build_demo_manifest(base_url: str) -> dict:
    auth = {"Authorization": "Bearer {{vault.demo_station.token}}"}
    return {
        "schema": "signpilot.capability/v1",
        "id": DEMO_ID,
        "name": "Demo 积分站",
        "description": "本地演示平台（无需真实账号）：模拟每日签到、接口升级与自愈。",
        "category": "积分",
        "trust": "builtin",
        "version": "1.0.0",
        "runtime": "http",
        "risk": "low",
        "enabled": True,
        "points_value": DEMO_CREDITS,
        "permissions": {
            "network": {"hosts": ["127.0.0.1"], "methods": ["GET", "POST"], "allow_local": True},
            "secrets": ["demo_station.token"],
            "side_effects": ["claim"],
        },
        "request": {
            "method": "POST",
            "url": base_url + "/api/claim",
            "headers": auth,
            "json": {},
        },
        "assert": {
            "success": {"http_in": [200], "field": "code", "equals": 0, "strict": True},
            "already": {"http_in": [200], "field": "code", "equals": 1001, "strict": True},
            "auth_expired": {"http_in": [401, 403]},
        },
        "verify": {
            "request": {"method": "GET", "url": base_url + "/api/status", "headers": auth},
            "expect": {"field": "checked_in", "equals": True, "strict": True},
        },
        "status_request": {
            "method": "GET",
            "url": base_url + "/api/status",
            "quota": {"remaining": "data.remaining", "limit": "data.limit", "unit": "积分"},
            "headers": auth,
            "claimed": {"field": "checked_in", "equals": True, "strict": True},
            "ready": {"field": "checked_in", "equals": False, "strict": True},
        },
        "amount": {"field": "data.credits", "kind": "real"},
        "message_field": "msg",
        "consent": {"requires_confirmation": True},
    }


def build_reader_manifest(base_url: str) -> dict:
    """第二个演示能力：结构稳定、始终可用，用来展示多服务账本与幂等。"""
    auth = {"Authorization": "Bearer {{vault.demo_reader.token}}"}
    return {
        "schema": "signpilot.capability/v1",
        "id": READER_ID,
        "name": "Demo 阅读站",
        "description": "本地演示平台：每日阅读奖励，接口稳定（用于对比自愈场景）。",
        "category": "积分",
        "trust": "builtin",
        "version": "1.0.0",
        "runtime": "http",
        "risk": "low",
        "enabled": True,
        "points_value": DEMO_READ_CREDITS,
        "permissions": {
            "network": {"hosts": ["127.0.0.1"], "methods": ["GET", "POST"], "allow_local": True},
            "secrets": ["demo_reader.token"],
            "side_effects": ["claim"],
        },
        "request": {"method": "POST", "url": base_url + "/api/read/claim", "headers": auth, "json": {}},
        "assert": {
            "success": {"http_in": [200], "field": "code", "equals": 0, "strict": True},
            "already": {"http_in": [200], "field": "code", "equals": 1001, "strict": True},
            "auth_expired": {"http_in": [401, 403]},
        },
        "verify": {
            "request": {"method": "GET", "url": base_url + "/api/read/status", "headers": auth},
            "expect": {"field": "checked_in", "equals": True, "strict": True},
        },
        "status_request": {
            "method": "GET", "url": base_url + "/api/read/status", "headers": auth,
            "claimed": {"field": "checked_in", "equals": True, "strict": True},
            "ready": {"field": "checked_in", "equals": False, "strict": True},
        },
        "amount": {"field": "data.credits", "kind": "real"},
        "message_field": "msg",
        "consent": {"requires_confirmation": True},
    }


def seed_demo(runtime, platform: DemoPlatform):
    runtime.registry.save_user(build_demo_manifest(platform.base_url))
    runtime.registry.save_user(build_reader_manifest(platform.base_url))
    runtime.vault.set("demo_station.token", DEMO_TOKEN)
    runtime.vault.set("demo_reader.token", DEMO_TOKEN)
    return runtime.registry.get(DEMO_ID)


class _DemoApprover:
    """演示流程内部的人类读码替身：只在 demo 内部捕获弹窗确认码并回填，不暴露任何外部接口。"""

    def __init__(self):
        self.code = ""

    def __call__(self, info, code):
        self.code = str(code or "")
        return True


def _approved_run(runtime, **kwargs):
    """演示专用：模拟人类从弹窗读出确认码并输入，完成一次确认码授权流程。"""
    old = runtime.approvals.prompter
    approver = _DemoApprover()
    runtime.approvals.prompter = approver
    try:
        res = runtime.runner.run(**kwargs)
        if res.get("needs_confirmation") and approver.code:
            res = runtime.runner.run(approval_code=approver.code, **kwargs)
        return res
    finally:
        runtime.approvals.prompter = old


def _isolated_runtime(runtime, subdir: str):
    """Never erase a pre-existing folder or share a running demo's data."""
    from ..runtime import Runtime
    home = runtime.home if isinstance(runtime, Runtime) else os.path.expanduser(runtime)
    os.makedirs(home, exist_ok=True)
    demo_home = os.path.join(home, subdir)
    try:
        os.mkdir(demo_home)
    except FileExistsError:
        demo_home = tempfile.mkdtemp(prefix=subdir + "-", dir=home)
    return Runtime(demo_home, demo=True)


def run_live_demo(runtime) -> dict:
    """在隔离的演示目录中启动演示平台并执行完整闭环（供控制台「试用演示」调用）。

    演示使用独立的 demo-sandbox 目录，已有同名目录时自动加后缀。
    """
    platform = DemoPlatform().start()
    try:
        return _live_steps(runtime, platform)
    finally:
        platform.stop()


def _live_steps(runtime, platform):
    platform.set_legacy(False)
    demo_rt = _isolated_runtime(runtime, "demo-sandbox")
    seed_demo(demo_rt, platform)
    steps = []

    r1 = _approved_run(demo_rt, ids=[DEMO_ID, READER_ID], action="claim")
    steps.append({"title": "旧能力领取（模拟平台改版，积分站失败）", "results": r1.get("results") or []})

    h = demo_rt.compiler.heal(DEMO_ID, apply=True)
    steps.append({
        "title": "自愈编译器探测新接口并应用候选修复",
        "ok": bool(h.get("ok")), "message": h.get("message", ""), "diff": h.get("diff") or [],
    })

    r2 = _approved_run(demo_rt, ids=[DEMO_ID, READER_ID], action="claim")
    steps.append({"title": "修复后再次领取（二次核验）", "results": r2.get("results") or []})

    r3 = _approved_run(demo_rt, ids=[DEMO_ID, READER_ID], action="claim")
    steps.append({"title": "再次领取（幂等去重，不重复计收益）", "results": r3.get("results") or []})

    rep = demo_rt.ledger.report(days=30)
    chain = rep.get("chain") or {}
    steps.append({
        "title": "账本校验",
        "chain": chain, "today_real": rep.get("today_real"), "total_real": rep.get("total_real"),
    })
    summary = (
        f"（模拟演示数据，不计入真实账本）今日演示到账 +{rep.get('today_real', 0)} · "
        f"演示账本哈希链：{'通过' if chain.get('ok') else '异常'}（{chain.get('count', 0)} 条回执）"
    )
    return {"ok": True, "steps": steps, "platform": platform.base_url, "summary": summary,
            "isolated": True, "demo_home": demo_rt.home}


def _print_results(res: dict):
    for item in res.get("results") or []:
        amt = f" · 真实 +{item['amount_real']}" if item.get("amount_real") else ""
        est = f" · 估算 {item['amount_estimated']}" if item.get("amount_estimated") else ""
        print(f"  [{item['status']}] {item['name']}：{item['message']}{amt}{est}")


def run_demo(runtime, serve: bool = False, open_browser: bool = False, port: int = 0):
    platform = DemoPlatform().start()
    srv = None
    try:
        platform.set_legacy(False)  # 模拟平台已经升级：旧接口返回 404
        demo_rt = _isolated_runtime(runtime, "demo")
        seed_demo(demo_rt, platform)
        runtime = demo_rt

        print("=" * 68)
        print(f"SignPilot {__version__} · 一键演示：失败 → 自愈 → 领取 → 幂等 → 账本")
        print("=" * 68)
        print(f"[准备] 演示平台：{platform.base_url}（旧接口已下线，新版接口为 /api/v2/*）")
        print(f"[准备] 演示隔离目录：{runtime.home}（模拟数据不计入真实账本）")

        print("\n[1/5] 用旧能力领取（Demo 积分站预期失败：接口已变更；阅读站正常成功）")
        r1 = _approved_run(runtime, ids=[DEMO_ID, READER_ID], action="claim")
        _print_results(r1)

        print("\n[2/5] 自愈编译器探测新接口并 dry-run（应用候选修复）")
        h = runtime.compiler.heal(DEMO_ID, apply=True)
        if not h.get("ok"):
            print("  自愈失败：", h.get("message"))
            return 1
        for d in h.get("diff") or []:
            if d["field"].startswith("request.url") or d["field"].startswith("status_request.url"):
                print(f"  {d['field']}: {d['old']}  ->  {d['new']}")
        print(f"  dry-run：{h['dry_run']['message']}；{h['message']}")

        print("\n[3/5] 应用修复后再次领取（预期成功并二次核验）")
        r2 = _approved_run(runtime, ids=[DEMO_ID, READER_ID], action="claim")
        _print_results(r2)

        print("\n[4/5] 再领取一次（预期幂等命中，且账本不重复计收益）")
        r3 = _approved_run(runtime, ids=[DEMO_ID, READER_ID], action="claim")
        _print_results(r3)
        r4 = runtime.runner.run(ids=[DEMO_ID, READER_ID], action="status")
        _print_results(r4)

        print("\n[5/5] 价值报告与账本校验")
        rep = runtime.ledger.report(days=30)
        print(f"  今日真实到账：+{rep['today_real']} · 估算：{rep['today_estimated']}")
        print(f"  累计真实到账：+{rep['total_real']} · 成功率：{rep['success_rate']}% · 连续：{rep['streak_days']} 天")
        print(f"  账本哈希链：{'通过' if rep['chain']['ok'] else '异常'}（{rep['chain']['count']} 条回执）")

        if serve:
            from .http_api import ApiServer
            srv = ApiServer(runtime, port=port)
            srv.start()
            print("\n" + "-" * 68)
            print(f"控制台已启动：{srv.url}", flush=True)
            print("在浏览器打开上面的地址即可查看实时看板；按 Ctrl+C 结束演示。")
            print("-" * 68)
            if open_browser:
                try:
                    import webbrowser
                    webbrowser.open(srv.url)
                except Exception:
                    pass
            try:
                while True:
                    time.sleep(0.5)
            except KeyboardInterrupt:
                print("\n演示结束。")
        else:
            print("\n提示：运行 `signpilot demo --open` 可重新演示并打开模拟看板。")
            print(f'      查看本次模拟账本：signpilot --home "{runtime.home}" report')
        return 0
    finally:
        if srv:
            srv.stop()
        platform.stop()
