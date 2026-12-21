#!/usr/bin/env python3
"""
Draws the "live sub count" GIF: your subscriber number rolling from the old
count to the new one like an odometer, in YouPepsi blue, then holding.

    from sub_gif import render_gif
    data = render_gif(old=153, new=154)   # bytes of a .gif

old=None draws the intro (every digit spins up from 0).
Needs Pillow. Font: Lilita One (assets/, SIL Open Font License).
"""

import io
import math
import os

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
FONT = os.path.join(HERE, "assets", "LilitaOne-Regular.ttf")

W, H = 640, 360
BLUE = (22, 170, 250)
DEEP = (10, 124, 196)
LIGHT = (67, 198, 253)
ICE = (200, 238, 255)
WHITE = (255, 255, 255)
GOLD = (255, 216, 74)
GOLD_DEEP = (201, 138, 0)

FPS = 20
ROLL_SECONDS = 1.35
STAGGER = 0.12          # intro: each digit starts a little later
HOLD_MS = 4000          # how long the final number stays before the GIF loops


def mix(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


RING = mix(BLUE, WHITE, 0.18)
TRACK = mix(BLUE, WHITE, 0.22)
TRACK_EDGE = mix(BLUE, WHITE, 0.55)


def font(size):
    return ImageFont.truetype(FONT, size)


def ease_out_back(t, c1=1.25):
    t = min(max(t, 0.0), 1.0)
    c3 = c1 + 1
    return 1 + c3 * (t - 1) ** 3 + c1 * (t - 1) ** 2


def next_goal(n):
    step = 25 if n < 100 else 50 if n < 1000 else 500 if n < 10000 else 5000 if n < 100000 else 50000
    return (n // step) * step + step


# ---------------------------------------------------------------- static parts

def star(d, cx, cy, r, color):
    k = r * 0.28
    d.polygon([(cx, cy - r), (cx + k, cy - k), (cx + r, cy), (cx + k, cy + k),
               (cx, cy + r), (cx - k, cy + k), (cx - r, cy), (cx - k, cy - k)], fill=color)


def bell(d, cx, cy, s):
    d.ellipse((cx - 0.30 * s, cy - 0.42 * s, cx + 0.30 * s, cy + 0.10 * s), fill=ICE)
    d.polygon([(cx - 0.30 * s, cy - 0.12 * s), (cx + 0.30 * s, cy - 0.12 * s),
               (cx + 0.46 * s, cy + 0.30 * s), (cx - 0.46 * s, cy + 0.30 * s)], fill=ICE)
    d.rounded_rectangle((cx - 0.50 * s, cy + 0.26 * s, cx + 0.50 * s, cy + 0.38 * s), radius=0.06 * s, fill=ICE)
    d.ellipse((cx - 0.10 * s, cy + 0.36 * s, cx + 0.10 * s, cy + 0.56 * s), fill=LIGHT)
    d.ellipse((cx - 0.06 * s, cy - 0.54 * s, cx + 0.06 * s, cy - 0.40 * s), fill=ICE)


def shadow_text(d, xy, text, fnt, color, shadow=DEEP, off=3, anchor="mm"):
    d.text((xy[0], xy[1] + off), text, font=fnt, fill=shadow, anchor=anchor)
    d.text(xy, text, font=fnt, fill=color, anchor=anchor)


def background():
    img = Image.new("RGB", (W, H), BLUE)
    d = ImageDraw.Draw(img)
    r = 300
    d.ellipse((W / 2 - r, H / 2 + 8 - r, W / 2 + r, H / 2 + 8 + r), outline=RING, width=10)
    star(d, 70, 70, 13, WHITE)
    star(d, 95, 290, 7, mix(BLUE, WHITE, 0.7))
    star(d, 575, 95, 8, mix(BLUE, WHITE, 0.8))
    star(d, 560, 280, 12, WHITE)
    # header: bell + YouPepsi
    f = font(34)
    name_w = d.textlength("YouPepsi", font=f)
    total = 34 + 10 + name_w
    x0 = (W - total) / 2
    bell(d, x0 + 17, 40, 34)
    shadow_text(d, (x0 + 44, 40), "YouPepsi", f, WHITE, anchor="lm")
    return img


# ---------------------------------------------------------------- the reels

class Layout:
    def __init__(self, text):
        self.text = text
        digits = len(text)
        commas = (digits - 1) // 3
        chars = digits + commas * 0.32
        self.size = int(min(132, 470 / max(chars, 2.4)))
        self.fnt = font(self.size)
        widest = max(self.fnt.getbbox(str(k))[2] - self.fnt.getbbox(str(k))[0] for k in range(10))
        self.slot_w = int(widest + self.size * 0.08)
        self.slot_h = int(self.size * 1.12)
        self.comma_w = int(self.size * 0.3)
        width = digits * self.slot_w + commas * self.comma_w
        self.x0 = (W - width) // 2
        self.y0 = 172 - self.slot_h // 2
        self.slots = []      # x of each digit slot
        self.commas = []     # x of each comma
        x = self.x0
        for i in range(digits):
            self.slots.append(x)
            x += self.slot_w
            left = digits - i - 1
            if left and left % 3 == 0:
                self.commas.append(x)
                x += self.comma_w
        self.right = x
        # fade at the top and bottom of each slot, like the web page
        fade = Image.new("L", (1, self.slot_h), 0)
        edge = self.slot_h * 0.16
        for y in range(self.slot_h):
            dist = min(y, self.slot_h - 1 - y)
            fade.putpixel((0, y), int(255 * max(0.0, 1 - dist / edge)))
        self.fade = fade.resize((self.slot_w, self.slot_h))
        self.fade_color = Image.new("RGB", (self.slot_w, self.slot_h), BLUE)


def draw_slot(img, lay, x, pos, min_digit=None):
    """Draw one reel at fractional position pos (pos=k shows digit k % 10)."""
    slot = Image.new("RGB", (lay.slot_w, lay.slot_h), BLUE)
    d = ImageDraw.Draw(slot)
    cx, cy = lay.slot_w / 2, lay.slot_h / 2
    base = math.floor(pos)
    for k in range(base - 1, base + 3):
        if min_digit is not None and k < min_digit:
            continue  # a brand-new leading digit rolls in from empty space
        y = cy + (k - pos) * lay.slot_h
        if -lay.slot_h < y - cy < lay.slot_h:
            off = max(2, int(lay.size * 0.055))
            d.text((cx, y + off), str(k % 10), font=lay.fnt, fill=DEEP, anchor="mm")
            d.text((cx, y), str(k % 10), font=lay.fnt, fill=WHITE, anchor="mm")
    slot = Image.composite(lay.fade_color, slot, lay.fade)
    img.paste(slot, (x, lay.y0))


def reel_plan(old, new):
    """Start and end reel positions for each digit of `new`, turning the right way."""
    text = str(new)
    if old is None:
        return [(0.0, float(int(c) if int(c) else 10), None) for c in text], True
    up = new >= old
    old_text = str(old).rjust(len(text), " ")[-len(text):] if len(str(old)) <= len(text) else str(old)[-len(text):]
    plan = []
    for o, c in zip(old_text, text):
        d = int(c)
        if o == " ":                      # new leading digit (e.g. 999 -> 1,000)
            plan.append((float(d - 1), float(d), d))
            continue
        cur = int(o)
        if up:
            start, end = float(cur), float(d if d >= cur else d + 10)
        else:
            start = float(cur + 10)
            end = float(d + 10 if d + 10 <= cur + 10 else d)
        plan.append((start, end, None))
    return plan, False


# ---------------------------------------------------------------- frames

def frame(bg, lay, plan, t, intro, n_from, n_to, gained):
    img = bg.copy()
    d = ImageDraw.Draw(img)
    for i, (x, (start, end, min_digit)) in enumerate(zip(lay.slots, plan)):
        local = t - (i * STAGGER if intro else 0.0)
        p = start + (end - start) * ease_out_back(local / ROLL_SECONDS)
        draw_slot(img, lay, x, p, min_digit)
    for x in lay.commas:
        off = max(2, int(lay.size * 0.055))
        y = lay.y0 + lay.slot_h * 0.78
        d.text((x + lay.comma_w / 2, y + off), ",", font=lay.fnt, fill=DEEP, anchor="ms")
        d.text((x + lay.comma_w / 2, y), ",", font=lay.fnt, fill=WHITE, anchor="ms")

    shadow_text(d, (W / 2, lay.y0 + lay.slot_h + 22), "subscribers", font(30), ICE)

    # +N pop, rising in after the roll starts
    if gained and gained > 0 and t > 0.25:
        k = min(1.0, (t - 0.25) / 0.45)
        rise = (1 - ease_out_back(k)) * 18
        col = mix(BLUE, GOLD, min(1.0, k * 1.6))
        sh = mix(BLUE, GOLD_DEEP, min(1.0, k * 1.6))
        f = font(max(26, int(lay.size * 0.34)))
        shadow_text(d, (lay.right + 6, lay.y0 + 12 + rise), f"+{gained:,}", f, col, shadow=sh, anchor="lt")

    # goal bar, filling from the old count to the new one
    n = n_from + (n_to - n_from) * min(1.0, ease_out_back(t / ROLL_SECONDS, 0.6))
    goal = next_goal(n_to)
    bx0, bx1, by0, by1 = 120, W - 120, 310, 330
    f = font(19)
    d.text((bx0, by0 - 8), f"Next goal: {goal:,}", font=f, fill=WHITE, anchor="ls")
    d.text((bx1, by0 - 8), f"{goal - n_to:,} to go", font=f, fill=WHITE, anchor="rs")
    d.rounded_rectangle((bx0, by0, bx1, by1), radius=10, fill=TRACK, outline=TRACK_EDGE, width=2)
    frac = max(0.0, min(1.0, n / goal))
    if frac > 0:
        d.rounded_rectangle((bx0 + 3, by0 + 3, bx0 + 3 + max(14, (bx1 - bx0 - 6) * frac), by1 - 3), radius=7, fill=WHITE)
    return img


def render_gif(old, new):
    """GIF bytes of the count rolling from `old` to `new` (old=None: intro spin)."""
    new = int(new)
    if old is not None:
        old = int(old)
    lay = Layout(str(new))
    plan, intro = reel_plan(old, new)
    bg = background()
    gained = (new - old) if old is not None else None
    n_from = old if old is not None else 0
    total = ROLL_SECONDS + (STAGGER * (len(plan) - 1) if intro else 0) + 0.15
    count = int(total * FPS) + 1
    frames = [frame(bg, lay, plan, i / FPS, intro, n_from, new, gained) for i in range(count)]
    final = frame(bg, lay, plan, 99.0, intro, n_from, new, gained)
    # first frame shows the old number standing still for a moment
    frames = [frames[0]] + frames + [final]
    durations = [600] + [1000 // FPS] * count + [HOLD_MS]

    # one shared palette so colours don't flicker between frames
    sample = Image.new("RGB", (W * 2, H))
    sample.paste(final, (0, 0))
    sample.paste(frames[len(frames) // 2], (W, 0))
    palette = sample.quantize(colors=96, method=Image.Quantize.MEDIANCUT)
    pframes = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f in frames]

    buf = io.BytesIO()
    pframes[0].save(buf, format="GIF", save_all=True, append_images=pframes[1:],
                    duration=durations, loop=0, disposal=1, optimize=False)
    return buf.getvalue()


if __name__ == "__main__":
    import sys
    a = None if sys.argv[1] == "-" else int(sys.argv[1])
    b = int(sys.argv[2])
    out = sys.argv[3] if len(sys.argv) > 3 else "live-subs.gif"
    data = render_gif(a, b)
    open(out, "wb").write(data)
    print(f"wrote {out} ({len(data) // 1024} KB)")
