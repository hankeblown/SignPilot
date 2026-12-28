#!/usr/bin/env python3
"""把 SignPilot 打包为单文件 Windows 可执行程序（dist/SignPilot.exe）。

用法：
    python -m pip install pyinstaller
    python scripts/build_exe.py

产物：
    dist/SignPilot.exe

行为：
    SignPilot.exe                 # 启动本地控制台并打开浏览器（双击即用）
    SignPilot.exe demo --open     # 一键演示
    SignPilot.exe mcp             # 作为 MCP Server（stdio）运行
    SignPilot.exe serve --port 8765
    SignPilot.exe report --json
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main() -> int:
    try:
        import PyInstaller  # noqa: F401
    except Exception:
        print("未安装 PyInstaller，请先执行：python -m pip install pyinstaller", file=sys.stderr)
        return 1

    name = os.environ.get("SIGNPILOT_EXE_NAME", "SignPilot")
    sep = ";" if os.name == "nt" else ":"
    web_dir = os.path.join(ROOT, "signpilot", "web")
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onefile", "--console",
        f"--name={name}",
        "--paths", ROOT,
        "--add-data", f"{web_dir}{sep}signpilot/web",
        "--hidden-import", "signpilot.interfaces.http_api",
        "--hidden-import", "signpilot.interfaces.demo",
        "--hidden-import", "signpilot.interfaces.mcp_server",
        "--hidden-import", "signpilot.interfaces.desktop",
        "--hidden-import", "signpilot.interfaces.tray",
        "--hidden-import", "signpilot.interfaces.scheduler",
        "--hidden-import", "signpilot.interfaces.autostart",
        "--hidden-import", "signpilot.infra.url_detect",
        "--hidden-import", "signpilot.infra.agent_scan",
        "--hidden-import", "signpilot.infra.login_capture",
        "--hidden-import", "signpilot.infra.cdp_client",
        "--hidden-import", "signpilot.infra.edge_win",
        "--hidden-import", "signpilot.infra.toast_win",
        "--hidden-import", "signpilot.builtin.adapters",
        "--hidden-import", "signpilot.app.export_service",
        "--hidden-import", "signpilot.app.import_service",
        "--hidden-import", "signpilot.app.ai_builder",
        "--hidden-import", "signpilot.app.security_demo",
        "--hidden-import", "signpilot.app.sync_service",
        "--exclude-module", "tkinter",
        "--exclude-module", "PyQt5",
        "--exclude-module", "PySide6",
        os.path.join(ROOT, "scripts", "exe_entry.py"),
    ]
    print("Running:", " ".join(cmd))
    subprocess.check_call(cmd, cwd=ROOT)
    out = os.path.join(ROOT, "dist", name + (".exe" if os.name == "nt" else ""))
    if os.path.isfile(out):
        size_mb = os.path.getsize(out) / (1024 * 1024)
        print(f"Built: {out} ({size_mb:.1f} MB)")
        return 0
    print("构建完成但未找到产物，请检查 dist/ 目录", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
