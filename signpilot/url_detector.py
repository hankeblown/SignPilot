"""URL 自动检测：读取本机浏览器指定域名 Cookie → 分析页面与 JS bundle → 发现签到接口 → 生成安全配方。

安全约束：
- 只读取目标域名下的 Cookie（严格后缀匹配，绝不误读无关网站），临时数据库副本用完即删。
- Cookie 明文仅保存在服务端内存暂存会话（10 分钟过期），API 响应与日志绝不返回明文 Cookie。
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
import urllib.error
import urllib.parse
import urllib.request

from .crypto import chromium_v10_decrypt, dpapi_unprotect, read_chromium_key
from .engine import dig, http_request
from .vault import redact

_LOCAL_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_PENDING = {}
_P_LOCK = threading.Lock()

KEYWORD_PATH_RE = re.compile(
    r"""["'`](\/[a-zA-Z0-9_\-./]*(?:check[_-]?in|checkin|signin|sign[_-]?in|\/sign|clockin|clock-in|attend|mission|daily|reward|credit|point)[a-zA-Z0-9_\-./]*)["'`]""",
    re.I,
)
STATIC_SUFFIX = (".js", ".css", ".png", ".jpg", ".svg", ".woff", ".woff2", ".gif", ".ico", ".map", ".json")
SIGN_WORDS = ("签到", "已签", "积分", "打卡", "领取", "sign", "checkin", "check_in", "checked_in", "credit", "point", "reward")
COMMON_CANDIDATES = [
    "/api/sign", "/api/checkin", "/api/check_in", "/api/user/sign", "/api/user/checkin",
    "/api/user/signin", "/api/user/check_in", "/api/v1/sign", "/api/v1/checkin", "/api/v1/user/sign",
    "/api/mission/daily", "/api/task/sign", "/api/activity/sign", "/api/attendance/sign",
    "/mission/daily", "/user/sign", "/user/checkin", "/sign", "/checkin", "/api/credits/sign",
    "/api/points/sign", "/api/daily/checkin", "/api/signin", "/api/doSign",
]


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


def _domain_match(host_key: str, target_host: str) -> bool:
    hk = (host_key or "").lower().lstrip(".")
    th = (target_host or "").lower()
    # 支持 .example.com 匹配 sub.example.com，同时排除 badexample.com
    return hk == th or th.endswith("." + hk) or hk.endswith("." + th)


def _browser_profile_candidates():
    local = os.environ.get("LOCALAPPDATA") or ""
    bases = [
        ("Edge", os.path.join(local, "Microsoft", "Edge", "User Data")),
        ("Chrome", os.path.join(local, "Google", "Chrome", "User Data")),
    ]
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
    """从本机 Edge / Chrome 提取目标域名 Cookie。返回明文 Cookie 字符串与元数据（调用方自行保密）。"""
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()
    local = os.environ.get("LOCALAPPDATA") or ""
    candidates = _browser_profile_candidates()

    # 兼容测试或便携浏览器指定路径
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
                if not _domain_match(hk, host) or not name:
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
                    # 新访问的 profile 优先（按最后使用覆盖旧的过期 Cookie）
                    merged.setdefault(name, plain)
            if merged and not used_browser:
                used_browser = bname
        except Exception:
            continue
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    cookie_header = "; ".join(f"{k}={v}" for k, v in merged.items())
    return {
        "cookie": cookie_header,
        "count": len(merged),
        "names": sorted(merged.keys())[:20],
        "browser": used_browser,
        "v20_skipped": v20_skipped,
    }


