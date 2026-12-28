"""零依赖 YAML 子集解析与序列化。

支持：嵌套 dict / list、单双引号字符串、行内 JSON 标量、块标量（| 与 >）、
注释、`---` 分隔符。布尔值只识别 true/false（避免 yes/no/on/off 的 Norway 问题）。
"""
import json
import re


def _strip_comment(line: str) -> str:
    in_s = in_d = False
    esc = False
    for i, ch in enumerate(line):
        if esc:
            esc = False
            continue
        if ch == "\\" and in_d:
            esc = True
            continue
        if ch == "'" and not in_d:
            in_s = not in_s
        elif ch == '"' and not in_s:
            in_d = not in_d
        elif ch == "#" and not in_s and not in_d and (i == 0 or line[i - 1] in " \t"):
            return line[:i].rstrip()
    return line.rstrip()


_BLOCK_RE = re.compile(r"^(\s*)([^:#][^:]*):\s*([|>])[-+]?\s*$")


def _preprocess_block_scalars(raw_lines):
    """把 `key: |` / `key: >` 块标量折叠成 JSON 字符串，保留块内的 # 与空行。"""
    out = []
    i = 0
    n = len(raw_lines)
    while i < n:
        line = raw_lines[i]
        m = _BLOCK_RE.match(line)
        if not m:
            out.append(line)
            i += 1
            continue
        indent = len(m.group(1))
        key = m.group(2).strip()
        style = m.group(3)
        i += 1
        block = []
        while i < n:
            nxt = raw_lines[i]
            if nxt.strip() == "":
                block.append("")
                i += 1
                continue
            cur_indent = len(nxt) - len(nxt.lstrip(" "))
            if cur_indent <= indent:
                break
            block.append(nxt)
            i += 1
        # 去掉尾部空行
        while block and block[-1] == "":
            block.pop()
        non_empty = [b for b in block if b.strip()]
        base_indent = min((len(b) - len(b.lstrip(" ")) for b in non_empty), default=0)
        lines = [b[base_indent:] if len(b) >= base_indent else "" for b in block]
        text = "\n".join(lines) if style == "|" else " ".join(x.strip() for x in lines)
        out.append(" " * indent + key + ": " + json.dumps(text, ensure_ascii=False))
    return out


def _split_flow(inner: str):
    """按顶层逗号切分流式集合内容，尊重引号与嵌套括号。"""
    parts, buf = [], []
    depth = 0
    in_s = in_d = esc = False
    for ch in inner:
        if esc:
            buf.append(ch)
            esc = False
            continue
        if ch == "\\" and in_d:
            buf.append(ch)
            esc = True
            continue
        if ch == "'" and not in_d:
            in_s = not in_s
        elif ch == '"' and not in_s:
            in_d = not in_d
        if not in_s and not in_d:
            if ch in "[{":
                depth += 1
            elif ch in "]}":
                depth -= 1
            elif ch == "," and depth == 0:
                parts.append("".join(buf).strip())
                buf = []
                continue
        buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return [p for p in parts if p != ""]


def _split_flow_kv(part: str):
    """切分流式 mapping 的 key: value（冒号后不要求空格）。"""
    in_s = in_d = esc = False
    depth = 0
    for i, ch in enumerate(part):
        if esc:
            esc = False
            continue
        if ch == "\\" and in_d:
            esc = True
            continue
        if ch == "'" and not in_d:
            in_s = not in_s
        elif ch == '"' and not in_s:
            in_d = not in_d
        if not in_s and not in_d:
            if ch in "[{":
                depth += 1
            elif ch in "]}":
                depth -= 1
            elif ch == ":" and depth == 0:
                return part[:i].strip(), part[i + 1:].strip()
    return None, None


def _parse_flow(s: str):
    """解析 YAML 流式集合：[a, b] / {k: v, k2: [1, 2]}（支持未加引号的标量）。"""
    s = s.strip()
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [_parse_flow_item(x) for x in _split_flow(inner)]
    if s.startswith("{") and s.endswith("}"):
        inner = s[1:-1].strip()
        if not inner:
            return {}
        out = {}
        for part in _split_flow(inner):
            k, v = _split_flow_kv(part)
            if k is None:
                continue
            key = _scalar(k, allow_flow=False)
            out[str(key)] = _parse_flow_item(v) if v != "" else None
        return out
    return _scalar(s, allow_flow=False)


def _parse_flow_item(s: str):
    s = s.strip()
    if s.startswith(("[", "{")) and s.endswith(("]", "}")):
        try:
            return _parse_flow(s)
        except Exception:
            return s
    return _scalar(s, allow_flow=False)


def _scalar(v: str, allow_flow: bool = True):
    v = v.strip()
    if v == "":
        return None
    if v.startswith('"') and v.endswith('"') and len(v) >= 2:
        try:
            return json.loads(v)
        except Exception:
            return v[1:-1]
    if v.startswith("'") and v.endswith("'") and len(v) >= 2:
        return v[1:-1].replace("''", "'")
    low = v.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low in ("null", "~"):
        return None
    if re.fullmatch(r"-?\d+", v):
        return int(v)
    if re.fullmatch(r"-?\d+\.\d+", v):
        return float(v)
    if allow_flow and v.startswith(("{", "[")):
        try:
            return json.loads(v)
        except Exception:
            pass
        if v.endswith(("}", "]")):
            try:
                return _parse_flow(v)
            except Exception:
                pass
    return v


