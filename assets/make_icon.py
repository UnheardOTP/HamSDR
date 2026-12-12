"""Generates hamsdr.ico / hamsdr.png: a spectrum trace over a waterfall.   python assets/make_icon.py"""
import math
import os
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

S = 1024                                         # master size; drawn big, then downscaled
HERE = os.path.dirname(os.path.abspath(__file__))


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def waterfall_color(v):
    """0..1 -> the app's blue -> cyan -> yellow -> white waterfall palette."""
    stops = [(0.0, (6, 14, 60)), (0.35, (20, 70, 190)), (0.6, (40, 200, 230)), (0.82, (250, 220, 70)), (1.0, (255, 255, 255))]
    for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
        if v <= t1:
            return lerp(c0, c1, (v - t0) / (t1 - t0))
    return stops[-1][1]


def make():
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    # rounded-square background with a vertical gradient
    bg = Image.new("RGBA", (S, S))
    px = bg.load()
    for y in range(S):
        c = lerp((24, 34, 52), (8, 12, 22), y / S)
        for x in range(S):
            px[x, y] = c + (255,)
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle((16, 16, S - 16, S - 16), radius=210, fill=255)
    img.paste(bg, (0, 0), mask)

    left, right = 110, S - 110
    w = right - left
    split = 590                                  # y of the spectrum baseline / waterfall top
    xs = np.arange(left, right)
    t = (xs - left) / w

    def bump(c, wd, h):
        return h * np.exp(-0.5 * ((t - c) / wd) ** 2)

    # spectrum: noise floor + a big signal with skirts and two small ones
    rng = np.random.default_rng(7)
    noise = np.convolve(rng.normal(0, 1, len(xs) + 20), np.ones(9) / 9, "same")[10:10 + len(xs)]
    h = 42 + 16 * noise + bump(0.50, 0.014, 360) + bump(0.50, 0.08, 70) + bump(0.24, 0.009, 170) + bump(0.80, 0.008, 135)
    ys = split - h

    # waterfall below: rows of the same spectrum, fading as they scroll away
    top, bottom = split + 26, S - 105
    rows = 30
    wf = Image.new("RGBA", (w, bottom - top), (0, 0, 0, 0))
    wd = ImageDraw.Draw(wf)
    rh = (bottom - top) / rows
    for r in range(rows):
        k = 0.96 ** r
        base = 0.14 + 0.05 * rng.random(len(xs))
        sig = (1.1 * np.exp(-0.5 * ((t - 0.50) / 0.009) ** 2) + 0.8 * np.exp(-0.5 * ((t - 0.24) / 0.006) ** 2)
               + 0.75 * np.exp(-0.5 * ((t - 0.80) / 0.006) ** 2) + 0.18 * np.exp(-0.5 * ((t - 0.50) / 0.05) ** 2))
        v = np.clip((base + sig * (0.85 + 0.15 * rng.random()) ) * k, 0, 1)
        for x0 in range(0, len(xs), 4):
            val = float(v[x0:x0 + 4].mean())
            wd.rectangle((x0, int(r * rh), x0 + 4, int((r + 1) * rh) + 1), fill=waterfall_color(val) + (255,))
    wmask = Image.new("L", wf.size, 0)
    ImageDraw.Draw(wmask).rounded_rectangle((0, 0, wf.size[0], wf.size[1]), radius=28, fill=255)
    img.paste(wf, (left, top), wmask)

    # filled spectrum area
    layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    poly = [(left, split)] + [(int(x), int(y)) for x, y in zip(xs, ys)] + [(right, split)]
    ld.polygon(poly, fill=(40, 130, 210, 120))
    glow = layer.filter(ImageFilter.GaussianBlur(10))
    img.alpha_composite(glow)
    img.alpha_composite(layer)
    line = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(line).line([(int(x), int(y)) for x, y in zip(xs, ys)], fill=(110, 225, 255, 255), width=20, joint="curve")
    img.alpha_composite(line.filter(ImageFilter.GaussianBlur(9)))      # soft glow
    img.alpha_composite(line)

    # baseline
    ImageDraw.Draw(img).line((left, split + 8, right, split + 8), fill=(120, 140, 170, 200), width=5)
    return img


if __name__ == "__main__":
    big = make()
    big.resize((512, 512), Image.LANCZOS).save(os.path.join(HERE, "hamsdr.png"))
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    big.save(os.path.join(HERE, "hamsdr.ico"), sizes=[(s, s) for s in sizes])
    print("wrote hamsdr.png and hamsdr.ico")
