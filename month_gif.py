#!/usr/bin/env python3
"""Draws the monthly growth report: one GIF that moves through up to four scenes
(numbers, subscriber line, videos per month, best video). Needs Pillow.

    render_month(data)   # data is made by month_data() in fan_bot.py
"""

import io
import math
import random
import re
import urllib.request
from datetime import date

from PIL import Image, ImageDraw

from sub_chart import GROUND, SOFT, nice_step
from sub_gif import BLUE, DEEP, GOLD, GOLD_DEEP, ICE, LIGHT, WHITE, bell, ease_out_back, font, mix, shadow_text, star

W, H = 1600, 900                    # drawn at double size, then halved for smooth edges
PANEL = (60, 150, 1540, 850)
TILE = mix(GROUND, WHITE, .13)
GRID = mix(GROUND, WHITE, .22)
WIPE, REVEAL, HOLD = 6, 20, 26      # frames per scene
FAST, SLOW = 70, 130                # milliseconds per frame while moving / while holding
CONFETTI = [WHITE, GOLD, ICE, DEEP, (255, 107, 129)]


def smooth(p):
    p = min(max(p, 0), 1)
    return 1 - (1 - p) ** 3


def fit(d, text, size, width):
    while size > 30 and d.textlength(text, font=font(size)) > width:
        size -= 4
    return font(size)


def printable(text):
    """Leaves out hashtags, emojis and letters the font can't draw."""
    plain = re.sub(r"[^\x20-\x7e\u00a1-\u024f\u2018-\u201d\u2026]", "", text)
    return " ".join(re.sub(r"#\w+", "", plain).split()) or " ".join(plain.split())


# ---------------------------------------------------------------- decorations

def controller(d, x, y, s, body=WHITE, mark=DEEP):
    d.rounded_rectangle((x - s, y - .55 * s, x + s, y + .35 * s), radius=.45 * s, fill=body)
    for side in (-1, 1):
        d.ellipse((x + side * .72 * s - .36 * s, y - .25 * s, x + side * .72 * s + .36 * s, y + .75 * s), fill=body)
    d.rounded_rectangle((x - .72 * s, y - .19 * s, x - .24 * s, y - .03 * s), radius=.05 * s, fill=mark)
    d.rounded_rectangle((x - .56 * s, y - .35 * s, x - .40 * s, y + .13 * s), radius=.05 * s, fill=mark)
    for dx, dy in ((.33, -.11), (.63, -.11), (.48, -.27), (.48, .05)):
        d.ellipse((x + (dx - .08) * s, y + (dy - .08) * s, x + (dx + .08) * s, y + (dy + .08) * s), fill=mark)


def crown(d, x, y, s):
    d.polygon([(x - s, y), (x - s, y - s), (x - .45 * s, y - .5 * s), (x, y - 1.2 * s), (x + .45 * s, y - .5 * s),
               (x + s, y - s), (x + s, y)], fill=GOLD, outline=GOLD_DEEP)
    for dx, dy in ((-1, -1), (0, -1.2), (1, -1)):
        d.ellipse((x + dx * s - .16 * s, y + dy * s - .16 * s, x + dx * s + .16 * s, y + dy * s + .16 * s), fill=GOLD)


def trophy(d, x, y, s):
    for side in (-1, 1):
        d.arc((x + side * .55 * s - .38 * s, y - .85 * s, x + side * .55 * s + .38 * s, y - .1 * s), 0, 360, fill=GOLD_DEEP, width=int(.13 * s))
    d.polygon([(x - .6 * s, y - s), (x + .6 * s, y - s), (x + .42 * s, y - .1 * s), (x, y + .2 * s), (x - .42 * s, y - .1 * s)], fill=GOLD)
    d.rectangle((x - .1 * s, y + .1 * s, x + .1 * s, y + .55 * s), fill=GOLD_DEEP)
    d.rounded_rectangle((x - .45 * s, y + .5 * s, x + .45 * s, y + .75 * s), radius=.06 * s, fill=GOLD)
    star(d, x, y - .55 * s, .28 * s, WHITE)


