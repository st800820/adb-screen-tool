"""生成 ADB Screen Tool 品牌图标。

设计要点：
    · 「涛声依旧」品牌 —— 以「屏幕 + 涛声波纹」为主视觉
    · 256/128 大尺寸内嵌作者署名，小尺寸只保留图形（保证 16px 仍可辨识）
    · 输出 assets/app.ico（多尺寸）与 assets/app-logo.png（256 原始图）

用法：.venv/Scripts/python.exe assets/make_icon.py
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
FONT_CJK = "C:/Windows/Fonts/msyhbd.ttc"
FONT_CJK_LIGHT = "C:/Windows/Fonts/msyh.ttc"


def _font(path, size):
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()


def draw_wave(d, x0, x1, y, amp, width, color, cycles=2.2, phase=0.0):
    """画一条正弦波纹（涛声）。用填充带状实现，边缘干净无接点瑕疵。"""
    import math
    steps = 200
    half = width / 2.0
    top_pts, bot_pts = [], []
    for i in range(steps + 1):
        t = i / steps
        px = x0 + (x1 - x0) * t
        py = y + amp * math.sin(2 * math.pi * (cycles * t + phase))
        # 两端渐隐，避免生硬的直角端点
        fade = min(1.0, t / 0.08, (1 - t) / 0.08)
        off = half * fade
        top_pts.append((px, py - off))
        bot_pts.append((px, py + off))
    d.polygon(top_pts + bot_pts[::-1], fill=color)


def make(size: int, with_text: bool) -> Image.Image:
    S = size
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # 底板：圆角深色方块
    pad = max(1, int(S * 0.03))
    d.rounded_rectangle([pad, pad, S - pad, S - pad],
                        radius=int(S * 0.20), fill=(24, 33, 48, 255))

    # 屏幕框
    m = int(S * 0.17)
    top = int(S * 0.22)
    d.rounded_rectangle([m, top, S - m, int(S * 0.66)],
                        radius=int(S * 0.06), fill=(37, 99, 235, 255))

    # 屏内波纹（涛声）：主波 + 下方错开的余波，避免两线相交形成杂形
    wave_color = (255, 255, 255, 235)
    draw_wave(d, m + int(S * 0.06), S - m - int(S * 0.06), int(S * 0.42),
              amp=S * 0.070, width=max(1, int(S * 0.034)), color=wave_color,
              cycles=1.6)
    draw_wave(d, m + int(S * 0.06), S - m - int(S * 0.06), int(S * 0.555),
              amp=S * 0.035, width=max(1, int(S * 0.026)),
              color=(147, 197, 253, 175), cycles=2.6, phase=0.30)

    # 底部连接座
    cx = S // 2
    d.rounded_rectangle([cx - int(S * 0.045), int(S * 0.68),
                         cx + int(S * 0.045), int(S * 0.76)],
                        radius=int(S * 0.02), fill=(148, 163, 184, 255))
    d.rounded_rectangle([cx - int(S * 0.15), int(S * 0.78),
                         cx + int(S * 0.15), int(S * 0.83)],
                        radius=int(S * 0.02), fill=(148, 163, 184, 255))

    if with_text:
        # 署名「涛声依旧」
        txt = "涛声依旧"
        fs = int(S * 0.095)
        f = _font(FONT_CJK, fs)
        bbox = d.textbbox((0, 0), txt, font=f)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        tx = (S - tw) / 2
        ty = int(S * 0.855) - bbox[1]
        d.text((tx, ty), txt, font=f, fill=(226, 232, 240, 255))

    return img


def main():
    sizes = [16, 24, 32, 48, 64, 128, 256]
    frames = []
    for s in sizes:
        frames.append(make(s, with_text=s >= 128))
    ico = ROOT / "app.ico"
    frames[-1].save(ico, format="ICO",
                    sizes=[(s, s) for s in sizes],
                    append_images=frames[:-1])
    frames[-1].save(ROOT / "app-logo.png")
    print(f"icon written: {ico}")


if __name__ == "__main__":
    main()
