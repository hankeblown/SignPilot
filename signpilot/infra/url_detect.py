"""网址自动检测：从本机浏览器或登录小窗口拿到 Cookie → 分析页面/JS → 发现签到接口 → 生成候选 manifest。

安全约束：
- 只读取目标域名下的 Cookie（严格后缀匹配），Cookie 只保存在服务端内存暂存会话（10 分钟过期）；
- 只做只读 GET 探测，不自动 POST 试领；
- 生成的 manifest 标记 trust: local + needs_review: true，需要用户确认后保存。
"""
import concurrent.futures
import json
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import time
import urllib.parse

from .. import yamlutil
from ..builtin.crypto import chromium_v10_decrypt, read_chromium_key
from ..core.errors import HttpError
from ..core.manifest import validate_manifest
from .http_client import HttpClient

_PENDING = {}
_P_LOCK = threading.Lock()
_LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")

KEYWORD_PATH_RE = re.compile(
    r"""["'`](\/[a-zA-Z0-9_\-./]*(?:check[_-]?in|checkin|signin|sign[_-]?in|\/sign|clockin|clock-in|attend|mission|daily|reward|credit|point)[a-zA-Z0-9_\-./]*)["'`]""",
    re.I,
)
SIGN_WORDS = ("签到", "已签", "积分", "打卡", "领取", "sign", "checkin", "check_in", "checked_in", "credit", "point", "reward")
COMMON_CANDIDATES = [
    "/api/sign", "/api/checkin", "/api/user/sign", "/api/user/checkin",
    "/api/mission/daily", "/api/credits/sign", "/user/sign", "/sign",
    "/api/signin", "/api/doSign",
]
# 写操作路径：不再发送 GET 探测（部分站点 GET 签到接口本身就是签到动作，会被视为扫描器）
WRITE_PATH_RE = re.compile(
    r"(claim|checkin|check_in|signin|sign[_-]?in|dosign|/sign(?:$|[/?])|clockin|clock-in|attend|redeem|receive|draw)",
    re.I,
)
MAX_CANDIDATES = 10
MAX_WRITE_CANDIDATES = 4
STATIC_SUFFIX = (".js", ".css", ".png", ".jpg", ".svg", ".woff", ".woff2", ".gif", ".ico", ".map", ".json")
_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


def normalize_url(raw: str) -> str:
    u = (raw or "").strip()
    if not u:
        raise ValueError("请粘贴一个网站网址")
    if not u.startswith(("http://", "https://")):
        u = "https://" + u
    p = urllib.parse.urlparse(u)
    if not p.hostname:
        raise ValueError("网址格式不正确，没有识别到域名")
    return u


def domain_match(host_key: str, target_host: str) -> bool:
    hk = (host_key or "").lower().lstrip(".")
    th = (target_host or "").lower()
    return hk == th or th.endswith("." + hk) or hk.endswith("." + th)


def slugify(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "_", str(text).strip()).strip("_").lower()
    if not s or not s[0].isalnum():
        s = "site_" + s
    return s[:48] or "site"


def _browser_profiles():
    local = os.environ.get("LOCALAPPDATA") or ""
    bases = [("Edge", os.path.join(local, "Microsoft", "Edge", "User Data")),
             ("Chrome", os.path.join(local, "Google", "Chrome", "User Data"))]
    out = []
    for bname, udata in bases:
        if not os.path.isdir(udata):
            continue
        ls = os.path.join(udata, "Local State")
        profs = []
        for entry in os.listdir(udata):
            if entry == "Default" or entry.startswith("Profile "):
                cp = os.path.join(udata, entry, "Network", "Cookies")
                if not os.path.isfile(cp):
                    cp = os.path.join(udata, entry, "Cookies")
                if os.path.isfile(cp):
                    profs.append((os.path.getmtime(cp), cp))
        profs.sort(reverse=True)
        for _, cp in profs:
            out.append((bname, cp, ls))
    return out


