#!/usr/bin/env python3
"""SignPilot 命令行入口（适合 GitHub Actions 云端定时、Linux crontab、Windows 任务计划程序）。

示例：
  python cli.py --once --notify
  python cli.py --status --only workbuddy,trae_cn
  python cli.py --once --recipe-dir my_recipes
"""
import argparse
import json
import os
import re
import sys


def _inject_secrets_from_json():
    """支持 GitHub Actions 通过 SECRETS_JSON 一键注入全部仓库 Secrets，无需手工逐个映射 env。"""
    raw = os.environ.get("SECRETS_JSON")
    if not raw:
        return
    try:
        data = json.loads(raw)
    except Exception:
        return
    if not isinstance(data, dict):
        return
    for k, v in data.items():
        if not v or not isinstance(v, str):
            continue
        if k.startswith("SIGNPILOT_SECRET_"):
            os.environ.setdefault(k, v)
        else:
            env_name = "SIGNPILOT_SECRET_" + re.sub(r"[^A-Za-z0-9]", "_", k).upper()
            os.environ.setdefault(env_name, v)


_inject_secrets_from_json()

# 必须在 import signpilot 子模块前处理 --home（影响 DATA_DIR / VAULT_PATH 等常量）
if "--home" in sys.argv:
    idx = sys.argv.index("--home")
    if idx + 1 < len(sys.argv):
        os.environ["SIGNPILOT_HOME"] = os.path.abspath(sys.argv[idx + 1])

# Windows 控制台/CI 默认编码可能不是 UTF-8 且不含中文字符集，统一为 UTF-8 防打印中文时报 UnicodeEncodeError
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from signpilot import APP_NAME, VERSION  # noqa: E402
from signpilot.config import load_config, save_config  # noqa: E402
from signpilot.models import OK_STATUSES  # noqa: E402
from signpilot.notify import send_notification  # noqa: E402
from signpilot.registry import Registry  # noqa: E402
from signpilot.runner import Runner  # noqa: E402
from signpilot.storage import Storage  # noqa: E402
from signpilot.vault import Vault  # noqa: E402


def main(argv=None):
    p = argparse.ArgumentParser(prog="signpilot", description="SignPilot · 多平台签到与积分自动驾驶 CLI")
    p.add_argument("--once", action="store_true", help="立即执行领取并退出（云端模式推荐）")
    p.add_argument("--status", action="store_true", help="只查询状态不领取，不写入历史库")
    p.add_argument("--only", default="", help="只运行指定配方 ID，逗号分隔")
    p.add_argument("--recipe-dir", action="append", default=[], help="额外加载 YAML 配方目录（可多次指定）")
    p.add_argument("--home", default="", help="指定数据目录（默认仓库根目录或 SIGNPILOT_HOME）")
    p.add_argument("--notify", action="store_true", help="运行结束后发送推送通知")
    p.add_argument("--list", action="store_true", help="列出所有可用配方后退出")
    p.add_argument("--version", action="version", version=f"{APP_NAME} {VERSION}")
    args = p.parse_args(argv)

    cfg = load_config()
    if args.home:
        pass  # 已在上方注入环境变量
    reg = Registry()
    reg.scan()
    for d in args.recipe_dir:
        # 将额外目录中的 yaml 复制/加载进临时 public 目录逻辑等价于直接扫描
        if os.path.isdir(d):
            from signpilot.engine import YamlRecipe
            from signpilot.yamlutil import load_yaml
            for fn in os.listdir(d):
                if fn.endswith((".yaml", ".yml")):
                    r = YamlRecipe(load_yaml(open(os.path.join(d, fn), encoding="utf-8").read()), fn[:-5])
                    reg._items[r.recipe_id] = r

    if args.list:
        for it in reg.all():
            print(f"{it.recipe_id:<28} {it.name:<20} {it.category:<6} {it.source}")
        return 0

    vault = Vault()
    storage = Storage()
    mode = "status" if (args.status and not args.once) else "claim"
    ids = [x.strip() for x in args.only.split(",") if x.strip()] or None

    results_box = []

    def _notify(results):
        return send_notification(cfg, vault, results)

    runner = Runner(reg, vault, storage, load_config, notify_fn=_notify)
    import threading
    done = threading.Event()
    orig_emit = runner.emit

    def wrapped(ev):
        orig_emit(ev)
        if ev.get("type") == "batch_done":
            done.set()
    runner.emit = wrapped

    r = runner.run_async(ids=ids, mode=mode, auto_exit=False)
    if not r.get("ok"):
        print("启动失败：", r.get("message"), file=sys.stderr)
        return 2

    # 打印流式日志直到完成
    import queue
    last_seen = 0
    while not done.is_set() or True:
        try:
            ev = runner.events.get(timeout=0.5)
        except queue.Empty:
            if not runner.active and done.is_set():
                break
            continue
        if ev.get("type") == "log":
            lvl = {"error": "ERR", "warn": "WRN", "ok": "OK "}.get(ev.get("level"), "INF")
            print(f"[{ev.get('ts')}] {lvl} {ev.get('text')}", flush=True)
        elif ev.get("type") == "batch_done":
            break

    # 汇总最新结果
    for rid, rec in runner.recent.items():
        if not ids or rid in ids:
            results_box.append({"recipe_id": rid, "name": rec.get("name"), **rec})

    st = storage.get_stats(cfg.get("minutes_per_platform", 1.5))
    print("-" * 68)
    print(f"今日积分: +{st['today_amount']} | 累计去重积分: {st['total_amount']} | 连续打卡: {st['streak_days']} 天 | 已省 {st['minutes_saved']} 分钟")

    if args.notify or (os.environ.get("SIGNPILOT_NOTIFY", "").lower() in ("1", "true", "yes") and mode == "claim"):
        out = send_notification(cfg, vault, results_box, force=True)
        print("推送结果：", out)

    has_failed = any(x.get("status") == "FAILED" for x in results_box)
    return 1 if has_failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
