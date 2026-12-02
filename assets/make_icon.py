"""生成 ADB Screen Tool 品牌图标。

设计要点：
    · 「涛声依旧」品牌 —— 以「屏幕 + 声波」为主视觉，一眼可辨、16px 也不糊
    · 深蓝竖向渐变圆角底板（与软件顶栏 #1E2533 同一色系）+ 白色屏幕框
    · 屏幕内是镂空的声波柱阵列（5 根，中高两侧低），寓意「涛声」
    · ≥128px 的大尺寸额外内嵌作者署名「涛声依旧」，小尺寸只保留图形
    · 输出：
        assets/app.ico           多尺寸图标（exe / 窗口图标）
        assets/app-logo.png      256px 纯图形（软件标题栏、侧栏、关于页）
        assets/app-logo-full.png 256px 图形 + 署名（文档与展示用）
        assets/app-wordmark.png  横向组合标（README / 发布页）

用法：.venv/Scripts/python.exe assets/make_icon.py
"""

from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
FONT_CJK = "C:/Windows/Fonts/msyhbd.ttc"
FONT_CJK_REG = "C:/Windows/Fonts/msyh.ttc"

TOP = (46, 92, 230)       # 渐变顶色 #2E5CE6
BOT = (16, 38, 92)        # 渐变底色 #10265C
WHITE = (255, 255, 255, 255)


def _font(path, size):
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()


def _gradient(w, h):
    """竖向渐变图层。"""
    g = Image.new("RGB", (1, h))
    for y in range(h):
        t = y / max(1, h - 1)
        g.putpixel((0, y), tuple(int(TOP[i] + (BOT[i] - TOP[i]) * t) for i in range(3)))
    return g.resize((w, h), Image.BILINEAR).convert("RGBA")


def _render(size: int, with_text: bool = False, ss: int = 4) -> Image.Image:
    """渲染品牌图形。ss 为超采样倍数（抗锯齿）。"""
    S = size * ss
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))

    # 底板：圆角渐变
    pad = int(S * 0.025)
    radius = int(S * 0.225)
    bg_mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(bg_mask).rounded_rectangle(
        [pad, pad, S - pad, S - pad], radius=radius, fill=255)
    img.paste(_gradient(S, S), (0, 0), bg_mask)

    if with_text:
        sx0, sy0 = int(S * 0.215), int(S * 0.135)
        sx1, sy1 = int(S * 0.785), int(S * 0.520)
        text_y, fs = int(S * 0.600), int(S * 0.098)
    else:
        sx0, sy0 = int(S * 0.155), int(S * 0.195)
        sx1, sy1 = int(S * 0.845), int(S * 0.715)
        text_y = fs = 0

    # 屏幕框（白色实心）
    screen = Image.new("L", (S, S), 0)
    ImageDraw.Draw(screen).rounded_rectangle(
        [sx0, sy0, sx1, sy1], radius=int(S * 0.05), fill=255)

    # 声波柱：从屏幕形状中镂空
    bars = Image.new("L", (S, S), 0)
    bd = ImageDraw.Draw(bars)
    ratios = (0.24, 0.46, 0.68, 0.46, 0.24)
    span = sx1 - sx0
    bw = int(span * 0.105)
    gap = int(span * 0.058)
    total = len(ratios) * bw + (len(ratios) - 1) * gap
    x = (sx0 + sx1 - total) // 2
    cy = (sy0 + sy1) // 2
    for r in ratios:
        bh = int((sy1 - sy0) * r)
        bd.rounded_rectangle([x, cy - bh // 2, x + bw, cy + bh // 2],
                             radius=bw // 2, fill=255)
        x += bw + gap
    screen = ImageChops.subtract(screen, bars)
    img.paste(WHITE, (0, 0), screen)

    # 作者署名
    if with_text:
        d = ImageDraw.Draw(img)
        font = _font(FONT_CJK, fs)
        text = "涛声依旧"
        bbox = d.textbbox((0, 0), text, font=font)
        tw = bbox[2] - bbox[0]
        d.text(((S - tw) // 2 - bbox[0], text_y - bbox[1]),
               text, font=font, fill=(255, 255, 255, 238))

    return img.resize((size, size), Image.LANCZOS)


def _wordmark(height: int = 128) -> Image.Image:
    """横向组合标：图形 + 名称 + 副标题。"""
    mark = _render(height, with_text=False)
    f1 = _font(FONT_CJK, int(height * 0.26))
    f2 = _font(FONT_CJK_REG, int(height * 0.16))
    W = mark.width + int(height * 3.0)
    canvas = Image.new("RGBA", (W, height), (0, 0, 0, 0))
    canvas.paste(mark, (0, 0), mark)
    d = ImageDraw.Draw(canvas)
    x = mark.width + int(height * 0.26)
    d.text((x, int(height * 0.20)), "ADB Screen Tool", font=f1, fill=(30, 37, 51, 255))
    d.text((x + 2, int(height * 0.56)), "涛声依旧 · 开源版", font=f2,
           fill=(107, 114, 128, 255))
    return canvas


def main():
    # 多尺寸 ico：小尺寸纯图形，大尺寸带署名
    sizes = [(16, False), (24, False), (32, False), (48, False),
             (64, False), (128, True), (256, True)]
    frames = [_render(s, with_text=t) for s, t in sizes]
    ico = ROOT / "app.ico"
    frames[-1].save(ico, format="ICO",
                    sizes=[(s, s) for s, _ in sizes],
                    append_images=frames[:-1])
    print(f"[OK] {ico}  （{len(sizes)} 个尺寸）")

    p = ROOT / "app-logo.png"
    _render(256, with_text=False).save(p)
    print(f"[OK] {p}  256×256 纯图形")

    p = ROOT / "app-logo-full.png"
    _render(256, with_text=True).save(p)
    print(f"[OK] {p}  256×256 含署名")

    p = ROOT / "app-wordmark.png"
    _wordmark(128).save(p)
    print(f"[OK] {p}  横向组合标")


if __name__ == "__main__":
    main()
