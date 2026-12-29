"""本机 AI Agent / 编程助手扫描器：识别已安装客户端与常见扩展，判断积分支持等级。"""
import os

# 已知 Agent 指纹库：support 取值 native（本机已内置直接领）/ url（官网可能有积分页可自动检测）/ none（订阅额度制，无每日签到）
KNOWN_AGENTS = [
    {"key": "workbuddy", "name": "WorkBuddy", "recipe_id": "workbuddy", "support": "disabled",
     "dir_names": ["WorkBuddy", "workbuddy"], "reg_keywords": ["workbuddy"], "proc_names": ["workbuddy-app.exe", "workbuddy.exe"],
     "color": "#4f7cff", "points_url": "", "note": "旧脚本已禁用，请在 SignPilot Windows 桌面版中使用 Buddy 加油站"},
    {"key": "trae_cn", "name": "Trae CN（国内版）", "recipe_id": "trae_cn", "support": "native",
     "dir_names": ["Trae CN", "TRAE SOLO CN"], "reg_keywords": ["trae cn"], "proc_names": ["trae cn.exe"],
     "color": "#00b96b", "points_url": "", "note": "内置支持每日签到积分，本机免配置"},
    {"key": "qoder_cn", "name": "Qoder CN（国内版）", "recipe_id": "qoder_cn", "support": "native",
     "dir_names": ["com.qodercn.app.stable"], "reg_keywords": ["qoder cn"], "proc_names": ["qoder cn.exe"],
     "color": "#7c5cff", "points_url": "", "note": "内置支持每日 Credits 领取（10:00 刷新）"},
    {"key": "codebuddy", "name": "CodeBuddy（腾讯代码助手）", "support": "url",
     "dir_names": ["CodeBuddy", "codebuddy", "CodeBuddy CN"], "reg_keywords": ["codebuddy"], "proc_names": ["codebuddy.exe"],
     "color": "#0ea5e9", "points_url": "https://www.codebuddy.ai/", "note": "可尝试用官网地址自动检测积分/活动接口"},
    {"key": "trae_global", "name": "Trae（国际版）", "support": "url",
     "dir_names": ["Trae", "TRAE SOLO"], "reg_keywords": ["trae"], "exclude_reg": ["trae cn"], "proc_names": ["trae.exe"],
     "color": "#14b8a6", "points_url": "https://www.trae.ai/", "note": "国际版活动以官网为准，可用网址自动检测试试"},
    {"key": "cursor", "name": "Cursor", "support": "none",
     "dir_names": ["Cursor", "cursor"], "reg_keywords": ["cursor"], "proc_names": ["cursor.exe"],
     "color": "#111827", "points_url": "", "note": "订阅额度制，官方暂无每日签到积分活动"},
    {"key": "windsurf", "name": "Windsurf（原 Codeium）", "support": "url",
     "dir_names": ["Windsurf", "windsurf"], "reg_keywords": ["windsurf"], "proc_names": ["windsurf.exe"],
     "color": "#06b6d4", "points_url": "https://windsurf.com/", "note": "可关注官网奖励活动，支持网址自动检测"},
    {"key": "kiro", "name": "Kiro（AWS AI IDE）", "support": "none",
     "dir_names": ["Kiro", "kiro"], "reg_keywords": ["kiro"], "proc_names": ["kiro.exe"],
     "color": "#f59e0b", "points_url": "", "note": "按套餐额度计费，无每日签到模块"},
    {"key": "vscode", "name": "VS Code（含 Copilot）", "support": "none",
     "dir_names": ["Code"], "reg_keywords": ["visual studio code"], "proc_names": ["code.exe"],
     "color": "#3b82f6", "points_url": "", "note": "本体无每日签到积分；安装的扩展见下方扫描"},
    {"key": "claude_code", "name": "Claude Code（CLI）", "support": "none",
     "home_dirs": [".claude"], "dir_names": [], "reg_keywords": [], "proc_names": [],
     "color": "#d97706", "points_url": "", "note": "按 API/订阅额度计费，无每日签到"},
]

