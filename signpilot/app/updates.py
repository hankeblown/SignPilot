"""Fixed repository lookup and the optional signed Windows update lifecycle."""
import http.client
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

RELEASES = "https://github.com/hankeblown/SignPilot/releases"
_TAG = re.compile(re.escape(RELEASES) + r"/tag/v([0-9]{1,8}\.[0-9]{1,8}\.[0-9]{1,8})")
_VERSION = re.compile(r"(?:0|[1-9][0-9]{0,7})(?:\.(?:0|[1-9][0-9]{0,7})){2}")
_LIMITS = {"SignPilot.exe": 64 * 1024 * 1024, "SHA256SUMS.txt": 4096, "SignPilot.exe.p7s": 128 * 1024}


class _ReleaseRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _latest_tag():
    # Fixed public URL only. No user-controlled endpoints, cookies or request
    # data. Stop at the first redirect and never open its destination.
    request = urllib.request.Request(RELEASES + "/latest", method="HEAD")
    opener = urllib.request.build_opener(_ReleaseRedirect())
    for attempt in range(2):
        try:
            with opener.open(request, timeout=6):
                return None
        except urllib.error.HTTPError as exc:
            with exc:
                if exc.code in (301, 302, 303, 307, 308):
                    return _TAG.fullmatch(exc.headers.get("Location", ""))
                return None
        except OSError:
            if attempt:
                raise


def check_for_updates(current):
    try:
        tag = _latest_tag()
        if tag:
            latest = tag.group(1)
            newer = tuple(map(int, latest.split("."))) > tuple(map(int, current.split(".")))
            return {"ok": True, "available": newer, "current": current, "latest": latest}
    except (OSError, ValueError, http.client.HTTPException):
        pass
    return {"ok": False, "message": "无法确认最新版本，请稍后重试或打开 GitHub 发布页。"}


def allowed_download(url):
    try:
        parts = urllib.parse.urlsplit(url)
        if (parts.scheme != "https" or parts.username is not None or parts.password is not None or
                parts.port not in (None, 443) or parts.fragment or "\\" in url or
                any(ord(c) < 33 for c in url)):
            return False
        if parts.hostname == "github.com":
            return bool(re.fullmatch(
                r"/hankeblown/SignPilot/releases/download/v[0-9]{1,8}(?:\.[0-9]{1,8}){2}/"
                r"(?:SignPilot\.exe(?:\.p7s)?|SHA256SUMS\.txt)", parts.path))
        return (parts.hostname == "release-assets.githubusercontent.com" and
                parts.path.startswith("/github-production-release-asset/") and ".." not in parts.path)
    except ValueError:
        return False


class _AssetRedirect(urllib.request.HTTPRedirectHandler):
    max_redirections = 4

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not allowed_download(newurl):
            raise ValueError("untrusted download location")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def checksum(contents):
    match = re.fullmatch(rb"([a-fA-F0-9]{64}) [ *]SignPilot\.exe(?:\r?\n)?", contents)
    if not match:
        raise ValueError("invalid checksum file")
    return match[1].decode("ascii").lower()


def fetch_asset(version, name, stop, progress=None):
    if not _VERSION.fullmatch(version) or name not in _LIMITS:
        raise ValueError("invalid release asset")
    if stop.is_set():
        raise InterruptedError()
    url = RELEASES + "/download/v" + version + "/" + name
    limit = _LIMITS[name]
    deadline = time.monotonic() + 300
    opener = urllib.request.build_opener(_AssetRedirect())
    try:
        response = opener.open(urllib.request.Request(url, headers={"Accept-Encoding": "identity"}), timeout=20)
    except urllib.error.HTTPError as exc:
        exc.close()
        raise
    with response:
        size = int(response.headers["Content-Length"]) if "Content-Length" in response.headers else None
        if response.status != 200 or (size is not None and not 0 < size <= limit):
            raise ValueError("unexpected release size")
        data = bytearray()
        while True:
            if stop.is_set() or time.monotonic() >= deadline:
                raise InterruptedError()
            block = response.read(min(128 * 1024, limit - len(data) + 1))
            if not block:
                break
            data.extend(block)
            if len(data) > limit:
                raise ValueError("oversize asset")
            if progress and size:
                progress(min(100, int(len(data) * 100 / size)))
        if not data or (size is not None and len(data) != size):
            raise ValueError("incomplete download")
        return bytes(data)


