"""人类口述一次性确认码审批服务（v2.5）。

安全模型：
- request() 生成 6 位数字确认码，内存中只保存 SHA-256；明文码只交给注入的 prompter
  （桌面壳原生弹窗）展示给人类，不返回给调用方，不写磁盘、日志、审计、SQLite。
- 同一时间最多一个 pending 审批。同范围且弹窗仍打开时，10 秒内复用同一次请求。
- confirm(approval_id, code) 连续输错 5 次即作废；成功后签发一次性、短时效、绑定 ids 与权限指纹的 token。
- 没有任何 HTTP 端点 / MCP 工具 / CLI 参数可以在不输入确认码的情况下签发 token。
"""
import hashlib
import copy
import hmac
import math
import secrets
import threading
import time

from ..core.errors import PolicyError

DEFAULT_TTL = 60.0
MIN_TTL = 10.0
MAX_TTL = 120.0
MAX_ATTEMPTS = 5
REUSE_WINDOW = 10.0
TOKEN_TTL = 60.0
DESKTOP_CHANNELS = ("api", "desktop", "schedule")


def _sha256(text: str) -> str:
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()


class ApprovalService:
    def __init__(self):
        self._lock = threading.RLock()
        self._pending = None
        self._tokens = {}
        # 唯一能把确认码展示给人类的位置：桌面壳在 run_desktop 中注入；测试通过 Runtime(approver=...) 注入
        self.prompter = None

    # ---------- 发起审批 ----------
    def request(self, ids, hashes: dict, summary: list = None, ttl: float = DEFAULT_TTL,
                channel: str = "") -> dict:
        if not isinstance(ids, (list, tuple, set)):
            raise PolicyError("必须显式指定要审批的能力 ids")
        id_list = []
        for x in ids:
            s = str(x or "").strip()
            if s and s not in id_list:
                id_list.append(s)
        if not id_list:
            raise PolicyError("必须显式指定要审批的能力 ids")
        hash_map = {str(k): str(v) for k, v in (hashes or {}).items() if str(k) in id_list}
        try:
            ttl_f = float(ttl if ttl is not None else DEFAULT_TTL)
        except Exception:
            ttl_f = DEFAULT_TTL
        ttl_f = max(MIN_TTL, min(ttl_f, MAX_TTL))
        now = time.time()
        with self._lock:
            p = self._pending
            desktop = channel in DESKTOP_CHANNELS
            if (p and p.get("status") == "pending" and p["exp"] > now
                    and (p["channel"] in DESKTOP_CHANNELS) == desktop
                    and not (desktop and (p.get("prompt_closed") or p.get("prompt_shown") is False))
                    and set(p["ids"]) == set(id_list) and p["hashes"] == hash_map
                    and (now - p["created_at"]) < REUSE_WINDOW):
                return {
                    "ok": True, "approval_id": p["approval_id"],
                    "expires_in": max(1, int(p["exp"] - now)), "reused": True,
                    "services": list(p["ids"]),
                    "prompt_shown": bool(p.get("prompt_shown")),
                }
            entry, code = self._new_locked(id_list, hash_map, summary, ttl_f, channel, now)
        return self._present(entry, code)

    def _new_locked(self, ids, hashes, summary, ttl, channel, now):
        code = "%06d" % secrets.randbelow(1_000_000)
        if self._pending:
            previous = self._pending
            if hmac.compare_digest(previous["code_hash"], _sha256(code)):
                code = "%06d" % ((int(code) + 1) % 1_000_000)
            previous["code_hash"] = ""
            previous["status"] = "replaced"
        entry = {
            "approval_id": secrets.token_hex(12), "code_hash": _sha256(code),
            "ids": list(ids), "hashes": dict(hashes), "summary": copy.deepcopy(summary or []),
            "ttl": ttl, "created_at": now, "exp": now + ttl, "attempts": 0,
            "status": "pending", "channel": str(channel or ""),
        }
        self._pending = entry
        return entry, code

    def redisplay(self, approval_id: str) -> dict:
        """Replace only this live desktop challenge. Never call the runner or issue a token."""
        with self._lock:
            p = self._pending
            now = time.time()
            if (not p or not isinstance(approval_id, str) or p["approval_id"] != approval_id
                    or p["status"] != "pending" or p["exp"] <= now
                    or p["channel"] not in DESKTOP_CHANNELS):
                raise PolicyError("授权已过期或已变更，请关闭窗口后重新发起领取")
            entry, code = self._new_locked(p["ids"], p["hashes"], p["summary"], p["ttl"], p["channel"], now)
            entry["attempts"] = p["attempts"]
        return self._present(entry, code)

    def prompt_closed(self, approval_id: str):
        """A dismissed code remains usable, but cannot stand in for a new dialog."""
        with self._lock:
            if self._pending and self._pending["approval_id"] == approval_id:
                self._pending["prompt_closed"] = True

    def _present(self, entry, code):
        # Do not hold the service lock while a native window opens or closes.
        prompter = self.prompter
        ttl_f = entry["ttl"]
        approval_id = entry["approval_id"]
        summary = entry["summary"]
        id_list = entry["ids"]
        info = {
            "approval_id": approval_id,
            "expires_in": int(ttl_f),
            "services": [s.get("service") if isinstance(s, dict) else str(s) for s in (summary or [])] or list(id_list),
            "summary": list(summary or []),
            "ttl": int(ttl_f),
            "channel": entry["channel"],
        }
        shown = False
        if callable(prompter):
            try:
                shown = bool(prompter(info, code))
            except Exception:
                shown = False
        with self._lock:
            if self._pending is not entry or not self.is_pending(approval_id):
                raise PolicyError("授权已过期或已变更，请重新发起领取")
            entry["prompt_shown"] = shown
            remaining = max(1, min(int(ttl_f), math.ceil(entry["exp"] - time.time())))
        return {"ok": True, "approval_id": approval_id, "expires_in": remaining,
                "reused": False, "services": list(id_list), "prompt_shown": shown}

    def is_pending(self, approval_id: str) -> bool:
        """Check the lifetime of this particular native prompt, even as it opens."""
        with self._lock:
            p = self._pending
            return bool(p and p["approval_id"] == approval_id and p["status"] == "pending"
                        and time.time() < p["exp"])

    def pending_summary(self):
        """Resume a visible desktop prompt without issuing or revealing a code."""
        with self._lock:
            p = self._pending
            now = time.time()
            if (not p or not p.get("prompt_shown") or p["status"] != "pending"
                    or p["exp"] <= now or p["channel"] not in DESKTOP_CHANNELS):
                return None
            summary = {"approval_id": p["approval_id"], "expires_in": max(1, int(p["exp"] - now)),
                       "scopes": copy.deepcopy(p["summary"])}
            if p.get("prompt_closed"):
                summary["window_closed"] = True
            return summary

    # ---------- 确认码换一次性 token ----------
    def _confirm_locked(self, approval_id: str, code: str, now: float) -> str:
        p = self._pending
        if not p or p.get("approval_id") != str(approval_id or ""):
            raise PolicyError("授权请求不存在或已失效，请重新发起")
        if p.get("status") != "pending":
            raise PolicyError("授权请求已失效，请重新发起")
        if p["exp"] <= now:
            p["status"] = "expired"
            p["code_hash"] = ""
            raise PolicyError("确认码已过期，请重新发起授权")
        if p["attempts"] >= MAX_ATTEMPTS:
            p["status"] = "locked"
            p["code_hash"] = ""
            raise PolicyError("确认码错误次数过多，本次授权已作废")
        provided = str(code or "").strip()
        if not provided or not hmac.compare_digest(_sha256(provided), p["code_hash"]):
            p["attempts"] += 1
            if p["attempts"] >= MAX_ATTEMPTS:
                p["status"] = "locked"
                p["code_hash"] = ""
                raise PolicyError("确认码错误次数过多，本次授权已作废")
            raise PolicyError("确认码不正确")
        token = secrets.token_urlsafe(24)
        self._tokens[_sha256(token)] = {
            "ids": set(p["ids"]),
            "hashes": dict(p["hashes"]),
            "exp": now + TOKEN_TTL,
            "issued_at": now,
        }
        p["status"] = "confirmed"
        p["code_hash"] = ""
        self._pending = None
        for k in [k for k, v in self._tokens.items() if v["exp"] < now]:
            self._tokens.pop(k, None)
        return token

    def confirm(self, approval_id: str, code: str) -> str:
        now = time.time()
        with self._lock:
            return self._confirm_locked(approval_id, code, now)

    def confirm_code(self, code: str) -> str:
        """按人类输入的确认码确认当前唯一 pending 审批，返回一次性 token。"""
        now = time.time()
        with self._lock:
            p = self._pending
            if not p:
                raise PolicyError("没有待确认的授权请求，请先发起领取")
            return self._confirm_locked(p["approval_id"], code, now)

    # ---------- 消费一次性 token ----------
    def consume_token(self, token: str, ids=None) -> dict:
        token = str(token or "").strip()
        if not token:
            raise PolicyError("缺少人工授权令牌")
        now = time.time()
        with self._lock:
            entry = self._tokens.pop(_sha256(token), None)
        if not entry or entry["exp"] < now:
            raise PolicyError("授权令牌无效或已过期，请重新发起并输入确认码")
        if ids is not None:
            requested = set(str(x) for x in ids)
            # 令牌只需与本次请求有交集；未覆盖的能力仍会走 consent/needs_confirmation，不会被越权执行
            if not (requested & entry["ids"]):
                raise PolicyError("授权令牌范围不包含本次请求的能力")
        return entry
