"""内置本机客户端适配器：WorkBuddy、Trae CN、Qoder CN（读取本机登录态，无需手动复制 Cookie）。

安全约束（v2.4 加固）：
- 所有 HTTP 请求都走禁重定向 opener（防止 3xx 把 Cookie/Token 带到未声明域名）；
- 不再动态执行外部脚本（WorkBuddy 的 exec_module 路径已移除）；
- 缺少登录态 / 登录失效统一抛 AdapterAuthError，由运行服务映射为 AUTH_EXPIRED。
"""
import json
import os
import re
import time
import urllib.error
import urllib.request
from urllib.parse import quote

from dataclasses import dataclass
from typing import Optional

from ..core.models import ALREADY, CLAIMED, FAILED, READY, SKIPPED, UNAVAILABLE, UNVERIFIED, Result
from .crypto import aes_cbc_decrypt, chromium_v10_decrypt, read_chromium_key


class AdapterAuthError(RuntimeError):
    """登录态缺失或已失效。"""


@dataclass
class TaskResult:
    """兼容 v1 适配器的轻量结果对象；由 BuiltinCapability 转换为 v2 的 Result。"""
    status: str
    message: str = ""
    amount: Optional[int] = None
    verified: bool = False
    detail: str = ""
    extra: Optional[dict] = None
    error_code: str = ""


def _uncertain():
    return TaskResult(UNVERIFIED, "领取请求可能已送达。请在官方客户端核对，今天不会再次提交。",
                      error_code="CLAIM_UNCERTAIN")


def _points(value):
    # No inferred default reward. Booleans, negative values and partial amounts
    # must never become positive receipts through int() conversion.
    return value if type(value) is int and 0 < value <= 2**53 - 1 else 0


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


# 不走系统代理 + 不跟随重定向
_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


def _open_no_redirect(req, timeout=20):
    return _PROXY_OPENER.open(req, timeout=timeout)


class LocalAdapterBase:
    kind = "python"
    source = "builtin-local"
    category = "积分"
    vault_schema = []
    # 内置适配器风险等级必须由适配器类硬编码声明（默认 high，不得从外部 raw 覆盖）
    risk = "high"

    def __init__(self):
        self.version = "1.0"
        # 本机客户端适配器只在 Windows 本机默认启用；Linux（如 GitHub Actions 云端）默认关闭，
        # 避免云端尝试读取不存在的 Windows 客户端路径导致每次定时任务误报失败。
        self.enabled = (os.name == "nt")


# ---------------------------------------------------------------- WorkBuddy
class WorkBuddyAdapter(LocalAdapterBase):
    unavailable_reason = "旧脚本已禁用。请安装 WorkBuddy 并使用 SignPilot Windows 桌面版"
    recipe_id = "workbuddy"
    name = "WorkBuddy"
    description = unavailable_reason
    icon = "W"
    color = "#4f7cff"
    doc = "仅 Windows 桌面版支持通过 Buddy 加油站领取。"
    config_schema = []

    _DISABLED_MSG = (
        "出于安全考虑，已禁用 WorkBuddy 适配器：旧版本会动态执行 ~/.workbuddy 下的外部脚本，"
        "任何可写该路径的进程都能借此在 SignPilot 进程内执行代码。请使用 Windows 桌面版。"
    )

    def _auth(self, ctx):
        raise RuntimeError(self._DISABLED_MSG)

    def run(self, ctx):
        raise RuntimeError(self._DISABLED_MSG)

    def status(self, ctx):
        raise RuntimeError(self._DISABLED_MSG)

    def verify(self, ctx, result):
        raise RuntimeError(self._DISABLED_MSG)