def _http(url, method="GET", headers=None, body=None, timeout=7):
    h = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
         "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8"}
    if headers:
        h.update(headers)
    spec = {"method": method, "url": url, "headers": h, "timeout": timeout}
    if body is not None:
        if isinstance(body, (dict, list)):
            spec["json"] = body
        else:
            spec["body"] = body
    opener = _LOCAL_OPENER if (urllib.parse.urlparse(url).hostname or "") in ("127.0.0.1", "localhost") else urllib.request
    req = urllib.request.Request(url, method=method,
                                 data=(json.dumps(body).encode() if isinstance(body, (dict, list)) else (body.encode() if isinstance(body, str) else None)),
                                 headers=h)
    try:
        with opener.open(req, timeout=timeout) as r:
            raw = r.read(1536 * 1024)
            ctype = (r.headers.get("Content-Type") or "").lower()
            return r.status, ctype, raw.decode("utf-8", "replace"), r.geturl()
    except urllib.error.HTTPError as e:
        raw = e.read(512 * 1024)
        ctype = (e.headers.get("Content-Type") or "") if e.headers else ""
        return e.code, ctype.lower(), raw.decode("utf-8", "replace"), url
    except Exception as exc:
        return 0, "", str(exc)[:160], url


def _find_key_path(obj, names, prefix="") -> str:
    if isinstance(obj, dict):
        for k in obj:
            if str(k).lower() in names and isinstance(obj[k], (int, float)) and not isinstance(obj[k], bool):
                return f"{prefix}{k}" if prefix else str(k)
        for k, v in obj.items():
            if isinstance(v, (dict, list)):
                sub = _find_key_path(v, names, (f"{prefix}{k}." if prefix else f"{k}."))
                if sub:
                    return sub
    elif isinstance(obj, list) and obj:
        sub = _find_key_path(obj[0], names, (f"{prefix}0." if prefix else "0."))
        if sub:
            return sub
    return ""


def _find_msg_path(obj) -> str:
    if isinstance(obj, dict):
        for k in ("msg", "message", "tip", "msgText"):
            if isinstance(obj.get(k), str) and obj[k]:
                return k
        for k, v in obj.items():
            if isinstance(v, dict):
                r = _find_msg_path(v)
                if r:
                    return f"{k}.{r}"
    return ""


def _is_json_text(text: str):
    t = (text or "").strip()
    if t.startswith("{") or t.startswith("["):
        try:
            return json.loads(t)
        except Exception:
            return None
    return None


