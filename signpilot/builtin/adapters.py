"""内置本机客户端适配器：WorkBuddy、Trae CN、Qoder CN（读取本机登录态，无需手动复制 Cookie）。"""
import importlib.util
import json
import os
import socket
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import quote

from dataclasses import dataclass
from typing import Optional

from ..core.models import ALREADY, CLAIMED, FAILED, READY, SKIPPED, UNAVAILABLE, Result
from .crypto import aes_cbc_decrypt, chromium_v10_decrypt, read_chromium_key


@dataclass
class TaskResult:
    """兼容 v1 适配器的轻量结果对象；由 BuiltinCapability 转换为 v2 的 Result。"""
    status: str
    message: str = ""
    amount: Optional[int] = None
    verified: bool = False
    detail: str = ""
    extra: Optional[dict] = None

_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class LocalAdapterBase:
    kind = "python"
    source = "builtin-local"
    category = "积分"
    vault_schema = []

    def __init__(self):
        self.version = "1.0"
        # 本机客户端适配器只在 Windows 本机默认启用；Linux（如 GitHub Actions 云端）默认关闭，
        # 避免云端尝试读取不存在的 Windows 客户端路径导致每次定时任务误报失败。
        self.enabled = (os.name == "nt")

    def to_info(self):
        from .models import RecipeInfo
        return RecipeInfo(
            recipe_id=self.recipe_id, name=self.name, description=self.description,
            category=self.category, icon=self.icon, color=getattr(self, "color", ""),
            source=self.source, kind=self.kind, version=self.version, enabled=self.enabled,
            config_schema=self.config_schema, vault_schema=self.vault_schema,
            points_value=getattr(self, "points_value", None), doc=self.doc,
        )


# ---------------------------------------------------------------- WorkBuddy
WB_SCRIPT = os.path.join(os.path.expanduser("~"), ".workbuddy", "skills",
                         "totorosir-workbuddy-score", "scripts", "buddy_station.py")
_wb_module_cache = None


