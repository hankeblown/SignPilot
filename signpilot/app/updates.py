"""User-initiated release lookup. Never download or execute an update."""
import http.client
import re
import urllib.error
import urllib.request

RELEASES = "https://github.com/hankeblown/SignPilot/releases"
_TAG = re.compile(re.escape(RELEASES) + r"/tag/v([0-9]{1,8}\.[0-9]{1,8}\.[0-9]{1,8})")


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
