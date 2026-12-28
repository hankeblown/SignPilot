"""MCP Server（stdio，JSON-RPC 2.0，换行分隔）：把 SignPilot 的领取、状态与报告能力暴露给 AI 助手。

工具：list_services / check_status / claim / vault_status / explain_failure / report
注意：stdout 只输出协议消息，所有日志走 stderr。
"""
import json
import sys

from .. import __version__
from ..core.models import ERROR_HINTS

PROTOCOL_VERSION = "2024-11-05"

TOOLS = [
    {
        "name": "list_services",
        "description": "列出所有能力服务及其状态、健康度、缺少的密钥与授权状态。",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "check_status",
        "description": "只读查询服务今日状态（不领取、不写账本）。",
        "inputSchema": {
            "type": "object",
            "properties": {"service_ids": {"type": "array", "items": {"type": "string"}}},
            "additionalProperties": False,
        },
    },
    {
        "name": "claim",
        "description": ("执行领取。首次/中高风险需要人类确认：桌面弹窗会显示 6 位确认码，"
                        "必须由人类把确认码告诉你，再带 approval_code 重试；AI 不能自行确认或伪造授权。"),
        "inputSchema": {
            "type": "object",
            "properties": {
                "service_ids": {"type": "array", "items": {"type": "string"}},
                "dry_run": {"type": "boolean", "default": False},
                "approval_token": {"type": "string", "description": "一次性授权令牌（仅内部/兼容用，通常使用 approval_code）"},
                "approval_code": {"type": "string", "description": "人类从桌面弹窗读出并告知你的 6 位确认码"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "vault_status",
        "description": "查看密钥配置状态（只返回布尔值，绝不返回明文）。",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "explain_failure",
        "description": "解释一次失败回执的原因，并给出可执行的下一步建议。",
        "inputSchema": {
            "type": "object",
            "properties": {"run_id": {"type": "string"}},
            "required": ["run_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "report",
        "description": "生成价值报告：真实到账、估算额度、成功率、连续天数与账本校验状态。",
        "inputSchema": {
            "type": "object",
            "properties": {"days": {"type": "integer", "default": 30, "minimum": 1, "maximum": 365}},
            "additionalProperties": False,
        },
    },
]


def _tool_list_services(runtime):
    out = []
    for s in runtime.state_services():
        out.append({
            "id": s["id"], "name": s["name"], "description": s["description"],
            "trust": s["trust"], "risk": s["risk"], "enabled": s["enabled"],
            "missing_secrets": s["missing_secrets"], "consent": s["consent"],
            "last_status": s["last_status"], "last_message": s["last_message"],
            "last_run_at": s["last_run_at"], "hosts": s["hosts"],
            "daily": s["daily"],
        })
    return {"ok": True, "services": out}


def _tool_vault_status(runtime):
    keys = set()
    for cap in runtime.registry.list():
        keys.update(cap.secrets)
    keys.add("ledger.signing_key")
    return {"ok": True, "vault": {k: runtime.vault.has(k) for k in sorted(keys)}}


def _tool_explain_failure(runtime, args):
    run_id = str(args.get("run_id") or "")
    if not run_id:
        return {"ok": False, "message": "缺少 run_id"}
    row = next((r for r in runtime.ledger.recent(500) if r["id"] == run_id), None)
    if row is None:
        return {"ok": False, "message": f"未找到回执 {run_id}"}
    code = row.get("error_code") or ""
    return {
        "ok": True,
        "run_id": row["id"],
        "service_id": row["service_id"],
        "service_name": row["service_name"],
        "status": row["status"],
        "error_code": code,
        "message": row["message"],
        "ts": row["ts"],
        "hint": ERROR_HINTS.get(code, "请查看服务配置与最近回执详情。"),
        "can_heal": code == "SCHEMA_CHANGED",
    }


def call_tool(runtime, name: str, args: dict) -> dict:
    args = args if isinstance(args, dict) else {}
    if name == "list_services":
        return _tool_list_services(runtime)
    if name == "check_status":
        ids = args.get("service_ids")
        return runtime.runner.run(ids=ids, action="status")
    if name == "claim":
        ids = args.get("service_ids")
        res = runtime.runner.run(
            ids=ids, action="claim",
            dry_run=bool(args.get("dry_run", False)),
            channel="mcp",
            approval_token=str(args.get("approval_token") or ""),
            approval_code=str(args.get("approval_code") or ""),
        )
        if res.get("needs_confirmation"):
            if res.get("prompt_shown"):
                res["next_step"] = (
                    "桌面弹窗已显示 6 位确认码，请人类把确认码告诉你，再带 approval_code 重试。"
                    "AI 不能自行确认。"
                )
            else:
                res["next_step"] = (
                    "当前进程无法显示图形确认窗口（无 GUI 或已禁用弹窗）。"
                    "请在有桌面的本机终端交互运行 `signpilot run`，或在桌面应用/控制台完成确认；"
                    "确认码不会通过 API/MCP 返回，AI 不能自行确认。"
                )
        return res
    if name == "vault_status":
        return _tool_vault_status(runtime)
    if name == "explain_failure":
        return _tool_explain_failure(runtime, args)
    if name == "report":
        try:
            days = int(args.get("days") or 30)
        except Exception:
            days = 30
        return runtime.ledger.report(days=days)
    return {"ok": False, "message": f"未知工具：{name}"}


def dispatch(runtime, req: dict):
    if not isinstance(req, dict):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
    method = req.get("method")
    mid = req.get("id")
    params = req.get("params") or {}

    if method == "notifications/initialized" or (isinstance(method, str) and method.startswith("notifications/")):
        return None

    if method == "initialize":
        result = {
            "protocolVersion": params.get("protocolVersion") or PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "signpilot", "version": __version__},
        }
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}}

    if method == "tools/call":
        name = str(params.get("name") or "")
        args = params.get("arguments") or {}
        try:
            data = call_tool(runtime, name, args)
            text = json.dumps(data, ensure_ascii=False, indent=2)
            result = {"content": [{"type": "text", "text": text}], "isError": False}
        except Exception as exc:
            result = {"content": [{"type": "text", "text": f"工具执行失败：{exc}"}], "isError": True}
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    if mid is None:
        return None
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {method}"}}


def serve(runtime, stdin=None, stdout=None):
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    # 独立 MCP 进程（stdio 长驻）也必须在首次/中高风险领取时展示 6 位确认码弹窗：
    # 确认码只展示给人类，AI 仍必须由人类告知确认码后带 approval_code 重试。
    if getattr(runtime, "approvals", None) is not None and runtime.approvals.prompter is None:
        try:
            from ..infra.native_dialog import show_approval_code
            runtime.approvals.prompter = show_approval_code
        except Exception:
            pass
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            try:
                resp = dispatch(runtime, req)
            except Exception as exc:
                resp = {"jsonrpc": "2.0", "id": req.get("id") if isinstance(req, dict) else None,
                        "error": {"code": -32603, "message": str(exc)[:200]}}
        if resp is not None:
            stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            stdout.flush()