def extract_browser_cookies(url: str) -> dict:
    """从本机 Edge / Chrome 提取目标域名 Cookie（v10 解密；v20 自动跳过）。"""
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    candidates = _browser_profiles()
    override = os.environ.get("SIGNPILOT_COOKIE_DB")
    if override:
        cur = os.path.dirname(os.path.abspath(override))
        ls = os.path.join(cur, "Local State")
        for _ in range(4):
            if os.path.isfile(ls):
                break
            cur = os.path.dirname(cur)
            ls = os.path.join(cur, "Local State")
        candidates = [("custom", override, ls)] + candidates
    merged = {}
    used_browser = ""
    v20_skipped = 0
    for bname, cp, ls in candidates:
        if not os.path.isfile(ls) or not os.path.isfile(cp):
            continue
        try:
            key = read_chromium_key(os.path.dirname(os.path.abspath(ls)))
        except Exception:
            continue
        tmpdir = tempfile.mkdtemp(prefix="sp_ck_")
        try:
            tmp_db = os.path.join(tmpdir, "Cookies")
            shutil.copyfile(cp, tmp_db)
            for ext in ("-wal", "-shm"):
                if os.path.isfile(cp + ext):
                    try:
                        shutil.copyfile(cp + ext, tmp_db + ext)
                    except Exception:
                        pass
            uri = "file:" + urllib.parse.quote(tmp_db.replace("\\", "/")) + "?mode=ro"
            conn = sqlite3.connect(uri, uri=True, timeout=3)
            try:
                rows = conn.execute("SELECT host_key, name, value, encrypted_value FROM cookies").fetchall()
            finally:
                conn.close()
            for hk, name, val, enc in rows:
                if not domain_match(hk, host) or not name:
                    continue
                plain = ""
                if val:
                    plain = val
                elif enc and enc[:3] == b"v10":
                    try:
                        plain = chromium_v10_decrypt(enc, key).decode("utf-8", "replace")
                    except Exception:
                        continue
                elif enc and enc[:3] == b"v20":
                    v20_skipped += 1
                    continue
                if plain and len(plain) < 8192:
                    merged.setdefault(name, plain)
            if merged and not used_browser:
                used_browser = bname
        except Exception:
            continue
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
    cookie_header = "; ".join(f"{k}={v}" for k, v in merged.items())
    return {"cookie": cookie_header, "count": len(merged), "names": sorted(merged.keys())[:20],
            "browser": used_browser, "v20_skipped": v20_skipped}


def _find_amount_field(obj, prefix="") -> str:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k).lower() in ("amount", "credit", "credits", "points", "point", "score", "gold", "coin"):
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    return f"{prefix}{k}" if prefix else str(k)
        for k, v in obj.items():
            if isinstance(v, (dict, list)):
                sub = _find_amount_field(v, f"{prefix}{k}.")
                if sub:
                    return sub
    elif isinstance(obj, list) and obj:
        return _find_amount_field(obj[0], f"{prefix}0.")
    return ""


