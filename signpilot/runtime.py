"""运行时装配：把领域、应用、基础设施与设置组装成一个可测试的对象。"""
import os
from pathlib import Path

from .app.capability_service import CapabilityService
from .app.compile_service import CompileService
from .app.ledger_service import LedgerService
from .app.run_service import RunService
from .core.policy import PolicyEngine
from .infra.http_client import HttpClient
from .infra.notify import Notifier
from .infra.storage import Storage
from .infra.vault import Vault
from .settings import Settings


def default_home() -> str:
    return os.environ.get("SIGNPILOT_HOME") or str(Path.home() / ".signpilot")


class Runtime:
    def __init__(self, home: str = None):
        self.home = str(Path(home or default_home()).expanduser())
        self.capabilities_dir = os.path.join(self.home, "capabilities")
        os.makedirs(self.capabilities_dir, exist_ok=True)

        self.settings = Settings(os.path.join(self.home, "settings.json"))
        self.vault = Vault(os.path.join(self.home, "vault.bin"))
        self.storage = Storage(os.path.join(self.home, "history.db"))
        self.http = HttpClient()
        self.ledger = LedgerService(self.storage, self.vault, self.settings)
        self.registry = CapabilityService([self.capabilities_dir])
        self.policy = PolicyEngine(self.settings)
        self.notifier = Notifier(self.settings, self.vault, self.http)
        self.runner = RunService(
            self.registry, self.vault, self.ledger, self.policy, self.settings, self.http, self.notifier
        )
        self.compiler = CompileService(
            self.registry, self.vault, self.policy, self.settings, self.http, self.ledger
        )

    def state_services(self) -> list:
        caps = self.registry.list()
        last = self.ledger.last_by_service()
        out = []
        for cap in caps:
            d = cap.to_public_dict()
            d["missing_secrets"] = [k for k in cap.secrets if not self.vault.has(k)]
            d["consent"] = self.ledger.has_consent(cap.id)
            rec = last.get(cap.id)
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
            out.append(d)
        out.sort(key=lambda x: (not x["enabled"], x["runtime"] == "python", x["id"]))
        return out