# VS Code 系扩展形式的 Agent（扫描 ~/.vscode/extensions 与 ~/.vscode-insiders/extensions）
VSCODE_AGENT_EXTS = [
    {"prefix": "saoudrizwan.claude-dev", "name": "Cline（VS Code 扩展 Agent）", "support": "none",
     "color": "#2563eb", "note": "模型 API 计费扩展，无官方每日签到；第三方中转站可用网址检测"},
    {"prefix": "rooveterinaryinc.roo-cline", "name": "Roo Code（VS Code 扩展 Agent）", "support": "none",
     "color": "#10b981", "note": "模型 API 计费扩展，无官方每日签到"},
    {"prefix": "augment.vscode-augment", "name": "Augment Code", "support": "url",
     "color": "#7c3aed", "points_url": "https://www.augmentcode.com/", "note": "可尝试官网活动页网址检测"},
    {"prefix": "continue.continue", "name": "Continue（开源 AI 助手）", "support": "none",
     "color": "#64748b", "note": "开源扩展，本身不发积分"},
    {"prefix": "tongyi-lingma", "name": "通义灵码", "support": "url",
     "color": "#f97316", "points_url": "https://lingma.aliyun.com/", "note": "阿里系活动可尝试网址自动检测"},
    {"prefix": "alibaba-cloud.tongyi-lingma", "name": "通义灵码", "support": "url",
     "color": "#f97316", "points_url": "https://lingma.aliyun.com/", "note": "阿里系活动可尝试网址自动检测"},
]


def _registry_uninstall_names():
    names = []
    if os.name != "nt":
        return names
    try:
        import winreg
    except ImportError:
        return names
    roots = [(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
             (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
             (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall")]
    for hive, sub in roots:
        try:
            with winreg.OpenKey(hive, sub) as key:
                i = 0
                while True:
                    try:
                        subkey_name = winreg.EnumKey(key, i)
                        i += 1
                        try:
                            with winreg.OpenKey(key, subkey_name) as sk:
                                dn = winreg.QueryValueEx(sk, "DisplayName")[0]
                                if dn:
                                    names.append(str(dn).lower())
                            # 子键名本身也常含产品名
                            names.append(subkey_name.lower())
                        except OSError:
                            continue
                    except OSError:
                        break
        except OSError:
            continue
    return list(set(names))


def _vscode_extensions(home_dir=None):
    home = home_dir or os.path.expanduser("~")
    out = []
    for base in (os.path.join(home, ".vscode", "extensions"),
                 os.path.join(home, ".vscode-insiders", "extensions"),
                 os.path.join(home, ".cursor", "extensions")):
        if not os.path.isdir(base):
            continue
        for fn in os.listdir(base):
            out.append(fn.lower())
    return out


def scan_installed_agents(extra_roots=None, reg_names=None, ext_names=None, isolated: bool = False) -> dict:
    """扫描本机已安装的 AI Agent，返回已安装列表与未安装的内置支持项。

    extra_roots / reg_names / ext_names 允许测试时注入虚拟环境数据。
    """
    home = os.path.expanduser("~")
    local_app = os.environ.get("LOCALAPPDATA") or os.path.join(home, "AppData", "Local")
    roaming_app = os.environ.get("APPDATA") or os.path.join(home, "AppData", "Roaming")
    search_dirs = [os.path.join(local_app, "Programs"), local_app, roaming_app]
    if extra_roots:
        search_dirs = list(extra_roots) + search_dirs
    if isolated:
        search_dirs = list(extra_roots or [])
        home = search_dirs[0] if search_dirs else home
        roaming_app = home
        local_app = home

    existing_dirs = set()
    for base in search_dirs:
        if os.path.isdir(base):
            for d in os.listdir(base):
                existing_dirs.add(d.lower())

    regs = [r.lower() for r in reg_names] if reg_names is not None else _registry_uninstall_names()
    exts = ext_names if ext_names is not None else _vscode_extensions(home)

    installed = []
    missing_builtin = []
    for spec in KNOWN_AGENTS:
        evidence = ""
        for d in spec.get("dir_names", []):
            if d.lower() in existing_dirs:
                evidence = "检测到程序目录"
                break
        if not evidence:
            for hd in spec.get("home_dirs", []):
                if os.path.isdir(os.path.join(home, hd)):
                    evidence = "检测到配置目录"
                    break
        if not evidence and spec.get("reg_keywords"):
            for r in regs:
                if any(k in r for k in spec["reg_keywords"]) and not any(x in r for x in spec.get("exclude_reg", [])):
                    evidence = "检测到系统安装记录"
                    break
        item = dict(spec)
        if evidence:
            item["evidence"] = evidence
            item.pop("reg_keywords", None)
            item.pop("dir_names", None)
            item.pop("exclude_reg", None)
            installed.append(item)
        elif spec["support"] == "native":
            item["evidence"] = "本机未检测到客户端"
            missing_builtin.append(item)

    seen_names = {x["name"] for x in installed}
    for e in VSCODE_AGENT_EXTS:
        for fn in exts:
            if fn.startswith(e["prefix"].lower()):
                item = dict(e)
                item["key"] = e["prefix"]
                item["evidence"] = "检测到已安装的 AI 扩展（" + fn.split("-")[0] + "）"
                if item["name"] not in seen_names:
                    installed.append(item)
                    seen_names.add(item["name"])
                break

    return {"installed": installed, "missing_builtin": missing_builtin,
            "summary": f"共识别到 {len(installed)} 个本机 AI 工具/扩展"}
