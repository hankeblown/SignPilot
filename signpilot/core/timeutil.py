"""能力时区工具：仅支持显式 UTC 偏移（如 +08:00），不引入 zoneinfo/tzdata，不手写 IANA 表。"""
import datetime as _dt
import re

OFFSET_RE = re.compile(r"^[+-](?:0\d|1[0-4]):[0-5]\d$")
DEFAULT_OFFSET = "+08:00"


def is_valid_offset(offset) -> bool:
    return isinstance(offset, str) and bool(OFFSET_RE.match(offset.strip()))


def parse_offset(offset) -> _dt.tzinfo:
    s = str(offset or "").strip()
    if not is_valid_offset(s):
        raise ValueError(f"无效的 utc_offset：{offset!r}（应为 +HH:MM 或 -HH:MM）")
    sign = 1 if s[0] == "+" else -1
    hh, mm = int(s[1:3]), int(s[4:6])
    return _dt.timezone(sign * _dt.timedelta(hours=hh, minutes=mm), s)


def resolve_offset(cap=None, settings=None) -> str:
    """能力 utc_offset 优先；否则取 settings.timezone_offset；非法/缺失回退 +08:00。"""
    raw = getattr(cap, "utc_offset", "") if cap is not None else ""
    if is_valid_offset(raw):
        return str(raw).strip()
    if settings is not None:
        try:
            val = settings.get("timezone_offset", DEFAULT_OFFSET)
        except Exception:
            val = DEFAULT_OFFSET
        if is_valid_offset(val):
            return str(val).strip()
    return DEFAULT_OFFSET


def now_in(offset, now=None) -> _dt.datetime:
    tz = parse_offset(offset if is_valid_offset(offset) else DEFAULT_OFFSET)
    base = now if now is not None else _dt.datetime.now(_dt.timezone.utc)
    if base.tzinfo is None:
        base = base.replace(tzinfo=_dt.timezone.utc)
    return base.astimezone(tz)


def today_in(offset, now=None) -> _dt.date:
    return now_in(offset, now).date()


def normalize_date(value, offset) -> str:
    """把 ISO 时间戳/日期归一化为能力偏移下的自然日 YYYY-MM-DD；无法解析返回空串。

    - 带时区时间戳（Z 或 ±HH:MM）换算到能力偏移后取日期；
    - 无时区时间/纯日期视为已经是能力本地时间（兼容旧账本与手工行）。
    """
    s = str(value or "").strip()
    if not s:
        return ""
    tz = parse_offset(offset if is_valid_offset(offset) else DEFAULT_OFFSET)
    if re.match(r"^\d{4}-\d{2}-\d{2}$", s):
        try:
            return _dt.date.fromisoformat(s).isoformat()
        except Exception:
            return ""
    t = s[:-1] + "+00:00" if s.endswith(("Z", "z")) else s
    try:
        dt = _dt.datetime.fromisoformat(t)
    except Exception:
        return ""
    if dt.tzinfo is None:
        return dt.date().isoformat()
    return dt.astimezone(tz).date().isoformat()


def normalize_ts(value, offset) -> str:
    """把时间戳统一为能力偏移下的 YYYY-MM-DD HH:MM:SS；无法解析返回原字符串。"""
    s = str(value or "").strip()
    if not s:
        return ""
    t = s[:-1] + "+00:00" if s.endswith(("Z", "z")) else s
    try:
        dt = _dt.datetime.fromisoformat(t)
    except Exception:
        return s
    if dt.tzinfo is not None:
        dt = dt.astimezone(parse_offset(offset if is_valid_offset(offset) else DEFAULT_OFFSET)).replace(tzinfo=None)
    return dt.strftime("%Y-%m-%d %H:%M:%S")
