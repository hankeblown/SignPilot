"""Stage beside the running binary so the final swap is local to one volume."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.error

from .. import __version__
from ..app.updates import UpdateController, checksum, fetch_asset

_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_FILES = ("SignPilot.exe", "SignPilot.exe.p7s", "UpdateHost.exe", "result.txt")
_FOLDER = re.compile(r"\.signpilot-update-[a-z0-9_]{8}")


def _linked(path):
    return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0) & 0x400)


def _cleanup(folder, parent):
    """Only remove our named work files, never user content or a rollback copy."""
    if (not folder or not _FOLDER.fullmatch(folder.name) or folder.parent != parent or
            not folder.is_dir() or _linked(folder) or (folder / "previous.exe").exists()):
        return
    try:
        if any(item.name not in _FILES or not item.is_file() or _linked(item) for item in folder.iterdir()):
            return
        for name in _FILES:
            item = folder / name
            if item.is_file() and not _linked(item):
                item.unlink()
        folder.rmdir()
    except OSError:
        pass


class WindowsInstaller:
    def __init__(self, target, helper, home):
        self.target = Path(target).absolute()
        self.helper = Path(helper).absolute()
        self.home = Path(home).absolute()
        self.work = None
        self.version = ""
        self.digest = ""

    def _native(self, *args):
        proc = subprocess.run([str(self.helper), *map(str, args)], timeout=25, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=_FLAGS)
        return proc.stdout.decode("ascii", "ignore").strip() if proc.returncode == 0 else "invalid"

    def identity(self):
        return self._native("identity", self.target)

    def prepare(self, version, stop, progress):
        self.discard()
        if _linked(self.target) or self.target.name.lower() != "signpilot.exe":
            raise ValueError("unexpected file")
        mode = self._native("mode", self.target)
        if mode not in ("local", "trusted"):
            raise ValueError("unsigned installation")
        digest = checksum(fetch_asset(version, "SHA256SUMS.txt", stop))
        signature = None
        if mode == "local":
            try:
                signature = fetch_asset(version, "SignPilot.exe.p7s", stop)
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    raise ValueError("matching signature unavailable") from None
                raise
        payload = fetch_asset(version, "SignPilot.exe", stop, progress)
        progress("verifying")
        if hashlib.sha256(payload).hexdigest() != digest:
            raise ValueError("checksum failed")
        if stop.is_set():
            raise InterruptedError()
        work = Path(tempfile.mkdtemp(prefix=".signpilot-update-", dir=self.target.parent))
        try:
            (work / "SignPilot.exe").write_bytes(payload)
            if signature is not None:
                (work / "SignPilot.exe.p7s").write_bytes(signature)
            if self._native("verify", self.target, work, version, digest) != "ok":
                raise ValueError("publisher or version mismatch")
            if stop.is_set():
                raise InterruptedError()
            self.work, self.version, self.digest = work, version, digest
        except Exception:
            _cleanup(work, self.target.parent)
            raise

    def launch(self, restart):
        # Run only our bundled installer. The native process rechecks the package
        # after the old program exits, before executing any downloaded code.
        work = self.work
        if not work or _linked(work) or not _FOLDER.fullmatch(work.name) or work.parent != self.target.parent:
            raise ValueError("missing package")
        if self._native("verify", self.target, work, self.version, self.digest) != "ok":
            raise ValueError("modified package")
        copied = work / "UpdateHost.exe"
        with self.helper.open("rb") as source, copied.open("xb") as dest:
            shutil.copyfileobj(source, dest)
        env = {k: v for k, v in os.environ.items() if not k.startswith("_PYI_") and k != "_MEIPASS2"}
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        subprocess.Popen([str(copied), "apply", str(self.target), str(work), self.version, self.digest,
                          str(os.getpid()), "restart" if restart else "exit", str(self.home)],
                         cwd=str(self.target.parent), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, creationflags=_FLAGS, close_fds=True)
        self.work = None

    def discard(self):
        _cleanup(self.work, self.target.parent)
        self.work = None

    def collect(self):
        # A completed helper cannot delete itself on Windows. A later startup
        # only removes its own fixed artifacts, leaving any recovery copy intact.
        latest, outcome = 0, ""
        recovery = False
        for work in self.target.parent.glob(".signpilot-update-*"):
            if (_FOLDER.fullmatch(work.name) and work.is_dir() and not _linked(work)
                    and (work / "UpdateHost.exe").is_file() and not _linked(work / "UpdateHost.exe")
                    and (work / "result.txt").is_file() and not _linked(work / "result.txt")):
                marker = work / "result.txt"
                info = marker.stat()
                result = marker.read_bytes() if info.st_size < 64 else b""
                if result not in (b"installed", b"rolled-back", b"rejected"):
                    continue
                if (work / "previous.exe").exists():
                    recovery = True
                    continue
                if info.st_mtime_ns >= latest:
                    latest, outcome = info.st_mtime_ns, result.decode("ascii")
                _cleanup(work, self.target.parent)
        return "recovery" if recovery else outcome


def desktop_updater(runtime, on_exit):
    if os.name != "nt" or not getattr(sys, "frozen", False) or runtime.demo:
        return None
    helper = Path(sys._MEIPASS) / "signpilot" / "infra" / "UpdateHost.exe"
    if not helper.is_file() or Path(sys.executable).name.lower() != "signpilot.exe":
        return None
    client = WindowsInstaller(sys.executable, helper, runtime.home)
    controller = UpdateController(__version__, runtime, client, on_exit, inspecting=True)
    threading.Thread(target=controller.inspect_installation, daemon=True, name="SignPilotInstallCheck").start()
    return controller