def _wb_module(process_names=""):
    global _wb_module_cache
    names = (process_names or os.environ.get("WORKBUDDY_PROCESS_NAMES", "")).strip()
    if "workbuddy-app" not in names.lower():
        names = (names + ",WorkBuddy-app").strip(",")
    os.environ["WORKBUDDY_PROCESS_NAMES"] = names
    if _wb_module_cache is not None:
        return _wb_module_cache
    if not os.path.isfile(WB_SCRIPT):
        raise RuntimeError("未找到 WorkBuddy 签到脚本（buddy_station.py），请确认已安装 WorkBuddy 积分助手 Skill")
    spec = importlib.util.spec_from_file_location("sp_wb_station", WB_SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["sp_wb_station"] = mod
    spec.loader.exec_module(mod)
    _wb_module_cache = mod
    return mod


class WorkBuddyAdapter(LocalAdapterBase):
    recipe_id = "workbuddy"
    name = "WorkBuddy"
    description = "Buddy 加油站每日签到（本机自动读取登录态）"
    icon = "W"
    color = "#4f7cff"
    doc = "读取本机 WorkBuddy 登录态（兼容 5.6.2+ 内存密钥加密）并调用官方签到接口。"
    config_schema = [
        {"key": "process_names", "label": "进程扫描名单", "type": "text", "default": "WorkBuddy-app"},
    ]

    def _auth(self, ctx):
        pname = str(ctx.get("process_names", ""))
        cache = getattr(self, "_cred_cache", None)
        if cache and cache[1] == pname and time.time() - cache[0] < 180:
            return _wb_module(pname), cache[2]
        mod = _wb_module(pname)
        path = mod.find_login_state()
        if not path:
            raise RuntimeError("未找到 WorkBuddy 登录态，请先登录客户端")
        cred = mod.load_credentials(path)
        self._cred_cache = (time.time(), pname, cred)
        return mod, cred

    def run(self, ctx):
        mod, (token, domain) = self._auth(ctx)
        res = mod.do_checkin(domain, token)
        action = res.get("action")
        msg = res.get("message") or ""
        if action == "checked_in":
            r = TaskResult(CLAIMED, "签到成功", verified=False, detail=msg)
            r.amount = res.get("credit") or res.get("credits")
            return r
        if action == "skipped" and res.get("already_checked_in"):
            return TaskResult(ALREADY, msg or "今日已签到", verified=True)
        return TaskResult(FAILED, msg or "签到失败")

    def status(self, ctx):
        mod, (token, domain) = self._auth(ctx)
        st = mod.fetch_status(domain, token)
        if st.get("today_checked_in") is True:
            return TaskResult(ALREADY, "今日已签到", verified=True)
        return TaskResult(READY, "今日未签到，可领取")

    def verify(self, ctx, result):
        mod, (token, domain) = self._auth(ctx)
        ok = mod.fetch_status(domain, token).get("today_checked_in") is True
        return TaskResult(CLAIMED if ok else FAILED,
                          "已确认今日签到" if ok else "未确认今日签到", verified=ok)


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


def _tra_post(path, headers, payload):
    req = urllib.request.Request(TRA_ENDPOINT + path, data=json.dumps(payload).encode("utf-8"),
                                 headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, json.loads(resp.read(1 << 20).decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        raw = exc.read(1 << 20)
        try:
            return exc.code, json.loads(raw.decode("utf-8", "replace"))
        except Exception:
            return exc.code, {"message": raw[:200].decode("utf-8", "replace")}


class TraeCNAdapter(LocalAdapterBase):
    recipe_id = "trae_cn"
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
        import base64, hashlib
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
        raise RuntimeError("未找到 Trae CN 登录态，请先打开 Trae CN 并登录")

    def _status(self, headers):
        code, body = _tra_post(TRA_STATUS, headers, {"req_source": 1})
        if code in (401, 402, 403):
            raise RuntimeError("Trae CN 登录态已失效，请重新登录客户端")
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
        code, body = _tra_post(TRA_CLAIM, h, {"req_source": 1})
        data = body.get("data") if isinstance(body.get("data"), dict) else {}
        credits = body.get("credits") if isinstance(body.get("credits"), int) else data.get("credits")
        msg = str(body.get("message") or body.get("msg") or "")
        if body.get("code") == 0:
            return TaskResult(CLAIMED, "签到成功", amount=credits)
        if "已签" in msg or "already" in msg.lower():
            return TaskResult(ALREADY, "今日已签到", amount=credits, verified=True)
        if body.get("code") == 9074:
            return TaskResult(FAILED, "当前参与用户过多（限流），请稍后重试")
        return TaskResult(FAILED, (msg or "HTTP %d" % code)[:160])

    def status(self, ctx):
        st = self._status(self._headers())
        if st.get("checked_in") is True:
            return TaskResult(ALREADY, "今日已签到", amount=st.get("credits"), verified=True)
        return TaskResult(READY, "今日未签到，可领取")

    def verify(self, ctx, result):
        st = self._status(self._headers())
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


def _qd_req(base, path, token, method="GET", body=None):
    h = {"Accept": "application/json", "User-Agent": "Qoder",
         "Authorization": "Bearer " + token, "cosy-clienttype": "10",
         "cosy-version": os.environ.get("QD_DESKTOP_VERSION", "0.4.8")}
    data = json.dumps(body).encode("utf-8") if body is not None else None
    if data is not None:
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(base + path, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, json.loads(resp.read(1 << 20).decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        raw = exc.read(1 << 20)
        try:
            return exc.code, json.loads(raw.decode("utf-8", "replace"))
        except Exception:
            return exc.code, {}


class QoderCNAdapter(LocalAdapterBase):
    recipe_id = "qoder_cn"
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
            raise RuntimeError("未找到 Qoder CN 登录态，请先打开 Qoder CN 并登录")
        key = read_chromium_key(app_dir)
        data = json.loads(chromium_v10_decrypt(open(auth_path, "rb").read(), key).decode("utf-8"))
        if not data.get("token"):
            raise RuntimeError("Qoder CN 登录态缺少 token")
        return data["token"]

    def _campaigns(self, token):
        last_err = ""
        for base in (QD_OPENAPI, QD_FALLBACK):
            try:
                code, payload = _qd_req(base, "/sash/api/v1/me/campaigns", token)
            except Exception as exc:
                last_err = str(exc)[:120]
                continue
            if code in (401, 403):
                raise RuntimeError("Qoder CN 登录态已失效，请重新登录")
            if code == 200 and isinstance(payload, dict):
                items = []
                for c in payload.get("campaigns") or []:
                    b = c.get("benefit") if isinstance(c.get("benefit"), dict) else {}
                    items.append({
                        "id": str(c.get("campaignId") or c.get("campaign_id") or ""),
                        "kind": str(b.get("kind") or "").upper(),
                        "action": str(c.get("actionType") or c.get("action_type") or "").upper(),
                        "status": str(c.get("claimStatus") or c.get("claim_status") or "").upper(),
                        "amount": int(b.get("amount") or 0),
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
        return [c for c in items if c["action"] in ("", "CLAIM_BENEFIT") and c["kind"] in ("", "CREDITS")]

    def run(self, ctx):
        token = self._token()
        daily = self._daily(self._campaigns(token))
        claimable = [c for c in daily if c["status"] == "CLAIMABLE"]
        if not claimable:
            claimed = next((c for c in daily if c["status"] == "CLAIMED"), None)
            if claimed:
                amt = claimed["amount"] or 100
                return TaskResult(ALREADY, "今日 %d Credits 已领取" % amt, amount=amt, verified=True)
            reason = next((c["reason"] for c in daily if c["reason"]), "")
            return TaskResult(UNAVAILABLE, QD_FAILURE.get(reason) or "当前无可领活动（免费用户/非当日窗口/名额已发完）")
        target = claimable[0]
        amount = target["amount"] or 100
        try:
            code, payload = _qd_req(QD_OPENAPI, "/sash/api/v1/me/campaigns/%s/claim" % quote(target["id"], safe=""),
                                    token, "POST", {})
        except Exception as exc:
            code, payload = 0, {"error": str(exc)[:120]}
        if code in (401, 403):
            raise RuntimeError("Qoder CN 登录态已失效")
        status = str(payload.get("status") or "").upper()
        failure = str(payload.get("failureCode") or "").upper()
        if failure == "ALREADY_CLAIMED" or (status == "CLAIMED" and payload.get("replayed")):
            return TaskResult(ALREADY, "今日已领取（幂等确认）", amount=amount, verified=True)
        if failure in QD_FAILURE:
            return TaskResult(UNAVAILABLE, QD_FAILURE[failure])
        if status == "CLAIMED" or code == 200:
            return TaskResult(CLAIMED, "领取成功", amount=amount)
        return TaskResult(FAILED, str(payload.get("message") or payload.get("error") or ("HTTP %d" % code))[:160])

    def status(self, ctx):
        daily = self._daily(self._campaigns(self._token()))
        claimed = next((c for c in daily if c["status"] == "CLAIMED"), None)
        if claimed:
            amt = claimed["amount"] or 100
            return TaskResult(ALREADY, "今日 %d Credits 已领取" % amt, amount=amt, verified=True)
        cl = next((c for c in daily if c["status"] == "CLAIMABLE"), None)
        if cl:
            return TaskResult(READY, "今日可领取 Credits", amount=cl["amount"] or 100)
        reason = next((c["reason"] for c in daily if c["reason"]), "")
        return TaskResult(UNAVAILABLE, QD_FAILURE.get(reason) or "当前无可领活动")

    def verify(self, ctx, result):
        daily = self._daily(self._campaigns(self._token()))
        ok = any(c["status"] == "CLAIMED" for c in daily)
        return TaskResult(CLAIMED if ok else FAILED,
                          "已确认到账" if ok else "未能确认活动状态", amount=100 if ok else None, verified=ok)


class BuiltinCapability:
    """把 v1 本机适配器包装成 v2 能力对象（runtime=python, trust=builtin）。"""

    kind = "builtin"
    source = "builtin-local"
    runtime = "python"
    risk = "low"
    trust = "builtin"
    secrets = []
    hosts = []
    methods = []
    allow_local = False
    side_effects = ["claim"]
    config = {}
    version = "1.0"

    def __init__(self, adapter):
        self.adapter = adapter
        self.id = str(getattr(adapter, "recipe_id", "") or "")
        self.name = str(getattr(adapter, "name", self.id))
        self.description = str(getattr(adapter, "description", ""))
        self.category = str(getattr(adapter, "category", "积分"))
        self.enabled = bool(getattr(adapter, "enabled", True))
        self.points_value = getattr(adapter, "points_value", None)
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
        amt = res.amount
        verified = bool(res.verified)
        real = 0
        est = 0
        if status == CLAIMED:
            if verified and amt:
                real = int(amt)
            elif amt:
                est = int(amt)
        elif status == ALREADY and amt:
            est = int(amt)  # 已领只做展示估算，不计真实收益
        return Result(
            status=status, message=msg, amount_real=real, amount_estimated=est,
            verified=verified, detail=(res.detail or "")[:300],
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
            "points_value": self.points_value, "hosts": [], "secrets": [],
            "side_effects": self.side_effects, "source_path": "builtin",
        }


def builtin_adapters():
    return [WorkBuddyAdapter(), TraeCNAdapter(), QoderCNAdapter()]


def builtin_capabilities():
    return [BuiltinCapability(a) for a in builtin_adapters()]
