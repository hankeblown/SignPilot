"""配方注册中心：内置本机适配器 + 内置 YAML 配方 + custom_recipes 下的 YAML 与 Python 插件。"""
import importlib.util
import json
import os
import sys
import threading

from . import CUSTOM_RECIPES_DIR, BUNDLED_RECIPES_DIR, WORK_DIR, ensure_dirs

PUBLIC_RECIPES_DIR = os.path.join(WORK_DIR, "my_recipes")
from .builtin_local import builtin_adapters
from .engine import YamlRecipe
from .yamlutil import load_yaml


class PythonPluginWrapper:
    """把符合旧式 Plugin 约定的 Python 文件包装为统一对象。"""

    kind = "python"
    source = "custom-python"

    def __init__(self, cls, recipe_id: str):
        self.instance = cls()
        self.recipe_id = getattr(self.instance, "plugin_id", recipe_id)
        self.name = getattr(self.instance, "name", self.recipe_id)
        self.description = getattr(self.instance, "description", "")
        self.category = getattr(self.instance, "category", "积分")
        self.icon = getattr(self.instance, "icon", self.name[:1].upper())
        self.color = getattr(self.instance, "color", "#5b8cff")
        self.version = str(getattr(self.instance, "version", "1.0"))
        self.enabled = getattr(self.instance, "enabled", True) is not False
        self.points_value = getattr(self.instance, "points_value", None)
        self.config_schema = getattr(self.instance, "config_schema", []) or []
        self.vault_schema = getattr(self.instance, "vault_schema", []) or []
        self.doc = getattr(self.instance, "doc", "")

    def run(self, ctx):
        return self.instance.run(ctx)

    def status(self, ctx):
        fn = getattr(self.instance, "status", None)
        return fn(ctx) if fn else None

    def verify(self, ctx, result):
        fn = getattr(self.instance, "verify", None)
        return fn(ctx, result) if fn else result

    def to_info(self):
        from .models import RecipeInfo
        return RecipeInfo(
            recipe_id=self.recipe_id, name=self.name, description=self.description,
            category=self.category, icon=self.icon, color=self.color,
            source=self.source, kind=self.kind, version=self.version, enabled=self.enabled,
            config_schema=self.config_schema, vault_schema=self.vault_schema,
            points_value=self.points_value, doc=self.doc,
        )


class Registry:
    def __init__(self):
        self._lock = threading.RLock()
        self._items = {}

    def scan(self):
        ensure_dirs()
        items = {}
        for a in builtin_adapters():
            items[a.recipe_id] = a

        for d, source in ((BUNDLED_RECIPES_DIR, "builtin-recipe"), (PUBLIC_RECIPES_DIR, "public-recipe"),
                          (CUSTOM_RECIPES_DIR, "custom")):
            if not os.path.isdir(d):
                continue
            for fn in sorted(os.listdir(d)):
                p = os.path.join(d, fn)
                if not os.path.isfile(p):
                    continue
                try:
                    if fn.lower().endswith((".yaml", ".yml")):
                        spec = load_yaml(open(p, encoding="utf-8").read())
                        if not isinstance(spec, dict):
                            continue
                        r = YamlRecipe(spec, os.path.splitext(fn)[0], source=source)
                        items[r.recipe_id] = r
                    elif fn.lower().endswith(".py") and not fn.startswith("_") and source in ("custom", "public-recipe"):
                        mod_name = "sp_user_" + fn[:-3]
                        spec = importlib.util.spec_from_file_location(mod_name, p)
                        mod = importlib.util.module_from_spec(spec)
                        spec.loader.exec_module(mod)
                        cls = getattr(mod, "Plugin", None) or getattr(mod, "PLUGIN_CLASS", None)
                        if cls is not None:
                            w = PythonPluginWrapper(cls, fn[:-3])
                            items[w.recipe_id] = w
                except Exception as exc:
                    items["_broken_" + fn] = _BrokenRecipe(fn, str(exc))
        with self._lock:
            self._items = items
        return len(items)

    def all(self):
        with self._lock:
            return list(self._items.values())

    def get(self, recipe_id: str):
        with self._lock:
            return self._items.get(recipe_id)

    def save_custom_yaml(self, content: str) -> str:
        spec = load_yaml(content)
        if not isinstance(spec, dict) or not spec.get("request") and spec.get("kind", "http") != "command":
            raise ValueError("YAML 配方缺少 request（或 kind: command）节点")
        import re
        rid = re.sub(r"[^a-zA-Z0-9_-]", "_", str(spec.get("id") or "custom_recipe"))
        spec["id"] = rid
        os.makedirs(CUSTOM_RECIPES_DIR, exist_ok=True)
        from .yamlutil import dump_yaml
        with open(os.path.join(CUSTOM_RECIPES_DIR, rid + ".yaml"), "w", encoding="utf-8") as fh:
            fh.write(dump_yaml(spec))
        self.scan()
        return rid

    def delete_custom(self, recipe_id: str) -> bool:
        for ext in (".yaml", ".yml", ".py"):
            p = os.path.join(CUSTOM_RECIPES_DIR, recipe_id + ext)
            if os.path.isfile(p):
                os.remove(p)
                self.scan()
                return True
        return False

    def export_bundle(self, recipe_ids=None) -> dict:
        """导出可分享给社区的非敏感配方包（绝不含 vault 与 config 私密值）。"""
        out = []
        for r in self.all():
            if isinstance(r, YamlRecipe):
                if recipe_ids and r.recipe_id not in recipe_ids:
                    continue
                out.append(r.spec)
        return {"app": "SignPilot", "version": 1, "recipes": out}


class _BrokenRecipe:
    def __init__(self, fn, err):
        self.recipe_id = "_broken_" + fn
        self.name = "损坏配方: " + fn
        self.description = err
        self.category = "积分"
        self.icon = "!"
        self.color = "#ef4444"
        self.version = "0"
        self.enabled = False
        self.kind = "yaml"
        self.source = "broken"
        self.points_value = None
        self.config_schema = []
        self.vault_schema = []
        self.doc = err

    def to_info(self):
        from .models import RecipeInfo
        return RecipeInfo(recipe_id=self.recipe_id, name=self.name, description=self.description,
                          category=self.category, icon=self.icon, color=self.color,
                          source=self.source, enabled=False, doc=self.doc)