def make_backdrop():
    img = Image.new("RGB", (W, H), BLUE)
    d = ImageDraw.Draw(img)
    for k in range(24):
        a = k * math.tau / 24 + .06
        d.polygon([(W / 2, 80)] + [(W / 2 + 2000 * math.cos(a + s), 80 + 2000 * math.sin(a + s)) for s in (-.055, .055)],
                  fill=mix(BLUE, LIGHT, .75))
    return img


def make_confetti(seed):
    rng = random.Random(seed)
    # whole laps and whole turns per loop, so the GIF starts over without a jump
    return [(rng.choice([rng.uniform(0, 58), rng.uniform(W - 58, W), rng.uniform(0, W)]), rng.random(), rng.choice([2, 3, 4]),
             rng.uniform(13, 24), rng.random() * math.tau, rng.choice([-6, -4, 4, 6]), rng.choice(CONFETTI)) for _ in range(80)]


def draw_frame_around(img, title, t, confetti):
    d = ImageDraw.Draw(img)
    for x, y0, laps, size, turn, spin, color in confetti:
        y = (y0 + t * laps) % 1 * (H + 80) - 40
        a = turn + spin * math.tau * t
        c, s = math.cos(a) * size, math.sin(a) * size
        d.polygon([(x + c, y + s), (x - s * .5, y + c * .5), (x - c, y - s), (x + s * .5, y - c * .5)], fill=color)
    d.rounded_rectangle((PANEL[0], PANEL[1] + 14, PANEL[2], PANEL[3] + 14), radius=60, fill=DEEP)
    d.rounded_rectangle(PANEL, radius=60, fill=GROUND, outline=WHITE, width=8)
    fnt = fit(d, title, 88, 1130)
    width = d.textlength(title, font=fnt)
    shadow_text(d, (W / 2, 76), title, fnt, WHITE, off=8)
    layer = Image.new("RGBA", (150, 150), (0, 0, 0, 0))
    bell(ImageDraw.Draw(layer), 75, 75, 96)
    layer = layer.rotate(14 * math.sin(math.tau * t * 14), resample=Image.Resampling.BICUBIC, center=(75, 28))
    img.paste(layer, (int(W / 2 - width / 2 - 165), 2), layer)
    controller(d, W / 2 + width / 2 + 92, 74 + 6 * math.sin(math.tau * t * 10), 58)
    for x, y, r in ((62, 152, 34), (1538, 160, 28), (70, 846, 26), (1532, 842, 36)):
        star(d, x, y, r * (1 + .3 * math.sin(math.tau * t * 12 + x)), GOLD)
    return d


# ---------------------------------------------------------------- scenes: p goes 0 -> 1 as each one appears

def scene_numbers(d, img, data, p, t):
    x0, gap, w = 100, 40, 440

    def tile(i, y0, y1, number, label, extra=None):
        q = (p * 1.7 - i * .12) / .7
        if q <= 0:
            return
        grow = ease_out_back(min(q * 1.6, 1))
        cx, cy = x0 + i % 3 * (w + gap) + w / 2, (y0 + y1) / 2
        hw, hh = w / 2 * grow, (y1 - y0) / 2 * grow
        d.rounded_rectangle((cx - hw, cy - hh, cx + hw, cy + hh), radius=36, fill=TILE)
        if grow < .8:
            return
        text = f"{round(number * smooth(q)):,}"
        ny = y0 + (88 if extra is not None else 96)
        d.text((cx, ny), text, font=fit(d, f"{number:,}", 124, w - 50), fill=GOLD if i > 2 else WHITE, anchor="mm")
        d.text((cx, ny + 84), label, font=font(46), fill=SOFT, anchor="mm")
        if extra:
            d.text((cx, ny + 138), extra, font=fit(d, extra, 42, w - 30), fill=GOLD, anchor="mm")

    for i, (number, label, extra) in enumerate(data["totals"]):
        tile(i, 184, 450, number, label, extra)
    d.text((W / 2, 508), data["got"], font=font(54), fill=WHITE, anchor="mm")
    for i, (number, label) in enumerate(data["got_numbers"]):
        tile(i + 3, 560, 808, number, label)