class UpdateController:
    """Downloads never trigger a restart. Only a user request or an idle exit applies a verified package."""

    def __init__(self, version, runtime, installer, on_exit, *, inspecting=False):
        self.version, self.runtime, self.installer, self.on_exit = version, runtime, installer, on_exit
        self._gate = threading.RLock()
        self._stop = threading.Event()
        self._worker = None
        self._next_tick = 0
        self._state = {"phase": "idle", "latest": "", "progress": 0, "message": "",
                       "signature": "checking" if inspecting else "", "previous": ""}

    def inspect_installation(self):
        try:
            kind = self.installer.identity()
        except Exception:
            kind = "invalid"
        try:
            previous = self.installer.collect()
        except OSError:
            previous = ""
        self._change(signature=kind if kind in ("personal", "publisher") else "invalid", previous=previous)

    def state(self):
        with self._gate:
            return dict(self._state)

    def _change(self, phase=None, **fields):
        with self._gate:
            if phase is not None:
                self._state["phase"] = phase
            self._state.update(fields)

    def tick(self):
        if time.monotonic() < self._next_tick or self._stop.is_set():
            return
        if self.state()["signature"] in ("checking", "invalid") or self.runtime.settings.get("auto_update") is not True:
            return
        self._next_tick = time.monotonic() + 30
        try:
            now = int(time.time())
            last = int(self.runtime.storage.meta_get("last_update_check", "0"))
            if 0 <= now - last < 86400:
                return
            self.runtime.storage.meta_set("last_update_check", str(now))
            self.prepare(automatic=True)
        except (ValueError, OSError):
            self._change("error", message="检查更新失败，请稍后重试")

    def prepare(self, *, automatic=False):
        with self._gate:
            if self._stop.is_set():
                return {"ok": False, "message": "程序即将退出"}
            if self._state["signature"] in ("checking", "invalid"):
                return {"ok": False, "message": "当前程序的签名尚未确认，无法自动安装"}
            if self._state["phase"] in ("ready", "installing") or (self._worker and self._worker.is_alive()):
                return {"ok": True, **self.state()}
            self._change("checking", latest="", progress=0, message="")
            self._worker = threading.Thread(target=self._download, args=(automatic,), daemon=True,
                                            name="SignPilotUpdate")
            self._worker.start()
            return {"ok": True, **self.state()}

    def _download(self, automatic):
        try:
            reply = check_for_updates(self.version)
            latest = reply.get("latest") or ""
            if not reply.get("ok") or not _VERSION.fullmatch(latest):
                raise ValueError("invalid version")
            if tuple(map(int, latest.split("."))) <= tuple(map(int, self.version.split("."))):
                self._change("current", latest=latest)
                return
            if self._stop.is_set() or (automatic and self.runtime.settings.get("auto_update") is not True):
                self._change("idle")
                return
            self._change("downloading", latest=latest)

            def progress(value):
                if isinstance(value, int):
                    self._change(progress=value)
                else:
                    self._change(value)

            self.installer.prepare(latest, self._stop, progress)
            if self._stop.is_set() or (automatic and self.runtime.settings.get("auto_update") is not True):
                self.installer.discard()
                self._change("idle", latest="", progress=0)
                return
            self._change("ready", progress=100)
        except Exception as exc:
            self.installer.discard()
            if isinstance(exc, (ValueError, FileNotFoundError)) and self.state()["latest"]:
                message = "安装包或发布者签名验证失败，已保留当前版本。请查看发布说明。"
            elif isinstance(exc, PermissionError):
                message = "当前目录不能写入，请将程序移到可写目录后重试。"
            else:
                message = "未能完成更新，请检查网络后重试。当前版本可以继续使用。"
            self._change("error", message=message)

    def _launch(self, restart):
        with self._gate:
            if self._state["phase"] != "ready":
                return {"ok": False, "message": "尚未准备好更新"}
            if not self.runtime.runner.reserve_exit():
                return {"ok": False, "message": "请等查询、领取或验证码确认完成后再更新"}
            try:
                self.installer.launch(restart)
            except Exception:
                self.runtime.runner.cancel_exit()
                self._change("error", message="未能启动安装程序，原版本已保留。请重新下载。")
                self.installer.discard()
                return {"ok": False, **self.state()}
            self._change("installing")
            return {"ok": True, **self.state()}

    def restart(self):
        result = self._launch(True)
        if result["ok"]:
            self.on_exit()
        return result

    def wait(self, timeout):
        if self._worker:
            self._worker.join(timeout)

    def close(self):
        self._stop.set()
        self.wait(0.3)
        if self.state()["phase"] == "ready":
            if self.runtime.settings.get("auto_update") is True and self._launch(False)["ok"]:
                return
            self.installer.discard()
