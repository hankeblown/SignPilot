#!/usr/bin/env python3
"""打包 SignPilot 为单文件 Windows 桌面应用（dist/SignPilot.exe）。"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    # 支持自定义输出名：当旧版 SignPilot.exe 正在运行被锁定时，可输出为 SignPilot-v1.2.exe 避免覆盖冲突
    exe_name = os.environ.get("SIGNPILOT_DIST_NAME", "SignPilot")
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onefile", "--windowed",
        f"--name={exe_name}",
        "--paths", ROOT,
        "--add-data", os.path.join(ROOT, "signpilot", "web") + ";signpilot/web",
        "--add-data", os.path.join(ROOT, "recipes") + ";recipes",
        "--exclude-module", "tkinter",
        "--exclude-module", "PyQt5",
        "--hidden-import", "yaml",
        os.path.join(ROOT, "app.py"),
    ]
    print("Running:", " ".join(cmd))
    subprocess.check_call(cmd, cwd=ROOT)


if __name__ == "__main__":
    main()