def detect_signin_from_url(raw_url: str, name_hint: str = "", try_claim: bool = False,
                           cookie_override: str = None, browser_label: str = "") -> dict:
    """检测指定 URL 的签到接口；cookie_override 非 None 时直接使用给定 Cookie（来自登录小窗口捕获）。"""
    url = normalize_url(raw_url)
    p = urllib.parse.urlparse(url)
    origin = f"{p.scheme}://{p.netloc}"
    host = (p.hostname or "").lower()
    domain_main = host[4:] if host.startswith("www.") else host

    if cookie_override is not None:
        cookie = cookie_override
        ck_info = {"cookie": cookie, "count": len([x for x in cookie.split("; ") if "=" in x]),
                   "names": [], "browser": browser_label or "内置登录窗口", "v20_skipped": 0}
    else:
        try:
            ck_info = extract_browser_cookies(url)
        except Exception:
            ck_info = {"cookie": "", "count": 0, "names": [], "browser": "", "v20_skipped": 0}
    cookie = ck_info["cookie"]
    base_headers = {"Cookie": cookie} if cookie else {}

    # 1. 请求首页确认可达与标题
    st, ctype, html, final_url = _http(url, "GET", {**base_headers, "Accept": "text/html,application/xhtml+json,*/*"}, timeout=10)
    if st == 0:
        return {"ok": False, "cookie_found": ck_info["count"] > 0,
                "message": f"打不开这个网址（{html[:100]}）。请检查网址是否正确、电脑网络是否能访问它。"}

    title_m = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
    page_title = re.sub(r"\s+", " ", title_m.group(1)).strip() if title_m else ""
    site_name = name_hint.strip() or (re.split(r"[-_|—–]", page_title)[0].strip() if page_title else "") or domain_main.split(".")[0].upper()

    # 2. 并发抓取同源 JS bundle，提取接口路径字符串
    script_srcs = []
    for m in re.finditer(r'<script[^>]+src=["\']([^"\']+)["\']', html, re.I):
        s = urllib.parse.urljoin(final_url or url, m.group(1))
        if urllib.parse.urlparse(s).netloc == p.netloc and s not in script_srcs:
            script_srcs.append(s)
    script_srcs = script_srcs[:8]

    found_paths = set()
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futs = {pool.submit(_http, s, "GET", {**base_headers, "Referer": url}, None, 7): s for s in script_srcs}
        for f in concurrent.futures.as_completed(futs):
            try:
                _, _, js_text, _ = f.result()
                for pm in KEYWORD_PATH_RE.finditer(js_text or ""):
                    cand = pm.group(1).strip()
                    if not cand.endswith(STATIC_SUFFIX) and len(cand) < 110 and "//" not in cand:
                        found_paths.add(cand)
            except Exception:
                pass

    # 常见路径补充（带页面一级目录前缀的优先级靠后）
    candidates = []
    for c in sorted(found_paths):
        if c not in candidates:
            candidates.append(c)
    seg1 = (p.path.strip("/").split("/") or [""])[0]
    extra = list(COMMON_CANDIDATES)
    if seg1 and len(seg1) < 20:
        extra = [f"/{seg1}/sign", f"/{seg1}/checkin", f"/api/{seg1}/sign", f"/api/{seg1}/checkin"] + extra
    for c in extra:
        if c not in candidates:
            candidates.append(c)
    candidates = candidates[:42]

    # 3. 并发 GET 探测：严格排除 SPA 对所有未知路径返回 index.html 的假 200
    html_fingerprint = html[:2000]
    scored = {}  # path -> info dict

    def probe_get(path):
        full = origin + path
        code, ctp, txt, _ = _http(full, "GET", {**base_headers, "Accept": "application/json, text/plain, */*", "Referer": url}, None, 6)
        obj = _is_json_text(txt) if code in (200, 400, 401, 403, 409) else None
        info = {"path": path, "get_code": code, "is_json": obj is not None, "score": 0,
                "already": False, "ready": False, "obj": obj, "method": "GET", "sample": txt[:400]}
        low = txt.lower()
        has_word = any(w in low for w in SIGN_WORDS)
        if obj is not None:
            info["score"] += 45
            if has_word:
                info["score"] += 25
            s_all = json.dumps(obj, ensure_ascii=False)
            if any(k in s_all for k in ("已签到", "已经签", "已打卡", "已领取", "今日已")):
                info["already"] = True
            if code in (401, 403) or (isinstance(obj, dict) and obj.get("code") in (401, 403, -1)):
                info["score"] = max(0, info["score"] - 20)
        elif code == 405:
            info["score"] += 35  # 接口确实存在，只是需要 POST
            info["method"] = "POST"
        elif code == 200 and "text/html" in ctp and txt[:2000] != html_fingerprint and has_word:
            info["score"] += 8
        return info

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futs = {pool.submit(probe_get, path): path for path in candidates}
        for f in concurrent.futures.as_completed(futs):
            try:
                info = f.result()
                if info["score"] >= 20:
                    scored[info["path"]] = info
            except Exception:
                pass

    ranked = sorted(scored.values(), key=lambda x: -x["score"])
    # 限制最多验证前 3 个候选，避免乱发太多请求
    top = ranked[:3]

    options = []
    vault_values_local = {}
    slug_base = re.sub(r"[^a-zA-Z0-9]+", "_", domain_main.split(".")[0]).strip("_").lower() or "site"

    for idx, info in enumerate(top):
        path = info["path"]
        method = info["method"]
        obj = info["obj"]
        note = ""

        # 若明确 POST 端点或要求验证一次能否领取，则按用户意愿试领一次
        if try_claim or method == "POST":
            if method == "POST":
                c2, ct2, t2, _ = _http(origin + path, "POST", {**base_headers, "Content-Type": "application/json", "Accept": "application/json", "Referer": url},
                                       {}, timeout=8)
                o2 = _is_json_text(t2)
                if c2 not in (404, 405) and o2 is not None:
                    info["post_obj"] = o2
                    info["post_code"] = c2
                    info["post_text"] = t2
                    obj = o2
                    info["score"] += 15
                    note = "已发 POST 请求验证（返回：" + (str(o2.get("msg") or o2.get("message") or o2.get("code") or "")[:50] if isinstance(o2, dict) else t2[:40]) + "）"
                elif method == "GET":
                    method = "GET"
            elif info["is_json"]:
                # GET 接口先 POST 探测一次看看是否为标准签到动作
                if try_claim:
                    c2, _, t2, _ = _http(origin + path, "POST", {**base_headers, "Content-Type": "application/json", "Accept": "application/json", "Referer": url},
                                         {}, timeout=8)
                    o2 = _is_json_text(t2)
                    if o2 is not None and c2 in (200, 201, 202):
                        method = "POST"
                        info["post_obj"] = o2
                        info["post_code"] = c2
                        info["post_text"] = t2
                        obj = o2
                        note = "试领接口验证通过（POST 返回：" + str(o2.get("msg") or o2.get("message") or "正常")[:40] + "）"
                    else:
                        note = "该地址支持 GET 查询状态；如需执行领取可再试 POST"

        # 提取金额与提示语路径
        amount_field = _find_key_path(obj, ("amount", "credit", "credits", "points", "point", "score", "gold", "coin")) if isinstance(obj, (dict, list)) else ""
        msg_field = _find_msg_path(obj) if isinstance(obj, (dict, list)) else ""

        # 组装请求与纯查询状态配置
        req_spec = {"method": method, "url": origin + path,
                    "headers": {"Cookie": f"{{{{vault.{slug_base}.cookie}}}}",
                                "User-Agent": "Mozilla/5.0", "Referer": url}}
        if method == "POST":
            req_spec["json"] = {}

        status_spec = {}
        if info["method"] == "GET" and info.get("obj") is not None and (method != "POST" or True):
            # 若 GET 本身返回了状态 JSON，可直接作为只读状态查询
            status_spec = {"method": "GET", "url": origin + path,
                           "headers": {"Cookie": f"{{{{vault.{slug_base}.cookie}}}}", "Referer": url}}

        spec = {
            "id": f"{slug_base}_{abs(hash(path)) % 9999}" if idx else slug_base,
            "name": site_name if idx == 0 else f"{site_name}（接口{idx + 1}）",
            "version": "1.0",
            "description": f"由网址 {origin} 自动检测生成 · 接口 {path}",
            "category": "积分",
            "icon": (site_name[:1] or "S").upper(),
            "color": "#2563eb",
            "enabled": True,
            "vault_schema": [{"key": f"{slug_base}.cookie", "label": "登录 Cookie（已自动从浏览器填入）", "secret": True, "required": True}],
            "request": req_spec,
            "already_text": ["已签到", "已经签", "已打卡", "已领取", "今日已", "already"],
            "expect_json": {"http_in": [200, 201]},
            "points_value": None,
        }
        if msg_field:
            spec["message_field"] = msg_field
        if amount_field:
            spec["amount_field"] = amount_field
        if status_spec:
            spec["status_request"] = status_spec
            if isinstance(obj, dict):
                # 尝试从返回里推断已签到字段
                s_all = json.dumps(obj, ensure_ascii=False)
                if any(k in s_all for k in ("已签到", "已经签")):
                    spec["already_text"] = ["已签到", "已经签", "已打卡", "今日已"]
                spec["ready_text"] = ["未签", "可签到", "立即签到"]

        from .yamlutil import dump_yaml
        from .curl_import import check_secret_leak
        ytext = dump_yaml(spec)
        leaks = check_secret_leak(spec)

        # 脱敏样本展示：抹掉所有 cookie 字段值
        sample_obj = info.get("post_obj") or info.get("obj")
        sample_txt = json.dumps(sample_obj, ensure_ascii=False)[:260] if sample_obj is not None else (info.get("sample") or "")[:200]
        safe_cookie_vals = [v.split("=", 1)[1] for v in cookie.split("; ") if "=" in v and len(v.split("=", 1)[1]) >= 4]
        for sv in safe_cookie_vals:
            if sv:
                sample_txt = sample_txt.replace(sv, "***")

        options.append({
            "index": idx, "path": path, "method": method, "score": info["score"],
            "note": note or (f"探测返回 HTTP {info.get('post_code', info['get_code'])}，识别到签到相关数据"),
            "sample": sample_txt, "yaml": ytext, "spec_id": spec["id"], "leaks": leaks,
        })

    # 把提取到的 Cookie 暂存内存会话，不落明文响应
    token = ""
    if options and cookie:
        import secrets as _sec
        token = _sec.token_urlsafe(18)
        with _P_LOCK:
            # 顺带清理过期会话
            now = time.time()
            for k in list(_PENDING.keys()):
                if _PENDING[k]["exp"] < now:
                    _PENDING.pop(k, None)
            _PENDING[token] = {"cookie": cookie, "exp": now + 600,
                               "cookie_keys": [s["spec_id"] for s in options]}

    return {
        "ok": True,
        "url": origin, "page_title": page_title, "site_name": site_name,
        "cookie_found": ck_info["count"] > 0, "cookie_count": ck_info["count"],
        "cookie_browser": ck_info["browser"], "cookie_names": ck_info["names"],
        "v20_skipped": ck_info["v20_skipped"],
        "session_token": token,
        "options": options,
        "message": (f"已从 {ck_info['browser']} 读取到 {ck_info['count']} 个该站 Cookie，找到 {len(options)} 个疑似签到接口。"
                    if ck_info["count"] and options else
                    (f"已找到 {len(options)} 个接口，但没在浏览器里读到该站 Cookie（请先在本机 Edge/Chrome 登录该网站，或用手动粘贴方式）。" if options else
                     (f"已拿到登录信息，但没自动找到明显的签到接口（该站可能要求特定参数或加密签名）。建议点「登录小窗口再试一次」，或展开下方「粘贴一条网络请求」精准模式。" if ck_info["count"] else
                      f"还没拿到这个网站的登录信息。点下方「打开登录小窗口」，扫码登录后会自动帮你检测（现代浏览器 Cookie 加密强，直接读文件读不到属于正常）。"))),
    }


def save_detected_session(registry, vault, session_token: str, spec_id: str, yaml_text: str, custom_name: str = "") -> str:
    with _P_LOCK:
        sess = _PENDING.get(session_token)
        if not sess or sess["exp"] < time.time():
            raise ValueError("检测结果已过期（超过 10 分钟），请重新点一次「自动检测」")
        cookie = sess["cookie"]
    if not cookie:
        raise ValueError("本次检测未读取到浏览器 Cookie，请改用粘贴方式")
    spec = __import__("signpilot.yamlutil", fromlist=["load_yaml"]).load_yaml(yaml_text)
    # 找到该 spec 里引用的 vault key
    vs = spec.get("vault_schema") or []
    vkey = vs[0]["key"] if vs else f"{spec.get('id', 'site')}.cookie"
    if custom_name.strip():
        spec["name"] = custom_name.strip()
    vault.set(vkey, cookie)
    from .yamlutil import dump_yaml
    rid = registry.save_custom_yaml(dump_yaml(spec))
    with _P_LOCK:
        _PENDING.pop(session_token, None)
    return rid