def _build_manifest(site_name, origin, path, method, obj, host, slug, ref_url):
    cookie_key = f"{slug}.cookie"
    headers = {"Cookie": "{{vault.%s}}" % cookie_key, "User-Agent": "SignPilot/2.0", "Referer": ref_url}
    req = {"method": method, "url": origin + path, "headers": headers}
    if method == "POST":
        req["json"] = {}
    assertion = {
        "success": {"http_in": [200]},
        "already_text": ["已签到", "已经签", "已打卡", "已领取", "今日已", "already"],
        "auth_expired": {"http_in": [401, 403]},
    }
    if isinstance(obj, dict) and isinstance(obj.get("code"), int) and not isinstance(obj.get("code"), bool):
        assertion["success"] = {"http_in": [200], "field": "code", "equals": 0, "strict": True}
    manifest = {
        "schema": "signpilot.capability/v1",
        "id": slug,
        "name": site_name,
        "description": f"由网址 {origin} 自动检测生成 · 接口 {path}（请复核断言与副作用）",
        "category": "积分",
        "trust": "local",
        "version": "1.0.0",
        "runtime": "http",
        "risk": "low",
        "enabled": True,
        "needs_review": True,
        "permissions": {
            "network": {"hosts": [host], "methods": sorted({method, "GET"}), "allow_local": host in _LOCAL_HOSTS},
            "secrets": [cookie_key],
            "side_effects": ["claim"],
        },
        "request": req,
        "assert": assertion,
        "message_field": "msg",
    }
    amount_field = _find_amount_field(obj) if isinstance(obj, (dict, list)) else ""
    if amount_field:
        manifest["amount"] = {"field": amount_field, "kind": "estimated"}
    bool_key = ""
    if isinstance(obj, dict):
        for k in ("checked_in", "signed", "is_sign", "checked", "today_checked_in"):
            if isinstance(obj.get(k), bool):
                bool_key = k
                break
    if bool_key and method == "GET":
        manifest["status_request"] = {
            "method": "GET", "url": origin + path, "headers": dict(headers),
            "claimed": {"field": bool_key, "equals": True, "strict": True},
            "ready": {"field": bool_key, "equals": False, "strict": True},
        }
    return manifest


def _mask_sample(text: str, cookie: str) -> str:
    out = (text or "")[:300]
    for part in (cookie or "").split("; "):
        if "=" in part:
            val = part.split("=", 1)[1]
            if len(val) >= 4:
                out = out.replace(val, "***")
    return out


