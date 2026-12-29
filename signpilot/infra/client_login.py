"""Open the installed official client. The user signs in there."""
import os
from pathlib import Path
import subprocess
import sys

CLIENTS = ("workbuddy", "trae_cn", "qoder_cn")


class ClientLauncher:
    def __init__(self, bridge):
        self.bridge = bridge

    def __call__(self, cid):
        if cid not in CLIENTS:
            return "blocked"
        try:
            result = subprocess.run(
                [self.bridge, "open_client", cid], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, timeout=6, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if result.returncode == 0:
                return result.stdout.decode("ascii").strip()
        except (subprocess.TimeoutExpired, OSError, UnicodeError):
            pass
        return "failed"


def desktop_launcher():
    if os.name != "nt" or not getattr(sys, "frozen", False):
        return None
    helper = Path(sys._MEIPASS) / "signpilot" / "infra" / "WorkBuddyBridge.exe"
    return ClientLauncher(str(helper)) if helper.is_file() else None