def scene_line(d, img, data, p, t):
    points = [(date.fromisoformat(k), n) for k, n in sorted(data["history"].items())][-366:]
    first, last = points[0], points[-1]
    days = max((last[0] - first[0]).days, 1)
    low, high = min(n for _, n in points), max(n for _, n in points)
    step = nice_step(high - low)
    bottom, top = low // step * step, (high // step + 1) * step
    x0, x1, y0, y1 = 240, 1270, 220, 745

    def at(day, n):
        return x0 + (day - first[0]).days / days * (x1 - x0), y1 - (n - bottom) / (top - bottom) * (y1 - y0)
    for n in range(bottom, top + 1, step):
        y = at(first[0], n)[1]
        d.line((x0, y, x1, y), fill=GRID, width=4)
        d.text((x0 - 28, y), f"{n:,}", font=font(46), fill=SOFT, anchor="rm")
    ticks = min(days, 3)
    for i in range(ticks + 1):
        day = date.fromordinal(first[0].toordinal() + round(days * i / ticks))
        d.text((at(day, bottom)[0], y1 + 34), f"{day:%b} {day.day}", font=font(46), fill=SOFT, anchor="mt")
    line = [at(*q) for q in points]
    end = x0 + (x1 - x0) * smooth(p)
    shown = [q for q in line if q[0] <= end]
    for a, b in zip(line, line[1:]):
        if a[0] <= end < b[0]:
            k = (end - a[0]) / (b[0] - a[0])
            shown.append((end, a[1] + (b[1] - a[1]) * k))
    if len(shown) > 1:
        d.polygon(shown + [(shown[-1][0], y1), (x0, y1)], fill=mix(GROUND, LIGHT, .3))
        d.line(shown, fill=WHITE, width=14, joint="curve")
    x, y = shown[-1]
    ring = 34 + 10 * math.sin(math.tau * t * 16)
    d.ellipse((x - ring, y - ring, x + ring, y + ring), outline=GOLD, width=5)
    d.ellipse((x - 24, y - 24, x + 24, y + 24), fill=GOLD, outline=WHITE, width=5)
    if p >= .97:
        text = f"{last[1]:,}"
        d.text((x + 58, y), text, font=fit(d, text, 96, 195), fill=WHITE, anchor="lm")


def scene_bars(d, img, data, p, t):
    bars = [(date.fromisoformat(m), n) for m, n in data["uploads"]]
    x0, x1, y0, y1 = 110, 1490, 330, 745
    high = max(n for _, n in bars) or 1
    best = max(range(len(bars)), key=lambda i: (bars[i][1], i))
    slot = (x1 - x0) / len(bars)
    half = min(slot * .34, 90)
    for i, (month, n) in enumerate(bars):
        q = max(0, min(1, p * 1.6 - i * .6 / len(bars)))
        x, y = x0 + slot * (i + .5), y1 - n / high * (y1 - y0) * ease_out_back(q)
        if n and y1 - y > 4:
            d.rounded_rectangle((x - half, y, x + half, y1), radius=min(18, (y1 - y) / 2), corners=(True, True, False, False),
                                fill=GOLD if i == len(bars) - 1 else WHITE)
        d.text((x, y - 14), str(round(n * q)), font=font(58), fill=WHITE, anchor="mb")
        d.text((x, y1 + 24), f"{month:%b}", font=font(44), fill=SOFT, anchor="mt")
        if i == best and n and q >= 1:
            crown(d, x, y - 82 - 5 * abs(math.sin(math.tau * t * 16)), 34)
    d.line((x0, y1, x1, y1), fill=mix(GROUND, WHITE, .45), width=6)


