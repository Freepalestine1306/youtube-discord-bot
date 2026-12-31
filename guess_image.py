"""The zoomed-in picture for "Guess the video" (fan_games.py). Needs Pillow."""

import io
import math
import os
from collections import Counter

from PIL import Image, ImageDraw, ImageFont

FONT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "LilitaOne-Regular.ttf")
WIDTH, HEIGHT, BAR, EDGE = 800, 450, 92, 10
NAVY, BLUE, YELLOW = (16, 24, 48), (22, 170, 250), (255, 216, 74)


def is_fair(thumbnail):
    """False for thumbnails nobody could guess: only the YouPepsi logo on one colour, or almost all black."""
    small = Image.open(io.BytesIO(thumbnail)).convert("RGB").resize((48, 48))
    colours = list(small.getdata())
    black = sum(max(c) < 45 for c in colours)
    top = Counter(c for c in colours if max(c) >= 45).most_common(1)
    flat = sum(max(abs(a - b) for a, b in zip(c, top[0][0])) < 24 for c in colours) if top else 0
    return black < .72 * len(colours) and flat < .5 * len(colours)


def pick_spot(picture, rng):
    """A tiny 16:9 part of the picture that is colourful, but doesn't show big words or a plain wall."""
    w, h = picture.size
    cw = int(w * (.18 if w >= h else .3))
    ch = int(cw * HEIGHT / WIDTH)
    spots = []
    for _ in range(120):
        x, y = rng.randint(0, w - cw), rng.randint(int((h - ch) * .08), int((h - ch) * .92))
        box = (x, y, x + cw, y + ch)
        part = picture.crop(box).resize((48, 27))
        colours = Counter((r >> 5, g >> 5, b >> 5) for r, g, b in part.getdata())
        total = 48 * 27
        # many different colours = something is going on; words on a banner only have two or three
        variety = -sum(n / total * math.log2(n / total) for n in colours.values())
        white = colours[7, 7, 7] / total
        halves = [part.crop((k * 24, 0, k * 24 + 24, 27)).convert("L").getextrema() for k in (0, 1)]
        plain = min(high - low for low, high in halves) < 40   # a black bar or an empty sky on one side
        spots.append((variety - 9 * max(0, white - .08) - 3 * plain, box))
    spots.sort(reverse=True)
    return rng.choice(spots[:10])[1]


def render_guess(thumbnail, rng):
    """JPEG bytes: the zoomed-in part under a "GUESS THE VIDEO!" bar."""
    picture = Image.open(io.BytesIO(thumbnail)).convert("RGB")
    zoom = picture.crop(pick_spot(picture, rng)).resize((WIDTH, HEIGHT), Image.LANCZOS)
    card = Image.new("RGB", (WIDTH + 2 * EDGE, HEIGHT + BAR + EDGE), BLUE)
    draw = ImageDraw.Draw(card)
    draw.rectangle((EDGE, EDGE, WIDTH + EDGE - 1, BAR - EDGE), fill=NAVY)
    font = ImageFont.truetype(FONT, 50)
    draw.text((card.width / 2, (BAR + 2) / 2), "GUESS THE VIDEO!", font=font, fill=YELLOW, anchor="mm")
    for x in (70, card.width - 70):
        draw.text((x, (BAR + 2) / 2), "?", font=font, fill=BLUE, anchor="mm")
    card.paste(zoom, (EDGE, BAR))
    out = io.BytesIO()
    card.save(out, "JPEG", quality=90)
    return out.getvalue()
