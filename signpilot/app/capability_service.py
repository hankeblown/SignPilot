"""能力注册中心：扫描、校验、保存、删除与 lint。"""
import os
import time
from typing import Dict, List, Optional

from .. import yamlutil
from ..core.manifest import (
    ID_RE,
    Capability,
    lint_capability,
    load_capability_file,
    validate_manifest,
)


class CapabilityService:
    def __init__(self, dirs: List[str]):
        self.dirs = [str(d) for d in dirs]
        self._items: Dict[str, Capability] = {}
        self._errors: Dict[str, str] = {}
        self.settings = None
        self._last_scan = 0.0
        self._cache_ttl = 2.0

    @property
    def user_dir(self) -> str:
        return self.dirs[-1]

    def _apply_settings(self, items: Dict[str, Capability]):
        """应用用户停用列表，并给出禁用原因（内置适配器 / 非 Windows）。"""
        disabled = []
        if self.settings is not None:
            try:
                disabled = [str(x) for x in (self.settings.get("disabled_builtins", []) or [])]
            except Exception:
                disabled = []
        for cap in items.values():
            if getattr(cap, "source_path", "") != "builtin":
                continue
            reason = ""
            if not cap.enabled:
                reason = "仅支持 Windows 本机" if os.name != "nt" else "已停用"
            if cap.id in disabled:
                cap.enabled = False
                reason = "已在设置中停用"
            elif os.name == "nt":
                cap.enabled = True
                reason = ""
            try:
                cap.disabled_reason = reason
            except Exception:
                pass

    def scan(self) -> List[Capability]:
        items: Dict[str, Capability] = {}
        errors: Dict[str, str] = {}
        # 内置本机适配器：WorkBuddy / Trae CN / Qoder CN
        try:
            from ..builtin.adapters import builtin_capabilities
            for cap in builtin_capabilities():
                items[cap.id] = cap
        except Exception as exc:  # 适配器加载失败不应影响 YAML 能力
            errors["builtin_adapters"] = str(exc)
        for d in self.dirs:
            if not os.path.isdir(d):
                continue
            for fn in sorted(os.listdir(d)):
                if not fn.lower().endswith((".yaml", ".yml")):
                    continue
                p = os.path.join(d, fn)
                if not os.path.isfile(p):
                    continue
                try:
                    cap = load_capability_file(p)
                    items[cap.id] = cap
                except Exception as exc:
                    errors[fn] = str(exc)
        self._apply_settings(items)
        self._items = items
        self._errors = errors
        self._last_scan = time.time()
        return list(items.values())

    def list(self) -> List[Capability]:
        if self._items and (time.time() - self._last_scan) < self._cache_ttl:
            return list(self._items.values())
        return self.scan()

    def errors(self) -> Dict[str, str]:
        return dict(self._errors)

    def get(self, cid: str) -> Optional[Capability]:
        if not cid:
            return None
        if cid not in self._items or (time.time() - self._last_scan) >= self._cache_ttl:
            self.scan()
        return self._items.get(cid)

    def lint(self, cap: Capability) -> List[str]:
        return lint_capability(cap)

    def save_user(self, manifest) -> Capability:
        """保存到用户目录；manifest 可以是 dict、YAML 文本或 Capability。"""
        if isinstance(manifest, Capability):
            raw = manifest.raw
        elif isinstance(manifest, str):
            raw = yamlutil.load_yaml(manifest)
        else:
            raw = manifest
        errors = validate_manifest(raw)
        if errors:
            raise ValueError("manifest 校验失败：" + "；".join(errors))
        cid = str(raw["id"])
        if not ID_RE.match(cid):
            raise ValueError("非法能力 ID")
        os.makedirs(self.user_dir, exist_ok=True)
        path = os.path.join(self.user_dir, cid + ".yaml")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(yamlutil.dump_yaml(raw))
        self.scan()
        return self.get(cid)

    def remove_user(self, cid: str) -> bool:
        if not cid or not ID_RE.match(cid):
            return False
        removed = False
        for ext in (".yaml", ".yml"):
            p = os.path.join(self.user_dir, cid + ext)
            if os.path.isfile(p):
                os.remove(p)
                removed = True
        if removed:
            self.scan()
        return removed
