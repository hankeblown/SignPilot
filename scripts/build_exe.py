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
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def build_workbuddy(folder, test_source=None):
    """Embed the OS UI Automation interfaces at build time. No SDK on user machines."""
    framework = os.path.join(os.environ["SystemRoot"], "Microsoft.NET", "Framework64", "v4.0.30319")
    compiler = os.path.join(framework, "csc.exe")
    os.makedirs(folder, exist_ok=True)
    sdk = os.path.join(os.environ["ProgramFiles(x86)"], "Microsoft SDKs", "Windows", "v10.0A", "bin")
    importer = shutil.which("tlbimp.exe")
    if not importer:
        candidates = [os.path.join(sdk, "NETFX " + version + " Tools", "x64", "TlbImp.exe")
                      for version in ("4.8.1", "4.8", "4.7.2")]
        importer = next((path for path in candidates if os.path.isfile(path)), None)
    if not importer:
        raise RuntimeError("请安装 .NET Framework 4.8 SDK（需要 TlbImp.exe）")
    interop = os.path.join(folder, "Interop.UIAutomationClient.dll")
    subprocess.run([importer, os.path.join(os.environ["SystemRoot"], "System32", "UIAutomationCore.dll"),
                    "/nologo", "/silent", "/namespace:UIAutomationClient", "/out:" + interop], check=True)
    output = os.path.join(folder, "WorkBuddyBridge.exe")
    sources = [os.path.join(ROOT, "signpilot", "infra", name)
               for name in ("WorkBuddyBridge.cs", "ClientLauncher.cs")]
    if test_source:
        sources.extend(["/main:WorkBuddyChecks", str(test_source)])
        sources.append("/reference:" + os.path.join(framework, "System.Xaml.dll"))
        sources.extend(["/reference:" + os.path.join(framework, "WPF", dll + ".dll")
                        for dll in ("PresentationCore", "PresentationFramework", "UIAutomationTypes", "WindowsBase")])
    subprocess.run([compiler, "/nologo", "/codepage:65001", "/optimize+", "/target:exe", "/out:" + output,
                    "/link:" + interop, *sources], check=True)
    return output


def build_update_host(folder):
    """Standalone verifier/installer runs after the PyInstaller child has exited."""
    os.makedirs(folder, exist_ok=True)
    compiler = os.path.join(os.environ["SystemRoot"], "Microsoft.NET", "Framework64", "v4.0.30319", "csc.exe")
    path = os.path.join(folder, "UpdateHost.exe")
    subprocess.run([compiler, "/nologo", "/codepage:65001", "/optimize+", "/target:exe",
                    "/reference:System.Security.dll", "/out:" + path,
                    os.path.join(ROOT, "signpilot", "infra", "UpdateHost.cs")], check=True)
    return path


def windows_version_file() -> str:
    """Use the same version in Windows Explorer, the CLI and the dashboard."""
    sys.path.insert(0, ROOT)
    from signpilot import __version__

    version = tuple(map(int, __version__.split("."))) + (0,)
    path = os.path.join(ROOT, "build", "SignPilot-version.txt")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={version}, prodvers={version}, mask=0x3f, flags=0,
                    OS=0x40004, fileType=1, subtype=0, date=(0,0)),
  kids=[
    StringFileInfo([StringTable("040904B0", [
      StringStruct("FileDescription", "SignPilot"),
      StringStruct("FileVersion", "{__version__}"),
      StringStruct("InternalName", "SignPilot"),
      StringStruct("OriginalFilename", "SignPilot.exe"),
      StringStruct("ProductName", "SignPilot"),
      StringStruct("ProductVersion", "{__version__}")
    ])]),
    VarFileInfo([VarStruct("Translation", [1033, 1200])])
  ]
)""")
    return path


def main() -> int:
    try:
        import PyInstaller  # noqa: F401
    except Exception:
        print("未安装 PyInstaller，请先执行：python -m pip install pyinstaller", file=sys.stderr)
        return 1

    name = os.environ.get("SIGNPILOT_EXE_NAME", "SignPilot")
    sep = ";" if os.name == "nt" else ":"
    web_dir = os.path.join(ROOT, "signpilot", "web")
    bridge = build_workbuddy(os.path.join(ROOT, "build", "native")) if os.name == "nt" else None
    updater = build_update_host(os.path.join(ROOT, "build", "native")) if os.name == "nt" else None
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onefile", "--console",
        *(["--icon", os.path.join(web_dir, "favicon.ico"), "--version-file", windows_version_file()]
          if os.name == "nt" else []),
        f"--name={name}",
        "--paths", ROOT,
        "--add-data", f"{web_dir}{sep}signpilot/web",
        *(["--add-binary", f"{bridge}{sep}signpilot/infra"] if bridge else []),
        *(["--add-binary", f"{updater}{sep}signpilot/infra"] if updater else []),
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
