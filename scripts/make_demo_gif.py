#!/usr/bin/env python3
"""从 docs/assets 的界面截图生成 README 顶部演示动图（docs/assets/demo.gif）。

用法：
    python scripts/make_demo_gif.py
依赖：Pillow（仅生成文档素材时需要，运行 SignPilot 本身不需要）。
"""
import os
from PIL import Image, ImageDraw, ImageFont, ImageOps

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "docs", "assets")

FRAMES = [
    ("dashboard.png", "① 双击 SignPilot.exe：简单模式 · 3 个核心数字 + 平台列表", 0.0),
    ("agents.png", "② 扫描本机：自动识别 AI 工具，只读查询今日状态", 0.45),
    ("dashboard-advanced.png", "③ 一键领取 → 自愈 → 账本哈希链（高级模式）", 0.0),
    ("settings.png", "④ 设置：定时 / 通知 / AI 配方助手 / 云端账本同步", 0.35),
]

W, H, BAR = 1000, 720, 54


def _font(size=20):
    for path in (r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\msyhbd.ttc",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def build():
    frames = []
    font = _font(20)
    for name, caption, center_y in FRAMES:
        path = os.path.join(ASSETS, name)
        img = Image.open(path).convert("RGB")
        resampling = getattr(Image, "Resampling", Image)
        resample = getattr(resampling, "LANCZOS", getattr(resampling, "BICUBIC", 1))
        img = ImageOps.fit(img, (W, H - BAR), method=resample, centering=(0.5, center_y))
        canvas = Image.new("RGB", (W, H), (245, 246, 246))
        canvas.paste(img, (0, 0))
        draw = ImageDraw.Draw(canvas)
        draw.rectangle([0, H - BAR, W, H], fill=(17, 23, 29))
        draw.rectangle([0, H - BAR, 6, H], fill=(16, 185, 129))
        draw.text((22, H - BAR + 15), caption, font=font, fill=(240, 244, 247))
        frames.append(canvas)
    out = os.path.join(ASSETS, "demo.gif")
    frames[0].save(
        out, save_all=True, append_images=frames[1:], duration=2400, loop=0,
        optimize=True, disposal=2,
    )
    print(f"Built: {out} ({os.path.getsize(out) / 1024:.0f} KB)")


if __name__ == "__main__":
    build()
