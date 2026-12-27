"""极简 YAML 读写：优先 PyYAML，缺失时使用内置递归解析器；写出使用内置序列化器。"""
import json
import re


def load_yaml(text: str):
    try:
        import yaml  # type: ignore
    except ImportError:
        yaml = None
    if yaml is not None:
        return yaml.safe_load(text)
    return parse_text(text)


def _strip_comment(s: str) -> str:
    in_s = in_d = False
    for i, ch in enumerate(s):
        if ch == "'" and not in_d:
            in_s = not in_s
        elif ch == '"' and not in_s:
            in_d = not in_d
        elif ch == "#" and not in_s and not in_d and (i == 0 or s[i - 1] in " \t"):
            return s[:i].rstrip()
    return s.rstrip()


def _scalar(v: str):
    v = v.strip()
    if v == "":
        return None
    if v.startswith('"') and v.endswith('"'):
        try:
            return json.loads(v)
        except Exception:
            return v[1:-1]
    if v.startswith("'") and v.endswith("'"):
        return v[1:-1]
    low = v.lower()
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if low in ("null", "~", "none"):
        return None
    if re.fullmatch(r"-?\d+", v):
        return int(v)
    if re.fullmatch(r"-?\d+\.\d+", v):
        return float(v)
    if v.startswith("{") or v.startswith("["):
        try:
            return json.loads(v)
        except Exception:
            pass
    return v


def _split_kv(s: str):
    in_s = in_d = False
    for i, ch in enumerate(s):
        if ch == "'" and not in_d:
            in_s = not in_s
        elif ch == '"' and not in_s:
            in_d = not in_d
        elif ch == ":" and not in_s and not in_d and (i + 1 == len(s) or s[i + 1] in " \t"):
            return s[:i].strip(), s[i + 1:].strip()
    return None, None


def parse_text(text: str):
    lines = []
    raw = text.splitlines()
    i = 0
    while i < len(raw):
        s = _strip_comment(raw[i])
        i += 1
        if not s.strip() or s.strip() == "---":
            continue
        ind = len(s) - len(s.lstrip(" "))
        content = s.strip()
        # 块标量 | 原样收集
        lines.append((ind, content))
    # 预处理块标量（合并多行为伪字符串）
    merged = []
    j = 0
    raw2 = text.splitlines()
    # 直接用上面的 content 列表处理普通块；块标量在上面已保留行，这里按缩进合并
    while j < len(lines):
        ind, content = lines[j]
        if content.endswith(": |") or content.endswith(": >"):
            key = content[:-2].strip()
            buf = []
            j += 1
            while j < len(lines) and lines[j][0] > ind:
                buf.append(lines[j][1])
                j += 1
            sep = "\n" if content.endswith(": |") else " "
            merged.append((ind, f"{key}: {json.dumps(sep.join(buf), ensure_ascii=False)}"))
        else:
            merged.append((ind, content))
            j += 1

    def parse_slice(sub):
        if not sub:
            return None
        out, pos = parse_block(sub, 0)
        return out

    def parse_block(sub, pos):
        if pos >= len(sub):
            return None, pos
        ind = sub[pos][0]
        if sub[pos][1].startswith("- ") or sub[pos][1] == "-":
            return parse_list(sub, pos, ind)
        return parse_dict(sub, pos, ind)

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
            if v in ("|", ">"):
                sep = "\n" if v == "|" else " "
                out[k] = sep.join(c[1] for c in children)
            elif v == "":
                out[k] = parse_slice(children) if children else {}
            else:
                out[k] = _scalar(v)
            pos = npos
        return out, pos

    result = parse_slice(merged)
    return result if result is not None else {}


def _fmt_scalar(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    s = str(v)
    if s == "" or re.search(r"[:#\n\r\[\]\{\},&*!|>'\"%@`]|^\s|\s$", s):
        return json.dumps(s, ensure_ascii=False)
    if s.lower() in ("true", "false", "null", "~", "none", "yes", "no", "on", "off"):
        return json.dumps(s)
    if re.fullmatch(r"-?\d+(\.\d+)?", s):
        return json.dumps(s)
    return s


def dump_yaml(obj, indent=0) -> str:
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