class DesktopWorkBuddyAdapter(LocalAdapterBase):
    """Only the Windows desktop shell supplies the bundled UI Automation client."""
    recipe_id = "workbuddy"
    name = "WorkBuddy"
    risk = "high"
    utc_offset = "+08:00"
    description = "请打开并登录 WorkBuddy，在侧栏的 Buddy 加油站领取每日积分"
    config_schema = []
    desktop_only = True

    def __init__(self, client):
        super().__init__()
        self.enabled = True
        self.client = client
        self.version = "2.0"

    def status(self, ctx):
        action = "show_status" if getattr(ctx, "show_client", False) else "status"
        return self._result(self.client(action, getattr(ctx, "status_timeout", 6.0)), False)

    def run(self, ctx):
        return self._result(self.client("claim", 12.0), True)

    @staticmethod
    def _result(reply, claim):
        if reply == "login":
            raise AdapterAuthError("请在 WorkBuddy 客户端重新登录后查询")
        if reply == "already":
            return TaskResult(ALREADY, "Buddy 加油站显示今日已领取", verified=True)
        match = re.fullmatch(r"(ready|claimed):([1-9][0-9]{0,4})", reply or "")
        if match:
            amount = int(match[2])
            if match[1] == "ready" and not claim:
                return TaskResult(READY, f"Buddy 加油站今日可领 {amount} 积分")
            if match[1] == "claimed" and claim:
                return TaskResult(CLAIMED, f"客户端确认领取成功，活动标注 {amount} 积分",
                                  verified=True, extra={"advertised_amount": amount})
        if reply == "no_offer":
            return TaskResult(UNAVAILABLE, "未找到每日领取卡片，请在加油站查看今日活动",
                              error_code="WB_NO_OFFER")
        if reply == "station":
            return TaskResult(SKIPPED, "每日卡片未显示。需要切换到 WorkBuddy 时，可在详情里点「查看加油站」",
                              error_code="WB_STATION")
        if reply == "closed":
            return TaskResult(UNAVAILABLE, "WorkBuddy 未打开，已跳过，不会自动启动客户端", error_code="WB_CLOSED")
        if reply == "background":
            return TaskResult(UNAVAILABLE, "WorkBuddy 窗口已收起，已跳过，未唤醒客户端",
                              error_code="WB_BACKGROUND")
        if reply == "unreadable":
            return TaskResult(UNVERIFIED, "暂时读不到窗口内容，请从系统托盘打开 WorkBuddy 后再查",
                              error_code="WB_UNREADABLE")
        if reply == "hidden":
            return TaskResult(UNVERIFIED, "请展开 WorkBuddy 侧栏，然后点「查看加油站」",
                              error_code="WB_HIDDEN")
        if reply == "timeout" and not claim:
            return TaskResult(UNVERIFIED, "WorkBuddy 暂未响应，请打开客户端并展开侧栏，再点「查看加油站」",
                              error_code="WB_TIMEOUT")
        if reply == "busy":
            return TaskResult(UNVERIFIED, "WorkBuddy 正在领取，请等待客户端完成后查询", error_code="WB_BUSY")
        if reply == "blocked":
            return TaskResult(UNAVAILABLE, "无法识别 WorkBuddy 窗口，请只打开一个官方客户端主窗口", error_code="WB_BLOCKED")
        if reply == "changed":
            return TaskResult(UNVERIFIED, "未识别到每日奖励，请在加油站查看今日活动", error_code="WB_CHANGED")
        if claim:
            return TaskResult(UNVERIFIED, "未收到明确的领取回执，请先在 WorkBuddy 核对，未自动重试",
                              error_code="WB_UNCERTAIN")
        return TaskResult(UNVERIFIED, "未能确认今日状态，请展开 WorkBuddy 侧栏并查看 Buddy 加油站",
                          error_code="WB_CHANGED")


