"""The zoomed-in picture for "Guess the video" (fan_games.py). Needs Pillow."""

import io
import os

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageStat

FONT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "LilitaOne-Regular.ttf")
WIDTH, HEIGHT, BAR, EDGE = 800, 450, 92, 10
NAVY, BLUE, YELLOW = (16, 24, 48), (22, 170, 250), (255, 216, 74)


def is_fair(thumbnail):
    """False for thumbnails nobody could guess: only the blue YouPepsi logo, or almost all black."""
    small = Image.open(io.BytesIO(thumbnail)).convert("RGB").resize((48, 48))
    colours = list(small.getdata())
    logo = sum(b > 200 and 120 < g < 215 and r < 130 for r, g, b in colours)
    black = sum(max(c) < 45 for c in colours)
    return max(logo, black) < .72 * len(colours)


def pick_spot(picture, rng):
    """A small 16:9 part of the picture with something to see in it, not a plain wall or a black bar."""
    w, h = picture.size
    cw = int(w * (.34 if w >= h else .52))
    ch = int(cw * HEIGHT / WIDTH)
    edges = picture.convert("L").filter(ImageFilter.FIND_EDGES)
    spots = []
    for _ in range(60):
        x, y = rng.randint(0, w - cw), rng.randint(int((h - ch) * .1), int((h - ch) * .9))
        box = (x, y, x + cw, y + ch)
        part = picture.crop(box)
        dark = part.convert("L").resize((16, 9)).getextrema()[1] < 40
        # both halves need detail, so a black bar can't fill one side
        halves = [ImageStat.Stat(edges.crop((x + i * cw // 2, y, x + (i + 1) * cw // 2, y + ch))).mean[0] for i in (0, 1)]
        spots.append((0 if dark else min(halves), box))
    spots.sort(reverse=True)
    return rng.choice(spots[:12])[1]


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
