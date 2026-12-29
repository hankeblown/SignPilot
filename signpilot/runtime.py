"""运行时装配：把领域、应用、基础设施与设置组装成一个可测试的对象。"""
import os
from pathlib import Path

from .app.approval_service import ApprovalService
from .app.capability_service import CapabilityService
from .app.compile_service import CompileService
from .app.daily_board import period_start
from .app.ledger_service import LedgerService
from .app.run_service import RunService
from .core.policy import PolicyEngine
from .core import timeutil
from .infra.http_client import HttpClient
from .infra.notify import Notifier
from .infra.storage import Storage
from .infra.vault import Vault
from .settings import Settings


def default_home() -> str:
    return os.environ.get("SIGNPILOT_HOME") or str(Path.home() / ".signpilot")


class Runtime:
    def __init__(self, home: str = None, extra_dirs=None, resolver=None, approver=None, *, demo=False):
        self.home = str(Path(home or default_home()).expanduser())
        self.demo = demo
        self.capabilities_dir = os.path.join(self.home, "capabilities")
        os.makedirs(self.capabilities_dir, exist_ok=True)

        # 配方目录优先级（后者覆盖前者）：公共 my_recipes → 额外目录 → 用户 capabilities
        dirs = []
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for d in (os.path.join(os.getcwd(), "my_recipes"), os.path.join(repo_root, "my_recipes")):
            ad = os.path.abspath(d)
            if os.path.isdir(ad) and ad not in dirs:
                dirs.append(ad)
        for d in list(extra_dirs or []):
            ad = os.path.abspath(str(d))
            if d and os.path.isdir(ad) and ad not in dirs:
                dirs.append(ad)
        dirs.append(self.capabilities_dir)

        self.settings = Settings(os.path.join(self.home, "settings.json"))
        self.vault = Vault(os.path.join(self.home, "vault.bin"))
        self.storage = Storage(os.path.join(self.home, "history.db"))
        self.http = HttpClient(resolver=resolver)
        self.ledger = LedgerService(self.storage, self.vault, self.settings)
        self.registry = CapabilityService([self.capabilities_dir] if demo else dirs, include_builtins=not demo)
        self.registry.settings = self.settings
        self.ledger.registry = self.registry
        self.policy = PolicyEngine(self.settings, resolver=resolver)
        # 旧版本可能把 webhook_url 明文存在 settings.json；迁移进 Vault 并清空明文
        try:
            legacy_hook = str(self.settings.get("webhook_url", "") or "").strip()
            if legacy_hook:
                if not self.vault.has("notify.webhook"):
                    self.vault.set("notify.webhook", legacy_hook)
                self.settings.update({"webhook_url": ""})
        except Exception:
            pass
        self.notifier = Notifier(self.settings, self.vault, self.http)
        self.approvals = ApprovalService()
        if approver is not None:
            self.approvals.prompter = approver
        self.runner = RunService(
            self.registry, self.vault, self.ledger, self.policy, self.settings, self.http, self.notifier,
            approvals=self.approvals, daily_targets=self.daily_targets, demo=demo,
        )
        self.compiler = CompileService(
            self.registry, self.vault, self.policy, self.settings, self.http, self.ledger
        )

    def daily_targets(self) -> list:
        return [s["id"] for s in self.state_services() if s["daily"]["can_batch"]]

    def invalidate_secret_checks(self, keys):
        changed = set(keys)
        if changed:
            for cap in self.registry.list():
                if changed.intersection(cap.secrets):
                    self.runner.board.forget(cap.id)

    def save_service_secrets(self, mapping):
        self.vault.set_many(mapping)
        self.invalidate_secret_checks(mapping)

    def state_services(self) -> list:
        caps = self.registry.list()
        cfg = self.settings.load()
        clocks = {c.id: timeutil.now_in(timeutil.resolve_offset(c, cfg)) for c in caps}
        starts = {c.id: period_start(c, clocks[c.id]) for c in caps}
        last, proofs = self.ledger.daily_receipts({k: t.date().isoformat() for k, t in clocks.items()},
                                                  period_starts=starts)
        checks = self.runner.board.snapshot(clocks)
        consents = {row["capability_id"]: row["scopes"] for row in self.ledger.list_consents()}
        out = []
        for cap in caps:
            d = cap.to_public_dict()
            d["missing_secrets"] = [k for k in cap.secrets if not self.vault.has(k)]
            d["permission_hash"] = self.policy.permission_hash(cap)
            d["consent"] = consents.get(cap.id, {}).get("permission_hash") == d["permission_hash"]
            d["disabled_reason"] = str(getattr(cap, "disabled_reason", "") or "")
            rec = last.get(cap.id)
            d["daily"] = self.runner.board.describe(cap, rec, proofs.get(cap.id),
                                                    d["missing_secrets"], clocks[cap.id], checks.get(cap.id))
            if rec:
                d["last_status"] = rec["status"]
                d["last_message"] = rec["message"]
                d["last_amount_real"] = rec["amount_real"]
                d["last_amount_estimated"] = rec["amount_estimated"]
                d["last_verified"] = bool(rec["verified"])
                d["last_run_at"] = rec["ts"]
                d["last_error_code"] = rec.get("error_code") or ""
            else:
                d["last_status"] = ""
                d["last_message"] = ""
                d["last_amount_real"] = 0
                d["last_amount_estimated"] = 0
                d["last_verified"] = False
                d["last_run_at"] = ""
                d["last_error_code"] = ""
            raw = getattr(cap, "raw", None) if isinstance(getattr(cap, "raw", None), dict) else {}
            expires = str(raw.get("expires_at") or "").strip()
            d["expires_at"] = expires
            d["redeem_note"] = str(raw.get("redeem_note") or "")
            days_left = None
            if expires:
                try:
                    from datetime import date
                    days_left = (date.fromisoformat(expires[:10]) - clocks[cap.id].date()).days
                except Exception:
                    days_left = None
            d["days_left"] = days_left
            out.append(d)
        out.sort(key=lambda x: (not x["enabled"], x["runtime"] == "python", x["id"]))
        return out
