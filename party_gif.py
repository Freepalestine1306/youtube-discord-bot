#!/usr/bin/env python3
"""Draws the milestone party GIF: the big number bouncing in, with confetti. Needs Pillow."""

import io
import math
import random

from PIL import Image, ImageDraw

from sub_gif import BLUE, DEEP, GOLD, GOLD_DEEP, H, ICE, LIGHT, RING, W, WHITE, font, shadow_text, star

FRAMES = 48
COLORS = [WHITE, GOLD, ICE, DEEP, (255, 107, 129)]


def render_party(goal):
    rng = random.Random(goal)
    # every piece falls a whole number of screens, so the GIF loops without a jump
    bits = [(rng.random() * W, rng.random(), rng.choice([1, 1, 2]), rng.uniform(7, 13), rng.random() * math.tau,
             rng.choice([-2, -1, 1, 2]), rng.choice(COLORS)) for _ in range(75)]
    text = f"{goal:,}"
    frames = []
    for i in range(FRAMES):
        t = i / FRAMES
        img = Image.new("RGB", (W, H), BLUE)
        d = ImageDraw.Draw(img)
        d.ellipse((W / 2 - 300, H / 2 - 300, W / 2 + 300, H / 2 + 300), outline=RING, width=10)
        for k in range(16):  # slowly turning rays
            a = k * math.tau / 16 + t * math.tau / 16
            d.polygon([(W / 2, 170)] + [(W / 2 + 480 * math.cos(a + s), 170 + 480 * math.sin(a + s)) for s in (-0.07, 0.07)], fill=LIGHT)
        for x, y0, laps, size, turn, spin, color in bits:
            y = (y0 + t * laps) % 1 * (H + 40) - 20
            x2, a = x + 14 * math.sin(math.tau * t + turn), turn + spin * math.tau * t
            c, s = math.cos(a) * size, math.sin(a) * size
            d.polygon([(x2 + c, y + s), (x2 - s * .5, y + c * .5), (x2 - c, y - s), (x2 + s * .5, y - c * .5)], fill=color)
        pulse = 1 + 0.05 * math.sin(math.tau * t * 2)
        size = min(170, int(560 / max(len(text) * 0.56, 1))) * pulse
        shadow_text(d, (W / 2, 62), "YouPepsi hit", font(40), WHITE)
        shadow_text(d, (W / 2, 178), text, font(int(size)), GOLD, shadow=GOLD_DEEP, off=7)
        shadow_text(d, (W / 2, 296), "SUBSCRIBERS!", font(46), WHITE, off=4)
        for x, y, r in ((70, 90, 16), (570, 80, 12), (60, 270, 11), (585, 265, 16)):
            star(d, x, y, r * (1 + 0.35 * math.sin(math.tau * t * 2 + x)), WHITE)
        frames.append(img)
    palette = frames[0].quantize(colors=64, method=Image.Quantize.MEDIANCUT)
    out = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f in frames]
    buf = io.BytesIO()
    out[0].save(buf, format="GIF", save_all=True, append_images=out[1:], duration=60, loop=0, optimize=False)
    return buf.getvalue()
