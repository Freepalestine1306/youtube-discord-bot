#!/usr/bin/env python3
"""Draws the subscriber growth chart (PNG) for the weekly recap. Needs Pillow."""

import io
import math
from datetime import date

from PIL import Image, ImageDraw

from sub_gif import GOLD, WHITE, font, mix

W, H = 1280, 720
SOFT = (232, 247, 255)
GROUND = (10, 110, 178)   # deeper than the logo blue, so white text is easy to read


def nice_step(span):
    raw = max(span / 4, 1)
    power = 10 ** math.floor(math.log10(raw))
    return int(next(m * power for m in (1, 2, 5, 10) if m * power >= raw))


def render_chart(history):
    """history: {"2026-12-17": 152, ...}. Shows the latest 90 days. Needs 2+ days."""
    points = [(date.fromisoformat(d), n) for d, n in sorted(history.items())][-90:]
    first, last = points[0], points[-1]
    days = max((last[0] - first[0]).days, 1)
    low, high = min(n for _, n in points), max(n for _, n in points)
    step = nice_step(high - low)
    bottom, top = low // step * step, (high // step + 1) * step
    x0, x1, y0, y1 = 120, W - 185, 190, H - 90
    img = Image.new("RGB", (W, H), GROUND)
    d = ImageDraw.Draw(img)
    grid = mix(GROUND, WHITE, .22)

    def at(day, n):
        return x0 + (day - first[0]).days / days * (x1 - x0), y1 - (n - bottom) / (top - bottom) * (y1 - y0)

    gained = last[1] - first[1]
    d.text((50, 42), f"{gained:+,} subscribers since {first[0]:%b} {first[0].day}", font=font(56), fill=WHITE)
    d.text((50, 112), "Total YouPepsi subscribers, day by day", font=font(30), fill=SOFT)
    for n in range(bottom, top + 1, step):
        y = at(first[0], n)[1]
        d.line((x0, y, x1, y), fill=grid, width=2)
        d.text((x0 - 18, y), f"{n:,}", font=font(28), fill=SOFT, anchor="rm")
    ticks = min(days, 4)
    for i in range(ticks + 1):
        day = date.fromordinal(first[0].toordinal() + round(days * i / ticks))
        d.text((at(day, bottom)[0], y1 + 22), f"{day:%b} {day.day}", font=font(28), fill=SOFT, anchor="mt")
    line = [at(*p) for p in points]
    d.line(line, fill=WHITE, width=7, joint="curve")
    x, y = line[-1]
    d.ellipse((x - 17, y - 17, x + 17, y + 17), fill=GROUND)
    d.ellipse((x - 13, y - 13, x + 13, y + 13), fill=GOLD)
    d.text((x + 26, y), f"{last[1]:,}", font=font(50), fill=WHITE, anchor="lm")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
