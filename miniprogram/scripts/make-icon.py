# -*- coding: utf-8 -*-
"""生成小程序图标。

不依赖任何图片模型：用几何绘制 + 4 倍超采样抗锯齿，
保证颜色严格等于主题绿 #2e7d60，且缩小到 96px 仍然清晰。
运行：python scripts/make-icon.py
"""

import os
from PIL import Image, ImageDraw

S = 1024          # 输出尺寸
SS = 4            # 超采样倍数
W = S * SS

GREEN = (46, 125, 96, 255)      # #2e7d60 主题绿
WHITE = (255, 255, 255, 255)
AMBER = (255, 202, 77, 255)     # 机会点，暖黄

OUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'assets', 'logo')


def p(v):
    """逻辑坐标 → 超采样画布坐标"""
    return v * SS


def draw_ring(d, cx, cy, r, width, color):
    half = p(width) / 2
    d.ellipse([p(cx - r) - half, p(cy - r) - half, p(cx + r) + half, p(cy + r) + half],
              outline=color, width=int(round(p(width))))


def build(bg=GREEN, ink=(255, 255, 255, 255), sweep_alpha=62):
    # 背景层：满幅纯色（微信头像的圆角由系统裁剪，自己做圆角反而会被切）
    base = Image.new('RGBA', (W, W), bg)

    cx = cy = S / 2
    R_OUT, R_MID, R_IN = 300, 202, 104

    # 1) 扫描扇形：圆环内的浅色区域，覆盖 -66° ~ 0°（右上）
    sweep = Image.new('RGBA', (W, W), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sweep)
    sd.pieslice([p(cx - R_OUT), p(cy - R_OUT), p(cx + R_OUT), p(cy + R_OUT)],
                start=-66, end=0, fill=ink[:3] + (sweep_alpha,))
    base = Image.alpha_composite(base, sweep)

    d = ImageDraw.Draw(base)

    # 2) 三圈同心环，由外到内渐淡，形成层次
    draw_ring(d, cx, cy, R_OUT, 23, ink)
    draw_ring(d, cx, cy, R_MID, 16, ink[:3] + (int(ink[3] * 0.68),))
    draw_ring(d, cx, cy, R_IN, 12, ink[:3] + (int(ink[3] * 0.46),))

    # 3) 扫描前沿：0° 那条半径线，比扇形亮一档
    d.line([p(cx), p(cy), p(cx + R_OUT), p(cy)], fill=ink[:3] + (int(ink[3] * 0.62),),
           width=int(round(p(8))))

    # 4) 中心点
    r0 = 16
    d.ellipse([p(cx - r0), p(cy - r0), p(cx + r0), p(cy + r0)], fill=ink)

    # 5) 被扫到的机会点：落在外环带中段（约 -38°）
    import math
    ang = math.radians(-38)
    px = cx + R_OUT * math.cos(ang)
    py = cy + R_OUT * math.sin(ang)

    glow = Image.new('RGBA', (W, W), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gr = 60
    gd.ellipse([p(px - gr), p(py - gr), p(px + gr), p(py + gr)], fill=(255, 202, 77, 58))
    base = Image.alpha_composite(base, glow)

    d = ImageDraw.Draw(base)
    dr = 34
    d.ellipse([p(px - dr), p(py - dr), p(px + dr), p(py + dr)], fill=AMBER)

    return base


def main():
    os.makedirs(OUT_DIR, exist_ok=True)

    # 深绿底（推荐：微信列表里彩色头像更醒目）
    dark = build().resize((S, S), Image.LANCZOS)
    for size in (1024, 512, 192, 144):
        out = dark.resize((size, size), Image.LANCZOS)
        path = os.path.join(OUT_DIR, 'app-icon-%d.png' % size)
        out.save(path, optimize=True)
        print('wrote', path, out.size, os.path.getsize(path), 'bytes')

    # 浅底版（备用：白底绿图案）
    light = build(bg=(250, 252, 251, 255), ink=GREEN, sweep_alpha=46).resize((S, S), Image.LANCZOS)
    for size in (512, 144):
        out = light.resize((size, size), Image.LANCZOS)
        path = os.path.join(OUT_DIR, 'app-icon-light-%d.png' % size)
        out.save(path, optimize=True)
        print('wrote', path, out.size, os.path.getsize(path), 'bytes')


if __name__ == '__main__':
    main()