def scene_best(d, img, data, p, t):
    best = data["best"]
    slide = round((1 - ease_out_back(p * 1.4)) * 900)
    x, y, w, h = 110 - slide, 265, 760, 428
    d.rounded_rectangle((x - 14, y - 14, x + w + 14, y + h + 14), radius=34, fill=WHITE)
    if data.get("picture"):
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=24, fill=255)
        img.paste(data["picture"], (x, y), mask)
    else:
        d.rounded_rectangle((x, y, x + w, y + h), radius=24, fill=BLUE)
        controller(d, x + w / 2, y + h / 2, 170)
    trophy(d, x + 20, y + 8 + 6 * math.sin(math.tau * t * 10), 84)
    if p < .35:
        return
    q = (p - .35) / .65
    left, width, size = 930, 560, 62
    words, lines = (printable(best["title"]) or "This one!").split(), [""]
    for word in words:
        joined = f"{lines[-1]} {word}".strip()
        if d.textlength(joined, font=font(size)) <= width:
            lines[-1] = joined
        else:
            lines.append(word)
    lines = [ln for ln in lines if ln]
    if len(lines) > 3:
        lines = lines[:3]
        lines[2] += "…"
    for i, ln in enumerate(lines):
        d.text((left, 235 + i * 72), ln, font=fit(d, ln, size, width), fill=WHITE, anchor="lt")
    row = 235 + len(lines) * 72 + 80
    for i, (n, label) in enumerate(((best["views"], "views"), (best["likes"], "likes"), (best["comments"], "comments"))):
        text = f"{round(n * smooth(q)):,}"
        d.text((left, row + i * 104), text, font=font(92), fill=GOLD, anchor="lm")
        d.text((left + d.textlength(f"{n:,}", font=font(92)) + 24, row + i * 104 + 8), label, font=font(50), fill=SOFT, anchor="lm")


def fetch_picture(video_id):
    try:
        with urllib.request.urlopen(f"https://i.ytimg.com/vi/{video_id}/mqdefault.jpg", timeout=20) as r:
            return Image.open(io.BytesIO(r.read())).convert("RGB").resize((760, 428), Image.Resampling.LANCZOS)
    except Exception:  # noqa: BLE001 - the report still works without the picture
        return None


# ---------------------------------------------------------------- the GIF

def render_month(data):
    data = dict(data)
    name = data["month"]
    scenes = [(scene_numbers, f"YouPepsi in {name}")]
    if len(data["history"]) >= 2:
        days = sorted(data["history"])
        first, gained = date.fromisoformat(days[0]), data["history"][days[-1]] - data["history"][days[0]]
        scenes.append((scene_line, f"{gained:+,} subscribers since {first:%b} {first.day}"))
    if any(n for _, n in data["uploads"]):
        scenes.append((scene_bars, "Videos uploaded each month"))
    if data.get("best"):
        data.setdefault("picture", fetch_picture(data["best"]["id"]))
        scenes.append((scene_best, f"Best video of {name}"))

    per_scene = WIPE + REVEAL + HOLD
    plan = [(s, f) for s in range(len(scenes)) for f in range(per_scene)]
    plan = plan[WIPE + REVEAL:] + plan[:WIPE + REVEAL]   # start on the finished numbers: that is the still people see first
    base, confetti = make_backdrop(), make_confetti(name)

    def draw(s, p, t):
        img = base.copy()
        scene, title = scenes[s]
        scene(draw_frame_around(img, title, t, confetti), img, data, p, t)
        return img

    frames, times = [], []
    for i, (s, f) in enumerate(plan):
        t = i / len(plan)
        img = draw(s, max(0, min(1, (f - WIPE + 1) / REVEAL)), t)
        if f < WIPE and len(scenes) > 1:   # a slanted gold and white band wipes the old scene away
            old = draw(s - 1, 1, t)
            edge = (f + 1) / (WIPE + 1) * (W + 700) - 350
            mask = Image.new("L", (W, H), 0)
            ImageDraw.Draw(mask).polygon([(-900, 0), (edge + 200, 0), (edge - 200, H), (-900, H)], fill=255)
            img = Image.composite(img, old, mask)
            d = ImageDraw.Draw(img)
            for off, wide, color in ((0, 150, GOLD), (150, 60, WHITE)):
                d.polygon([(edge + 200 + off, 0), (edge + 200 + off + wide, 0), (edge - 200 + off + wide, H), (edge - 200 + off, H)], fill=color)
        frames.append(img.reduce(2))
        times.append(FAST if f < WIPE + REVEAL else SLOW)

    # one palette for every frame, so the colours don't flicker
    sheet = Image.new("RGB", (W // 2, H // 2 * len(scenes)))
    for s in range(len(scenes)):
        sheet.paste(draw(s, 1, 0).reduce(2), (0, H // 2 * s))
    palette = sheet.quantize(colors=224, method=Image.Quantize.MEDIANCUT)
    out = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f in frames]
    buf = io.BytesIO()
    out[0].save(buf, format="GIF", save_all=True, append_images=out[1:], duration=times, loop=0, optimize=True)
    return buf.getvalue()