def _split_kv(s: str):
    in_s = in_d = False
    esc = False
    for i, ch in enumerate(s):
        if esc:
            esc = False
            continue
        if ch == "\\" and in_d:
            esc = True
            continue
        if ch == "'" and not in_d:
            in_s = not in_s
        elif ch == '"' and not in_s:
            in_d = not in_d
        elif ch == ":" and not in_s and not in_d and (i + 1 == len(s) or s[i + 1] in " \t"):
            return s[:i].strip(), s[i + 1:].strip()
    return None, None


def parse_text(text: str):
    raw_lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    raw_lines = _preprocess_block_scalars(raw_lines)
    items = []
    for raw in raw_lines:
        stripped = _strip_comment(raw)
        if not stripped.strip() or stripped.strip() in ("---", "..."):
            continue
        indent = len(stripped) - len(stripped.lstrip(" "))
        items.append((indent, stripped.strip()))

    def parse_slice(sub):
        if not sub:
            return None
        return parse_block(sub, 0)[0]

    def take_children(sub, pos, ind):
        child = []
        while pos < len(sub) and sub[pos][0] > ind:
            child.append(sub[pos])
            pos += 1
        return child, pos

    def parse_list(sub, pos, ind):
        out = []
        while pos < len(sub) and sub[pos][0] == ind and (sub[pos][1].startswith("- ") or sub[pos][1] == "-"):
            s = sub[pos][1]
            item = s[2:].strip() if s.startswith("- ") else ""
            children, npos = take_children(sub, pos + 1, ind)
            if not item:
                out.append(parse_slice(children) if children else None)
            else:
                k, v = _split_kv(item)
                if k is not None:
                    synth = [(ind + 2, item)] + children
                    out.append(parse_dict(synth, 0, ind + 2)[0])
                else:
                    out.append(_scalar(item))
            pos = npos
        return out, pos

    def parse_dict(sub, pos, ind):
        out = {}
        while pos < len(sub):
            cur_ind, s = sub[pos]
            if cur_ind < ind:
                break
            if cur_ind > ind:
                pos += 1
                continue
            if s.startswith("- ") or s == "-":
                break
            k, v = _split_kv(s)
            if k is None:
                pos += 1
                continue
            children, npos = take_children(sub, pos + 1, ind)
            if v == "":
                out[k] = parse_slice(children) if children else {}
            else:
                out[k] = _scalar(v)
            pos = npos
        return out, pos

    def parse_block(sub, pos):
        ind = sub[pos][0]
        if sub[pos][1].startswith("- ") or sub[pos][1] == "-":
            return parse_list(sub, pos, ind)
        return parse_dict(sub, pos, ind)

    result = parse_slice(items)
    return result if result is not None else {}


def _fmt_scalar(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    s = str(v)
    if s == "" or re.search(r"[:#\n\r\[\]\{\},&*!|>'\"%@`]|^\s|\s$", s):
        return json.dumps(s, ensure_ascii=False)
    low = s.lower()
    if low in ("true", "false", "null", "~"):
        return json.dumps(s)
    if re.fullmatch(r"-?\d+(\.\d+)?", s):
        return json.dumps(s)
    return s


def dump_yaml(obj, indent: int = 0) -> str:
    pad = " " * indent
    lines = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, (dict, list)) and v:
                lines.append(f"{pad}{k}:")
                lines.append(dump_yaml(v, indent + 2).rstrip())
            elif isinstance(v, (dict, list)):
                lines.append(f"{pad}{k}: {'{}' if isinstance(v, dict) else '[]'}")
            else:
                lines.append(f"{pad}{k}: {_fmt_scalar(v)}")
    elif isinstance(obj, list):
        for item in obj:
            if isinstance(item, dict) and item:
                first = True
                for k, v in item.items():
                    prefix = f"{pad}- " if first else f"{pad}  "
                    if isinstance(v, (dict, list)) and v:
                        lines.append(f"{prefix}{k}:")
                        lines.append(dump_yaml(v, indent + 4).rstrip())
                    elif isinstance(v, (dict, list)):
                        lines.append(f"{prefix}{k}: {'{}' if isinstance(v, dict) else '[]'}")
                    else:
                        lines.append(f"{prefix}{k}: {_fmt_scalar(v)}")
                    first = False
            elif isinstance(item, (dict, list)):
                lines.append(f"{pad}- {'{}' if isinstance(item, dict) else '[]'}")
            else:
                lines.append(f"{pad}- {_fmt_scalar(item)}")
    return "\n".join(lines) + ("\n" if indent == 0 else "")


def load_yaml(text: str):
    """优先使用 PyYAML（若环境已安装），否则回退到内置解析器。"""
    try:
        import yaml  # type: ignore
    except Exception:
        yaml = None
    if yaml is not None:
        try:
            return yaml.safe_load(text)
        except Exception:
            pass
    return parse_text(text)