# ---------------------------------------------------------------- Trae CN
TRA_ENDPOINT = "https://api.trae.cn"
TRA_STATUS = "/trae/api/v2/ug/checkin_credits/status"
TRA_CLAIM = "/trae/api/v2/ug/checkin_credits/claim"
_TRA_P = bytes([82, 9, 106, 213, 48, 54, 165, 56, 191, 64, 163, 158, 129, 243, 215, 251,
                124, 227, 57, 130, 155, 47, 255, 135, 52, 142, 67, 68, 196, 222, 233, 203,
                84, 123, 148, 50, 166, 194, 35, 61, 238, 76, 149, 11, 66, 250, 195, 78,
                8, 46, 161, 102, 40, 217, 36, 178, 118, 91, 162, 73, 109, 139, 209, 37])
_TRA_F = bytes([31, 221, 168, 51, 136, 7, 199, 49, 177, 18, 16, 89, 39, 128, 236, 95,
                96, 81, 127, 169, 25, 181, 74, 13, 45, 229, 122, 159, 147, 201, 156, 239,
                160, 224, 59, 77, 174, 42, 245, 176, 200, 235, 187, 60, 131, 83, 153, 97,
                23, 43, 4, 126, 186, 119, 214, 38, 225, 105, 20, 99, 85, 33, 12, 125])


