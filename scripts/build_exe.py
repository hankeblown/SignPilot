#!/usr/bin/env python3
"""打包 SignPilot 为单文件 Windows 桌面应用（dist/SignPilot.exe）。"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onefile", "--windowed",
        "--name=SignPilot",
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
