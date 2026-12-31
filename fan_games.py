#!/usr/bin/env python3
"""
Things for fans to join in with. fan_bot.py calls these at the right times.

  Question of the day   the next line of questions.txt; a day later the answer that the most people reacted to
  Fan clip of the week  the clip in #fan-clips that the most people reacted to
  Guess the video       a zoomed-in thumbnail and a poll; the answer and the winners a day later
  Fans answering back   a fan writes under a YouTube comment thread where YouPepsi said something
"""

import os
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sub_counter import DiscordError, discord, discord_with_file, log  # noqa: E402
from thank_you_bot import api_get, escape_markdown  # noqa: E402
from youtube_reply import read_new, snowflake  # noqa: E402

QUESTIONS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "questions.txt")
THUMBNAILS = os.environ.get("THUMBNAIL_BASE", "https://i.ytimg.com/vi/")
SIZES = ["oardefault", "maxresdefault", "sddefault", "hqdefault"]   # the first one is a Short's real, tall picture
NUMBERS = ["1️⃣", "2️⃣", "3️⃣", "4️⃣"]
BLUE, GOLD = 0x16AAFA, 0xFFD84A
GUESS_HOURS = 24
GAMES = {"among us": r"amou?ng ?us", "fortnite": r"fortnite|box ?fight|^battle royale", "rocket league": r"rocket ?league",
         "stumble guys": r"stumble", "clash royale": r"clash", "roblox": r"roblox", "minecraft": r"minecraft",
         "anime": r"jujutsu|one ?piece|naruto|anime"}
FILLER = set("i played playing finally the a an but with my on in of for earth ever and".split())
VIDEO_FILE = re.compile(r"(?i)\.(mp4|mov|webm|mkv|avi|m4v)$")
READS_MESSAGES = 1 << 18 | 1 << 19   # the app flags for "Message Content Intent"


