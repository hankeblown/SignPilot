"""导出：云端配置包（zip）与可分享能力包（json）。"""
import datetime
import json
import os
import re
import zipfile

from .. import yamlutil


def _yaml_caps(runtime):
    out = []
    for cap in runtime.registry.list():
        if getattr(cap, "runtime", "") != "http":
            continue
        raw = getattr(cap, "raw", None)
        if isinstance(raw, dict) and isinstance(raw.get("request"), dict):
            out.append(cap)
    return out


def prepare_cloud_bundle(runtime, out_dir: str = None) -> dict:
    """生成云端配置包：所有 http 能力 YAML + 操作步骤 + GitHub Secret 名称清单（不含明文密钥）。"""
    caps = _yaml_caps(runtime)
    rows = []
    seen = set()
    for cap in caps:
        for key in cap.secrets:
            if key in seen:
                continue
            seen.add(key)
            short = re.sub(r"[^A-Za-z0-9]", "_", key).upper()
            rows.append({
                "key": key,
                "github_name": short,
                "github_name_full": "SIGNPILOT_SECRET_" + short,
                "label": key.split(".")[-1],
                "recipe_name": cap.name,
                "configured": runtime.vault.has(key),
            })
    if "notify.webhook" not in seen:
        rows.append({
            "key": "notify.webhook", "github_name": "NOTIFY_WEBHOOK",
            "github_name_full": "SIGNPILOT_SECRET_NOTIFY_WEBHOOK",
            "label": "手机推送通知地址（不需要推送可不填）", "recipe_name": "全局推送",
            "configured": runtime.vault.has("notify.webhook"),
        })
    out_dir = out_dir or os.path.join(runtime.home, "exports")
    os.makedirs(out_dir, exist_ok=True)
    zip_path = os.path.join(out_dir, "SignPilot云端配置包.zip")
    lines = [
        "SignPilot 2.0 云端自动签到 - 3 步搞定（电脑关机也能领）",
        "",
        "第 1 步：把这个压缩包解压，里面有一个 my_recipes 文件夹。",
        "        把它放到你 Fork 的 SignPilot 仓库里（和 README.md 同一层），然后提交。",
        "",
        "第 2 步：打开 GitHub 仓库网页 -> Settings -> Secrets and variables -> Actions -> New repository secret。",
        "        按下面清单逐个添加（Name 填英文代号，Secret 粘贴对应的 Cookie / Token）：",
    ]
    for r in rows:
        lines.append(f"        {r['github_name']:<32} <- {r['recipe_name']} - {r['label']}（本机已填写: {'是' if r['configured'] else '否'}）")
    lines += [
        "",
        "第 3 步：打开仓库 Actions 页面 -> SignPilot Daily Cloud -> Enable workflow。",
        "        点 Run workflow 可先手动测试一次；之后每天自动运行，失败会自动建 Issue 提醒。",
    ]
    consents = []
    for cap in caps:
        if getattr(cap, "risk", "") == "low":
            consents.append({
                "id": cap.id,
                "name": cap.name,
                "risk": cap.risk,
                "permission_hash": runtime.policy.permission_hash(cap),
            })
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("操作步骤.txt", "\n".join(lines))
        for cap in caps:
            zf.writestr(f"my_recipes/{cap.id}.yaml", yamlutil.dump_yaml(cap.raw))
        # 云端只允许 low 风险且已有有效 consent 的能力；consent 由桌面端导出时按当前权限指纹签发
        zf.writestr("my_recipes/consents.json", json.dumps({"consents": consents}, ensure_ascii=False, indent=2))
    return {"ok": True, "zip_path": zip_path, "recipe_count": len(caps), "secrets": rows}


def export_bundle(runtime, ids=None) -> dict:
    """导出不含密钥的公开能力包（JSON）。"""
    caps = [c for c in _yaml_caps(runtime) if not ids or c.id in ids]
    out_dir = os.path.join(runtime.home, "exports")
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "signpilot_capabilities_%s.json" % datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"app": "SignPilot", "version": 2, "capabilities": [c.raw for c in caps]}, fh, ensure_ascii=False, indent=2)
    return {"ok": True, "path": path, "count": len(caps)}
