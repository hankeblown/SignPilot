"""Windows desktop transport. Only the bundled, build-time helper runs.

The registered protocol is used to identify an installation directory only.
We never run the registry command or read the client's account files.
"""
import ntpath
import os
from pathlib import Path
import re
import subprocess
import sys
import time


def install_dir(command):
    match = re.fullmatch(r'"([A-Za-z]:\\[^"<>|?*:]+\\WorkBuddy\.exe)"(?:\s+"%1")?',
                         str(command).strip(), re.IGNORECASE)
    if not match or ntpath.normpath(match[1]) != match[1]:
        return ""
    return ntpath.dirname(match[1])


class WorkBuddyClient:
    def __init__(self, bridge, folder):
        self.bridge = bridge
        self.folder = folder

    def __call__(self, action, timeout):
        if action not in ("status", "show_status", "claim"):
            raise ValueError("unsupported client action")
        if action == "claim":
            # The client might have submitted even if we never saw its reply.
            return self._invoke(action, timeout)
        if timeout <= 0:
            return "timeout"

        # A stuck UI Automation provider used to consume the *whole* deadline.
        # Reserve a third for one independent reader (normally 4+2 or 6+3s).
        # Preserve short caller-specified budgets and account for process startup.
        deadline = time.monotonic() + timeout
        first = timeout - timeout / 3 if timeout >= 4.5 else timeout
        result = self._invoke(action, first)
        stalled = result in ("timeout", "uncertain", "unreadable")
        incomplete = action == "show_status" and result in ("changed", "hidden")
        if not (stalled or incomplete) or deadline - time.monotonic() < 1.25:
            return result
        if result != "timeout":
            # The tray launcher can replace the accessibility tree mid-frame.
            time.sleep(0.18)
        remaining = deadline - time.monotonic()
        if remaining < 1.0:
            return result
        # Always passive. Never restore the window, select another tab or
        # replay a claim. Accept only a known read-only result from this probe.
        observed = self._invoke("status", remaining)
        if (observed in ("already", "busy", "login", "blocked", "closed", "background")
                or re.fullmatch(r"ready:[1-9][0-9]{0,4}", observed)):
            return observed
        if stalled and observed in ("station", "no_offer", "changed", "hidden", "unreadable"):
            return observed
        return result

    def _invoke(self, action, timeout):
        try:
            result = subprocess.run(
                [self.bridge, action, self.folder], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if result.returncode == 0:
                return result.stdout.decode("ascii").strip()
        except subprocess.TimeoutExpired:
            return "uncertain" if action == "claim" else "timeout"
        except (OSError, UnicodeError):
            pass
        return "uncertain"


def desktop_client():
    if os.name != "nt" or not getattr(sys, "frozen", False):
        return None
    import winreg
    bridge = Path(sys._MEIPASS) / "signpilot" / "infra" / "WorkBuddyBridge.exe"
    if not bridge.is_file():
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"workbuddy\shell\open\command") as key:
            folder = install_dir(winreg.QueryValueEx(key, "")[0])
        if folder and (Path(folder) / "WorkBuddy.exe").is_file():
            return WorkBuddyClient(str(bridge), folder)
    except OSError:
        pass
    return None