def detect_signin(runtime, raw_url: str, name_hint: str = "", cookie_override: str = None,
                  browser_label: str = "") -> dict:
    """检测指定 URL 的签到接口；cookie_override 非空时直接使用给定 Cookie（来自登录小窗口）。"""
    url = normalize_url(raw_url)
    p = urllib.parse.urlparse(url)
    origin = f"{p.scheme}://{p.netloc}"
    host = (p.hostname or "").lower()
    domain_main = host[4:] if host.startswith("www.") else host

    if cookie_override is not None:
        cookie = cookie_override
        ck_info = {"cookie": cookie, "count": len([x for x in cookie.split("; ") if "=" in x]),
                   "names": [], "browser": browser_label or "内置登录小窗口", "v20_skipped": 0}
    else:
        try:
            ck_info = extract_browser_cookies(url)
        except Exception:
            ck_info = {"cookie": "", "count": 0, "names": [], "browser": "", "v20_skipped": 0}
    cookie = ck_info["cookie"]
    http = HttpClient()
    base_headers = {"Cookie": cookie} if cookie else {}

    def fetch(target, headers=None, timeout=8):
        h = {"User-Agent": _UA, "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8"}
        h.update(base_headers)
        h.update(headers or {})
        try:
            r = http.request("GET", target, headers=h, timeout=timeout, allow_local=True)
            return r.status, r.text, r.data
        except HttpError:
            return 0, "", None

    status, html, _ = fetch(url, {"Accept": "text/html,application/xhtml+xml,*/*"}, timeout=10)
    if status == 0:
        return {"ok": False, "cookie_found": ck_info["count"] > 0,
                "message": "打不开这个网址，请检查网址是否正确、电脑网络是否能访问它。"}
    title_m = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
    page_title = re.sub(r"\s+", " ", title_m.group(1)).strip() if title_m else ""
    site_name = name_hint.strip() or (re.split(r"[-_|—–]", page_title)[0].strip() if page_title else "") or domain_main.split(".")[0].upper()

    script_srcs = []
    for m in re.finditer(r'<script[^>]+src=["\']([^"\']+)["\']', html, re.I):
        s = urllib.parse.urljoin(url, m.group(1))
        if urllib.parse.urlparse(s).netloc == p.netloc and s not in script_srcs:
            script_srcs.append(s)
    script_srcs = script_srcs[:6]

    found_paths = set()
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futs = [pool.submit(fetch, s, {"Referer": url}, 6) for s in script_srcs]
        for fut in concurrent.futures.as_completed(futs):
            try:
                _, js_text, _ = fut.result()
                for pm in KEYWORD_PATH_RE.finditer(js_text or ""):
                    cand = pm.group(1).strip()
                    if not cand.endswith(STATIC_SUFFIX) and len(cand) < 110 and "//" not in cand:
                        found_paths.add(cand)
            except Exception:
                pass

    found_sorted = sorted(found_paths)
    seg1 = (p.path.strip("/").split("/") or [""])[0]
    extra = list(COMMON_CANDIDATES)
    if seg1 and len(seg1) < 20:
        extra = [f"/{seg1}/sign", f"/{seg1}/checkin", f"/api/{seg1}/sign", f"/api/{seg1}/checkin"] + extra
    all_candidates = []
    for c in found_sorted + extra:
        if c not in all_candidates:
            all_candidates.append(c)
    # 写操作路径只保留少量 POST 候选（不发送 GET 探测）；其余名额留给可安全 GET 探测的路径
    write_list = [c for c in all_candidates if WRITE_PATH_RE.search(c)][:MAX_WRITE_CANDIDATES]
    read_list = [c for c in all_candidates if not WRITE_PATH_RE.search(c)][:MAX_CANDIDATES - len(write_list)]
    candidates = write_list + read_list

    html_fp = html[:2000]

    def probe(path):
        # 写操作路径不发送 GET 探测，只作为 POST 候选交给用户复核
        if WRITE_PATH_RE.search(path):
            score = 40 if path in found_paths else 25
            return {"path": path, "get_code": 0, "is_json": False, "score": score, "method": "POST",
                    "sample": "", "obj": None, "unprobed": True}
        full = origin + path
        code, txt, obj = fetch(full, {"Accept": "application/json, text/plain, */*", "Referer": url}, 6)
        info = {"path": path, "get_code": code, "is_json": obj is not None, "score": 0, "method": "GET",
                "sample": txt[:300], "obj": obj, "unprobed": False}
        search_text = txt
        if obj is not None:
            try:
                search_text = txt + " " + json.dumps(obj, ensure_ascii=False)
            except Exception:
                pass
        low = search_text.lower()
        has_word = any(w in low for w in SIGN_WORDS)
        if obj is not None and 200 <= code < 300:
            info["score"] += 45
            if has_word:
                info["score"] += 25
            # 明显是账户信息/余额接口（返回 points/balance 但没有签到字段）时降权，避免误判为签到接口
            if isinstance(obj, dict):
                keys_low = {str(k).lower() for k in obj.keys()}
                data_obj = obj.get("data") if isinstance(obj.get("data"), dict) else {}
                keys_low |= {str(k).lower() for k in data_obj.keys()}
                balance_like = bool(keys_low & {"points", "point", "balance", "credits", "score", "gold", "coin"})
                sign_like = bool(keys_low & {"checked_in", "signed", "is_sign", "checked", "today_checked_in", "checkin", "sign_in", "signed_today"})
                if balance_like and not sign_like:
                    info["score"] -= 40
        elif obj is not None and code in (401, 403):
            info["score"] += 10
        elif code == 405:
            info["score"] += 35
            info["method"] = "POST"
        elif code == 200 and "text/html" in txt[:200].lower() and txt[:2000] != html_fp and has_word:
            info["score"] += 8
        return info

    scored = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futs = [pool.submit(probe, path) for path in candidates]
        for fut in concurrent.futures.as_completed(futs):
            try:
                info = fut.result()
                if info["score"] >= 20:
                    scored.append(info)
            except Exception:
                pass
    order = {p: i for i, p in enumerate(candidates)}
    scored.sort(key=lambda x: (-x["score"], order.get(x["path"], 999)))
    top = scored[:3]

    options = []
    slug_base = slugify(domain_main.split(".")[0])
    for idx, info in enumerate(top):
        slug = slug_base if idx == 0 else f"{slug_base}_{idx + 1}"
        manifest = _build_manifest(site_name if idx == 0 else f"{site_name}（接口{idx + 1}）",
                                   origin, info["path"], info["method"], info["obj"], host, slug, url)
        errors = validate_manifest(manifest)
        if errors:
            continue
        yaml_text = yamlutil.dump_yaml(manifest)
        note = f"HTTP {info['get_code']} · 评分 {info['score']} · 方法 {info['method']}"
        if info.get("unprobed"):
            note = f"未发送探测（写操作候选）· 方法 POST"
        if info["method"] == "POST":
            note += "（写操作，保存后建议先 dry-run 再领取）"
        options.append({
            "index": idx, "path": info["path"], "method": info["method"], "score": info["score"],
            "note": note, "sample": _mask_sample(info["sample"], cookie),
            "yaml": yaml_text, "spec_id": slug, "manifest": manifest,
            "warnings": [
                "默认断言仅按 HTTP 200 判定成功，请补充业务码断言（assert.success.field/equals）",
                "未配置二次核验，金额只会记为估算值",
            ],
        })

    token = ""
    if options and cookie:
        import secrets as _sec
        token = _sec.token_urlsafe(18)
        now = time.time()
        with _P_LOCK:
            for k in [k for k, v in _PENDING.items() if v["exp"] < now]:
                _PENDING.pop(k, None)
            _PENDING[token] = {"cookie": cookie, "exp": now + 600}

    if ck_info["count"] and options:
        msg = f"已读取到 {ck_info['count']} 个该站 Cookie，找到 {len(options)} 个疑似签到接口。"
    elif options:
        msg = "找到了疑似接口，但没读到该站 Cookie：请先在本机浏览器登录该网站，或用「登录小窗口」再试一次。"
    elif ck_info["count"]:
        msg = "已拿到登录信息，但没自动找到明显的签到接口；建议展开手动 cURL 导入。"
    elif ck_info.get("v20_skipped"):
        msg = ("检测到该站 Cookie 使用了新版浏览器 v20 加密，无法从本机浏览器读取。"
               "请点击「登录小窗口」在该窗口内登录后自动抓取。")
    else:
        msg = "还没拿到这个网站的登录信息。点「登录小窗口」扫码登录后会自动继续检测。"
    return {
        "ok": True, "url": origin, "page_title": page_title, "site_name": site_name,
        "cookie_found": ck_info["count"] > 0, "cookie_count": ck_info["count"],
        "cookie_browser": ck_info["browser"], "cookie_names": ck_info["names"],
        "v20_skipped": ck_info["v20_skipped"], "session_token": token,
        "options": options, "message": msg,
    }


def save_detected(runtime, session_token: str, spec_id: str, yaml_text: str, custom_name: str = "") -> str:
    with _P_LOCK:
        sess = _PENDING.get(session_token)
        if not sess or sess["exp"] < time.time():
            raise ValueError("检测结果已过期（超过 10 分钟），请重新检测一次")
        cookie = sess["cookie"]
    if not cookie:
        raise ValueError("本次检测未读取到 Cookie，请改用登录小窗口或 cURL 导入")
    spec = yamlutil.load_yaml(yaml_text)
    errors = validate_manifest(spec)
    if errors:
        raise ValueError("候选 manifest 校验失败：" + "；".join(errors))
    if custom_name.strip():
        spec["name"] = custom_name.strip()
    secrets = spec.get("permissions", {}).get("secrets") or []
    vkey = secrets[0] if secrets else f"{spec.get('id', 'site')}.cookie"
    runtime.vault.set(vkey, cookie)
    saved = runtime.registry.save_user(spec)
    runtime.ledger.audit("user", "capability.add_url", saved.id if saved else spec_id, "ok", vkey)
    with _P_LOCK:
        _PENDING.pop(session_token, None)
    return saved.id if saved else spec_id