def parse_time(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def say(token, channel, payload, picture=None):
    payload.setdefault("allowed_mentions", {"parse": []})
    path = f"channels/{channel}/messages"
    if picture:
        return discord_with_file("POST", path, token, payload, payload["attachments"][0]["filename"], picture, "image/jpeg")
    return discord("POST", path, token, payload)


def can_read_messages(token):
    """Whether the bot sees what people write (the switch in Discord's Developer Portal)."""
    return bool(int(discord("GET", "applications/@me", token).get("flags", 0)) & READS_MESSAGES)


# ---------------------------------------------------------------- question of the day

def questions():
    """(the normal questions in order, {"month-day": question})"""
    with open(QUESTIONS, encoding="utf-8-sig") as f:
        lines = [q for q in (line.strip() for line in f) if q and not q.startswith("#")]
    dated = {m[1]: m[2] for m in (re.match(r"(\d\d-\d\d):\s*(.+)", q) for q in lines) if m}
    return [q for q in lines if not re.match(r"\d\d-\d\d:", q)], dated


def post_question(token, channel, day, number, test=False):
    """Posts the question for a day. Returns the number to use next time (it starts over after the last one)."""
    bank, dated = questions()
    question = dated.get(f"{day:%m-%d}")
    if not question:
        if not bank:
            raise RuntimeError("questions.txt is empty")
        question, number = bank[number % len(bank)], (number + 1) % len(bank)
    say(token, channel, {"content": "🧪 Test" if test else "", "embeds": [{
        "title": "❓ Question of the day", "description": f"## {question}"[:4000], "color": BLUE,
        "footer": {"text": "Reply to this message with your answer 👇 The one with the most reactions wins!"}}]})
    return number


def best_answer(token, guild_id, channel, since, blocked, test=False):
    """(question, message, how many people reacted) for the best reply to the last question since a time, or None.

    A test also counts test questions and the owner's own answers, so there is something to see."""
    chat = read_new(token, channel, snowflake(since))
    me = discord("GET", "users/@me", token)["id"]
    asked = [m for m in chat if m["author"]["id"] == me and (test or "Test" not in (m.get("content") or ""))
             and any("Question of the day" in (e.get("title") or "") for e in m.get("embeds") or [])]
    if not asked:
        return None
    owner = None if test else discord("GET", f"guilds/{guild_id}", token)["owner_id"]
    answers = [m for m in chat if (m.get("message_reference") or {}).get("message_id") == asked[-1]["id"] and m.get("reactions")
               and not m["author"].get("bot") and m["author"]["id"] != owner and (m.get("content") or "").strip() and not blocked(m)]
    best = most_reacted(token, channel, answers)
    return best and (re.sub(r"^#+ ", "", asked[-1]["embeds"][0].get("description") or ""), *best)


def post_best_answer(token, channel, guild_id, question, answer, text, people, test=False):
    fan = answer["author"]["id"]
    quote = "\n".join("> " + line for line in text.splitlines() if line.strip())
    say(token, channel, {
        "content": f"{'🧪 Test: ' if test else ''}🏆 **Best answer** goes to <@{fan}>! 🎉",
        "embeds": [{"title": question[:250], "url": f"https://discord.com/channels/{guild_id}/{channel}/{answer['id']}", "color": GOLD,
                    "description": f"{quote}\n\n**{people}** {'person' if people == 1 else 'people'} reacted to it"}],
        "allowed_mentions": {"parse": []} if test else {"users": [fan]}})


# ---------------------------------------------------------------- counting reactions

def most_reacted(token, channel, messages):
    """(message, how many people reacted to it) for the best one, or None.

    One person counts once, however many emojis they used. The writer and bots don't count."""
    messages = sorted(messages, key=lambda m: sum(r["count"] for r in m["reactions"]), reverse=True)
    best = None
    for m in messages[:8]:
        people = set()
        for r in m["reactions"][:10]:
            e = r["emoji"]
            emoji = urllib.parse.quote(f"{e['name']}:{e['id']}" if e.get("id") else e["name"])
            for u in discord("GET", f"channels/{channel}/messages/{m['id']}/reactions/{emoji}?limit=100", token):
                if not u.get("bot") and u["id"] != m["author"]["id"]:
                    people.add(u["id"])
            time.sleep(.3)
        if people and (best is None or len(people) > best[1]):
            best = m, len(people)
    return best


# ---------------------------------------------------------------- fan clip of the week

def is_clip(message):
    if message.get("type") not in (0, 19) or message["author"].get("bot"):
        return False
    files, text = message.get("attachments") or [], message.get("content") or ""
    if any((a.get("content_type") or "").startswith("video/") or VIDEO_FILE.search(a.get("filename") or "") for a in files):
        return True
    if re.search(r"https?://\S+", text):
        return True
    # without the Message Content Intent everything looks empty, so then every message with reactions may win
    return not (files or text or message.get("sticker_items"))


def best_clip(token, guild_id, channel, moment):
    """(message, how many people reacted) for the past week's best clip by a fan, or None."""
    week = read_new(token, channel, snowflake(moment - timedelta(days=7)))
    owner = discord("GET", f"guilds/{guild_id}", token)["owner_id"]
    return most_reacted(token, channel, [m for m in week if is_clip(m) and m.get("reactions") and m["author"]["id"] != owner])


def post_clip(token, channel, guild_id, source, clip, people, test=False):
    fan = clip["author"]["id"]
    say(token, channel, {
        "content": f"{'🧪 Test: ' if test else ''}🏆 **Fan clip of the week** goes to <@{fan}>! 🎉\n"
                   f"**{people}** {'person' if people == 1 else 'people'} reacted to it. "
                   f"Watch it here: https://discord.com/channels/{guild_id}/{source}/{clip['id']}\n"
                   f"-# Want to win next week? Post your clip in <#{source}> and react to the ones you like.",
        "allowed_mentions": {"parse": []} if test else {"users": [fan]}})
    try:   # show the clip itself too; the link above is enough if Discord doesn't allow it
        say(token, channel, {"message_reference": {"type": 1, "message_id": clip["id"], "channel_id": source, "guild_id": guild_id}})
    except (DiscordError, urllib.error.URLError, TimeoutError) as e:
        log(f"Could not forward the clip, the link is there: {e}")


# ---------------------------------------------------------------- guess the video

def short_title(title):
    title = re.sub(r"\s+", " ", re.sub(r"#\S+", "", title)).strip(" -|")
    return title if len(title) <= 55 else title[:54].rstrip() + "…"


def game_of(title):
    """Which game a video is about, or None. Only these are used: other videos show real people, and those don't get zoomed in on."""
    title = title.lower()
    return next((name for name, known_as in GAMES.items() if re.search(known_as, title)), None)


def same_title(title):
    """Titles that nobody could tell apart become the same: "Playing Rocket League" and "Rocket league", part 3 and part 4."""
    title = re.sub(r"\(?\bpart ?\d+\)?", "", short_title(title).lower().replace("amoung", "among"))
    return " ".join(w for w in re.findall(r"\w+", title) if w not in FILLER)


def make_puzzle(videos, used, seed):
    """(video, four titles, which one is right). None if there aren't four different titles.

    Two of the four are about the same game and the other two about another one, so seeing which
    game it is isn't enough, and the titles don't give the answer away either."""
    rng = random.Random(seed)
    named = {}
    for v in sorted(videos, key=lambda v: v["views"], reverse=True):   # the most-watched one of each title
        name, key = short_title(v["title"]), same_title(v["title"])
        if len(name) >= 4 and key and game_of(v["title"]):
            named.setdefault(key, dict(v, name=name))
    known = list(named.values())[:100]
    several = [v for v in known if sum(game_of(o["title"]) == game_of(v["title"]) for o in known) >= 2]
    if len({game_of(v["title"]) for v in several}) >= 2:
        known = several   # the only video of its game would always stand out
    if len(known) < 4:
        return None
    fresh = [v for v in known if v["id"] not in used] or [v for v in known if v["id"] not in used[-15:]] or known
    video = rng.choice(fresh)
    others = [v for v in known if v["id"] != video["id"]]
    by_game = {}
    for v in others:
        by_game.setdefault(game_of(v["title"]), []).append(v)
    game = game_of(video["title"])
    same = by_game.pop(game, [])
    pairs = [vs for _, vs in sorted(by_game.items(), key=lambda kv: str(kv[0])) if len(vs) >= 2]
    if same and pairs:
        options = [video, rng.choice(same)] + rng.sample(rng.choice(pairs), 2)
    else:
        options = [video] + rng.sample(others, 3)
    rng.shuffle(options)
    return video, [o["name"] for o in options], options.index(video)


def get_thumbnail(video_id):
    for size in SIZES:
        try:
            with urllib.request.urlopen(f"{THUMBNAILS}{video_id}/{size}.jpg", timeout=30) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise RuntimeError(f"YouTube's pictures said {e.code}") from None
    raise RuntimeError(f"No thumbnail for {video_id}")


def post_guess(token, channel, videos, used, seed, test=False):
    """Returns what is needed to give the answer later, or None if there aren't enough different videos."""
    from guess_image import is_fair, render_guess
    skip = []
    for _ in range(10):   # another video when the thumbnail gives nothing to guess from
        puzzle = make_puzzle(videos, used + skip, f"{seed}/{len(skip)}")
        if not puzzle:
            return None
        video, options, right = puzzle
        thumbnail = get_thumbnail(video["id"])
        if is_fair(thumbnail):
            break
        skip.append(video["id"])
    picture = render_guess(thumbnail, random.Random(seed))
    first = say(token, channel, {
        "content": f"{'🧪 Test: ' if test else ''}🔍 **Which YouPepsi video is this from?** Vote below!"
                   + (f"\nAnswer: ||{escape_markdown(options[right])}||" if test else " The answer comes tomorrow."),
        "attachments": [{"id": 0, "filename": "guess.jpg", "description": "A zoomed-in part of a YouPepsi thumbnail"}]}, picture)
    try:
        poll = say(token, channel, {"poll": {
            "question": {"text": "Guess the video!"}, "duration": 1 if test else GUESS_HOURS, "allow_multiselect": False,
            "answers": [{"poll_media": {"text": o, "emoji": {"name": NUMBERS[i]}}} for i, o in enumerate(options)]}})
    except Exception:
        discord("DELETE", f"channels/{channel}/messages/{first['id']}", token)   # no picture without a poll
        raise
    answers = (poll.get("poll") or {}).get("answers") or []
    return {"message": first["id"], "poll": poll["id"], "video": video["id"], "title": options[right],
            "answer": answers[right]["answer_id"] if len(answers) > right else right + 1}


def post_answer(token, channel, game):
    try:
        voters = discord("GET", f"channels/{channel}/polls/{game['poll']}/answers/{game['answer']}?limit=100", token)["users"]
    except DiscordError as e:
        if e.status not in (400, 403, 404):
            raise
        voters = []   # somebody deleted the poll
    if voters:
        names = " ".join(f"<@{u['id']}>" for u in voters[:20]) + (f" and {len(voters) - 20} more" if len(voters) > 20 else "")
        result = f"🎉 **{len(voters)}** {'person' if len(voters) == 1 else 'people'} got it right: {names}"
    else:
        result = "Nobody got it this time. That was a hard one! 😅"
    say(token, channel, {
        "content": "✅ **The answer to Guess the video!**",
        "embeds": [{"title": game["title"], "url": f"https://youtu.be/{game['video']}", "description": result, "color": GOLD,
                    "image": {"url": f"https://i.ytimg.com/vi/{game['video']}/hqdefault.jpg"}}],
        "message_reference": {"message_id": game["message"], "fail_if_not_exists": False}})


# ---------------------------------------------------------------- fans answering back

def read_reply(r):
    s = r["snippet"]
    return {"id": r["id"], "author": s.get("authorDisplayName", "Someone"),
            "author_id": (s.get("authorChannelId") or {}).get("value"), "avatar": s.get("authorProfileImageUrl"),
            "text": s.get("textDisplay", ""), "likes": int(s.get("likeCount", 0)), "published": s["publishedAt"]}


def answers_to_us(api_key, yt_channel, threads, counts):
    """(what fans wrote in a thread after YouPepsi did, oldest first; the new reply counts).

    YouTube only includes a few replies with each thread. The full list is fetched when the
    number of replies changed since last time (`counts`), to save quota. Save the new counts
    only after everything is posted, or an answer could get lost."""
    found, fresh = [], {}
    for t in threads.get("items", []):
        total = int(t["snippet"].get("totalReplyCount", 0))
        if not total:
            continue
        replies = (t.get("replies") or {}).get("comments", [])
        if total > len(replies):
            if counts.get(t["id"]) == total:
                continue
            replies = api_get("comments", api_key, part="snippet", parentId=t["id"], maxResults=100, textFormat="plainText").get("items", [])
            fresh[t["id"]] = total
        first = read_reply(t["snippet"]["topLevelComment"])
        ours = first["text"] if first["author_id"] == yt_channel else None
        for r in sorted(map(read_reply, replies), key=lambda r: r["published"]):
            if r["author_id"] == yt_channel:
                ours = r["text"]
            elif ours is not None:
                found.append(dict(r, video=t["snippet"].get("videoId"), answer_to=ours))
    return sorted(found, key=lambda r: r["published"]), fresh