def _tra_post(path, headers, payload, timeout=20):
    req = urllib.request.Request(TRA_ENDPOINT + path, data=json.dumps(payload).encode("utf-8"),
                                 headers=headers, method="POST")
    try:
        with _open_no_redirect(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read(1 << 20).decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        raw = exc.read(1 << 20)
        if 300 <= exc.code < 400:
            return exc.code, {"message": "目标返回重定向，已拒绝跟随（防止登录态外泄）"}
        try:
            return exc.code, json.loads(raw.decode("utf-8", "replace"))
        except Exception:
            return exc.code, {"message": raw[:200].decode("utf-8", "replace")}


class TraeCNAdapter(LocalAdapterBase):
    recipe_id = "trae_cn"
    risk = "medium"
    name = "Trae CN"
    description = "每日签到积分（本机自动读取登录态）"
    icon = "T"
    color = "#00b96b"
    points_value = 150
    doc = "自动解密本机 Trae CN 会话信封并调用官方签到接口，支持高峰限流提示与状态复核。"
    config_schema = []

    def _headers(self):
        base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming")
        roots = [os.environ["TRAE_USER_DATA_DIR"]] if os.environ.get("TRAE_USER_DATA_DIR") else [
            os.path.join(base, n) for n in ("Trae CN", "Trae", "TRAE SOLO CN")
        ]
        import base64
        import hashlib
        for r in roots:
            p = os.path.join(r, "User", "globalStorage", "storage.json")
            if not os.path.isfile(p):
                continue
            data = json.load(open(p, encoding="utf-8"))
            val = data.get("iCubeAuthInfo://icube.cloudide")
            if not isinstance(val, str) or not val:
                continue
            raw = base64.b64decode(val, validate=True)
            if len(raw) < 102 or raw[:2] != b"tc":
                raise ValueError("Trae 会话信封格式已变化")
            km = raw[6:38]
            digest = hashlib.sha512(km).digest() + bytes(a ^ b for a, b in zip(_TRA_F, _TRA_P))
            master = hashlib.sha512(digest).digest()
            plain = aes_cbc_decrypt(raw[38:], master[:16], master[16:32], strict_padding=False)
            pad = plain[-1]
            if 1 <= pad <= 16:
                plain = plain[:-pad]
            if len(plain) <= 64 or hashlib.sha512(plain[64:]).digest() != plain[:64]:
                raise ValueError("Trae 会话完整性校验失败")
            sess = json.loads(plain[64:].decode("utf-8"))
            headers = {"Content-Type": "application/json",
                       "Authorization": "Cloud-IDE-JWT " + sess["token"],
                       "Accept": "application/json", "User-Agent": "SignPilot/1.0"}
            dev = ""
            for k in data:
                if k.startswith("iCubeAuthInfo://icube-dc:"):
                    suf = k.rsplit(":", 1)[-1]
                    if suf and suf != "0":
                        dev = suf
                        break
            dev = dev or data.get("telemetry.devDeviceId")
            if dev:
                headers["x-device-id"] = dev
            return headers
        raise AdapterAuthError("未找到 Trae CN 登录态，请先打开 Trae CN 并登录")

    def _status(self, headers, timeout=20):
        code, body = _tra_post(TRA_STATUS, headers, {"req_source": 1}, timeout=timeout)
        if code in (401, 402, 403):
            raise AdapterAuthError("Trae CN 登录态已失效，请重新登录客户端")
        if code != 200:
            raise RuntimeError("Trae CN 状态查询失败 HTTP %d" % code)
        return body

    def run(self, ctx):
        h = self._headers()
        st = self._status(h)
        if st.get("enable") is not True:
            return TaskResult(UNAVAILABLE, "签到活动未开启或账号无资格")
        if st.get("checked_in") is True:
            return TaskResult(ALREADY, "今日已签到", amount=st.get("credits"), verified=True)
        if st.get("checked_in") is not False:
            return TaskResult(UNVERIFIED, "未能确认是否已签到，请在 Trae CN 查看", error_code="SCHEMA_CHANGED")
        try:
            code, body = _tra_post(TRA_CLAIM, h, {"req_source": 1})
        except Exception:
            return _uncertain()
        if code in (401, 403):
            raise AdapterAuthError("请重新登录 Trae CN")
        if code == 429:
            return TaskResult(FAILED, "请求频繁，请稍后再查", error_code="RATE_LIMITED")
        if not 200 <= code < 300 or not isinstance(body, dict):
            return _uncertain()
        data = body.get("data") if isinstance(body.get("data"), dict) else {}
        credits = _points(body.get("credits")) or _points(data.get("credits"))
        msg = str(body.get("message") or body.get("msg") or "")
        if type(body.get("code")) is int and body["code"] == 0:
            # Keep the submitting session only on this invocation's context.
            # Reopening the client here could verify a different signed-in user.
            if ctx is not None:
                ctx.trae_session = h
            return TaskResult(CLAIMED, "签到成功", amount=credits)
        if "已签到" in msg or "already checked in" in msg.lower():
            return TaskResult(ALREADY, "今日已签到", amount=credits, verified=True)
        if body.get("code") == 9074:
            return TaskResult(FAILED, "当前参与用户过多，请稍后重试", error_code="RATE_LIMITED")
        return _uncertain()

    def status(self, ctx):
        st = self._status(self._headers(), timeout=getattr(ctx, "status_timeout", 6.0))
        if st.get("enable") is not True:
            return TaskResult(UNAVAILABLE, "签到活动未开启或账号无资格")
        if st.get("checked_in") is True:
            return TaskResult(ALREADY, "今日已签到", amount=st.get("credits"), verified=True)
        if st.get("checked_in") is not False:
            return TaskResult(UNVERIFIED, "未能确认是否已签到，请在 Trae CN 查看", error_code="SCHEMA_CHANGED")
        return TaskResult(READY, "今日未签到，可领取")

    def verify(self, ctx, result):
        st = self._status(ctx.trae_session)
        ok = st.get("checked_in") is True
        return TaskResult(CLAIMED if ok else FAILED,
                          "已确认签到" if ok else "状态未确认到已签到",
                          amount=st.get("credits"), verified=ok)


# ---------------------------------------------------------------- Qoder CN
QD_OPENAPI = "https://openapi.qoder.com.cn"
QD_FALLBACK = "https://gateway.qoder.com.cn"
QD_FAILURE = {
    "REDEMPTION_CODE_OUT_OF_STOCK": "今日名额已发完（每日 10:00 刷新）",
    "ACHIEVEMENT_NOT_COMPLETED": "需先在官方客户端完成新人任务",
    "CAMPAIGN_NOT_ACTIVE": "活动未开始或已结束",
    "RISK_BLOCKED": "风控拦截（当前设备/账号不可领取）",
    "RISK_DEPENDENCY_UNAVAILABLE": "风控服务暂不可用，稍后重试",
    "SAME_PERSON_ALREADY_CLAIMED": "本轮已达到每人领取上限",
}

_QD_REASONS = {
    "REDEMPTION_CODE_OUT_OF_STOCK": "QD_SOLD_OUT",
    "ACHIEVEMENT_NOT_COMPLETED": "QD_TASK",
    "CAMPAIGN_NOT_ACTIVE": "QD_INACTIVE",
    "RISK_BLOCKED": "QD_INELIGIBLE",
    "RISK_DEPENDENCY_UNAVAILABLE": "QD_LATER",
    "SAME_PERSON_ALREADY_CLAIMED": "QD_LIMIT",
}


def _qoder_unavailable(reason):
    return TaskResult(UNAVAILABLE, QD_FAILURE.get(reason) or "目前没有可领取的积分活动，请稍后刷新状态",
                      error_code=_QD_REASONS.get(reason, "QD_NO_OFFER"))


def _qd_req(base, path, token, method="GET", body=None, timeout=20):
    h = {"Accept": "application/json", "User-Agent": "Qoder",
         "Authorization": "Bearer " + token, "cosy-clienttype": "10",
         "cosy-version": os.environ.get("QD_DESKTOP_VERSION", "0.4.8")}
    data = json.dumps(body).encode("utf-8") if body is not None else None
    if data is not None:
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(base + path, data=data, headers=h, method=method)
    try:
        with _open_no_redirect(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read(1 << 20).decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        raw = exc.read(1 << 20)
        if 300 <= exc.code < 400:
            return exc.code, {"message": "目标返回重定向，已拒绝跟随（防止登录态外泄）"}
        try:
            return exc.code, json.loads(raw.decode("utf-8", "replace"))
        except Exception:
            return exc.code, {}


class QoderCNAdapter(LocalAdapterBase):
    refresh_at = "10:00"
    utc_offset = "+08:00"
    recipe_id = "qoder_cn"
    risk = "medium"
    name = "Qoder CN"
    description = "每日 Credits 领取（每日 10:00 刷新，本机自动读取登录态）"
    icon = "Q"
    color = "#7c5cff"
    doc = "仅限试用期/个人付费/会员卡账号；免费用户不可领取。每日 10:00 刷新。"
    config_schema = []

    def _token(self):
        app_dir = os.path.join(os.environ.get("APPDATA") or "", "com.qodercn.app.stable")
        auth_path = os.path.join(app_dir, "auth.v1.dat")
        if not (os.path.isfile(auth_path) and os.path.isfile(os.path.join(app_dir, "Local State"))):
            raise AdapterAuthError("未找到 Qoder CN 登录态，请先打开 Qoder CN 并登录")
        key = read_chromium_key(app_dir)
        data = json.loads(chromium_v10_decrypt(open(auth_path, "rb").read(), key).decode("utf-8"))
        if not data.get("token"):
            raise AdapterAuthError("Qoder CN 登录态缺少 token")
        return data["token"]

    def _campaigns(self, token, timeout=None):
        deadline = time.monotonic() + timeout if timeout is not None else None
        last_err = ""
        for base in (QD_OPENAPI, QD_FALLBACK):
            try:
                remaining = 20 if deadline is None else deadline - time.monotonic()
                if remaining <= 0:
                    break
                code, payload = _qd_req(base, "/sash/api/v1/me/campaigns", token, timeout=remaining)
            except Exception as exc:
                last_err = str(exc)[:120]
                continue
            if code in (401, 403):
                raise AdapterAuthError("Qoder CN 登录态已失效，请重新登录")
            if code == 200 and isinstance(payload, dict):
                items = []
                for c in payload.get("campaigns") or []:
                    b = c.get("benefit") if isinstance(c.get("benefit"), dict) else {}
                    items.append({
                        "id": str(c.get("campaignId") or c.get("campaign_id") or ""),
                        "kind": str(b.get("kind") or "").upper(),
                        "action": str(c.get("actionType") or c.get("action_type") or "").upper(),
                        "status": str(c.get("claimStatus") or c.get("claim_status") or "").upper(),
                        "amount": _points(b.get("amount")),
                        "reason": str(c.get("unavailableReason") or ""),
                    })
                return items
            last_err = "HTTP %d" % code
            if code == 404 and base == QD_OPENAPI:
                continue
            break
        raise RuntimeError("Qoder CN 接口不可用：" + last_err)

    @staticmethod
    def _daily(items):
        return [c for c in items if c["action"] in ("", "CLAIM_BENEFIT") and c["kind"] == "CREDITS"]

    @staticmethod
    def _offer(daily):
        claimable = [c for c in daily if c["status"] == "CLAIMABLE"]
        if len(claimable) > 1 or (claimable and not claimable[0]["id"]):
            return None, TaskResult(UNVERIFIED, "无法唯一确定本次积分活动，请在 Qoder CN 查看",
                                    error_code="QD_AMBIGUOUS")
        if claimable:
            return claimable[0], None
        claimed = next((c for c in daily if c["status"] == "CLAIMED"), None)
        if claimed:
            return None, QoderCNAdapter._already(claimed)
        reason = next((c.get("reason") for c in daily if c.get("reason")), "")
        return None, _qoder_unavailable(reason)

    def run(self, ctx):
        token = self._token()
        daily = self._daily(self._campaigns(token))
        target, stop = self._offer(daily)
        if stop:
            return stop
        amount = target["amount"]
        try:
            code, payload = _qd_req(QD_OPENAPI, "/sash/api/v1/me/campaigns/%s/claim" % quote(target["id"], safe=""),
                                    token, "POST", {})
        except Exception:
            return _uncertain()
        if code in (401, 403):
            raise AdapterAuthError("Qoder CN 登录态已失效")
        if not isinstance(payload, dict) or code >= 500:
            return _uncertain()
        status = str(payload.get("status") or "").upper()
        failure = str(payload.get("failureCode") or "").upper()
        if failure == "ALREADY_CLAIMED" or (status == "CLAIMED" and payload.get("replayed")):
            return TaskResult(ALREADY, "今日已领取（幂等确认）", amount=amount, verified=True)
        if failure in QD_FAILURE:
            return _qoder_unavailable(failure)
        if 200 <= code < 300 and not failure and status in ("", "CLAIMED"):
            if ctx is not None:
                ctx.qoder_session = token
            return TaskResult(CLAIMED, "领取请求已提交", amount=amount, extra={"campaign_id": target["id"]})
        return _uncertain()

    @staticmethod
    def _already(item):
        amount = item["amount"]
        text = f"今日 {amount} Credits 已领取" if amount else "今日已领取，平台未提供奖励数"
        return TaskResult(ALREADY, text, amount=amount, verified=True)

    def status(self, ctx):
        daily = self._daily(self._campaigns(self._token(), timeout=getattr(ctx, "status_timeout", 6.0)))
        cl, stop = self._offer(daily)
        return stop or TaskResult(READY, "今日可领取 Credits", amount=cl["amount"])

    def verify(self, ctx, result):
        daily = self._daily(self._campaigns(ctx.qoder_session))
        target = (result.extra or {}).get("campaign_id")
        confirmed = next((c for c in daily if target and c["id"] == target and c["status"] == "CLAIMED"), None)
        ok = confirmed is not None
        return TaskResult(CLAIMED if ok else FAILED,
                          "已确认本次领取" if ok else "未能确认本次活动状态",
                          amount=confirmed["amount"] if ok else None, verified=ok)


class BuiltinCapability:
    """把 v1 本机适配器包装成 v2 能力对象（runtime=python, trust=builtin）。"""

    kind = "builtin"
    source = "builtin-local"
    runtime = "python"
    risk = "high"
    trust = "builtin"
    secrets = []
    hosts = []
    methods = []
    allow_local = False
    side_effects = ["claim"]
    config = {}
    version = "1.0"
    permissions = {}
    disabled_reason = ""

    def __init__(self, adapter):
        self.adapter = adapter
        self.desktop_only = getattr(adapter, "desktop_only", False)
        if self.desktop_only:
            self.permissions = {"client": "WorkBuddy", "action": "daily_reward"}
        self.refresh_at = getattr(adapter, "refresh_at", "")
        self.utc_offset = getattr(adapter, "utc_offset", "")
        self.id = str(getattr(adapter, "recipe_id", "") or "")
        self.name = str(getattr(adapter, "name", self.id))
        self.description = str(getattr(adapter, "description", ""))
        self.category = str(getattr(adapter, "category", "积分"))
        self.unavailable_reason = getattr(adapter, "unavailable_reason", "")
        if not self.unavailable_reason and not getattr(adapter, "enabled", True):
            self.unavailable_reason = "仅支持 Windows 本机"
        self.enabled = not self.unavailable_reason
        self.disabled_reason = self.unavailable_reason
        self.points_value = getattr(adapter, "points_value", None)
        adapter_risk = str(getattr(adapter, "risk", "high") or "high").lower()
        self.risk = adapter_risk if adapter_risk in ("low", "medium", "high") else "high"
        self.raw = {
            "id": self.id, "name": self.name, "runtime": "python",
            "trust": "builtin", "enabled": self.enabled,
        }
        self.source_path = "builtin"

    def _to_result(self, res) -> Result:
        if res is None:
            return Result(SKIPPED, "该能力不支持只读状态查询")
        status = res.status
        msg = res.message or ""
        amt = _points(res.amount)
        verified = bool(res.verified)
        real = 0
        est = 0
        if status == CLAIMED:
            if self.desktop_only and (res.extra or {}).get("advertised_amount"):
                est = res.extra["advertised_amount"]
            elif verified and amt:
                real = int(amt)
            elif amt:
                est = int(amt)
        elif status == ALREADY and amt:
            est = int(amt)  # 已领只做展示估算，不计真实收益
        return Result(
            status=status, message=msg, amount_real=real, amount_estimated=est,
            error_code=res.error_code,
            verified=verified, detail=(res.detail or "")[:300],
            extra={"campaign_id": res.extra["campaign_id"]} if res.extra and "campaign_id" in res.extra else {},
        )

    def run(self, ctx):
        return self._to_result(self.adapter.run(ctx))

    def status(self, ctx):
        fn = getattr(self.adapter, "status", None)
        if not fn:
            return None
        res = fn(ctx)
        return self._to_result(res) if res is not None else None

    def verify(self, ctx, result):
        fn = getattr(self.adapter, "verify", None)
        if not fn:
            return None
        v = fn(ctx, result)
        return self._to_result(v) if v is not None else None

    def to_public_dict(self):
        return {
            "id": self.id, "name": self.name, "description": self.description,
            "category": self.category, "trust": self.trust,
            "version": str(getattr(self.adapter, "version", "1.0")),
            "runtime": "python", "risk": self.risk, "enabled": self.enabled,
            "desktop_only": self.desktop_only,
            "points_value": self.points_value, "hosts": [], "secrets": [],
            "side_effects": self.side_effects, "source_path": "builtin",
            "disabled_reason": self.disabled_reason,
            "unavailable_reason": self.unavailable_reason,
        }


def builtin_adapters():
    return [WorkBuddyAdapter(), TraeCNAdapter(), QoderCNAdapter()]


def builtin_capabilities(workbuddy_client=None):
    return [BuiltinCapability(DesktopWorkBuddyAdapter(workbuddy_client)
                              if a.recipe_id == "workbuddy" and workbuddy_client else a)
            for a in builtin_adapters()]
