#!/usr/bin/env python3
"""
YouPepsi fan bot: extras for the Discord server.

  Milestone party   passes a goal (200, 250 ... subs) -> party GIF in #announcements, pings Upload Pings
  Weekly recap      every Sunday 3 PM (Riyadh)        -> new subs, views, top video and growth chart in #announcements
  Weekly poll       every Friday 4 PM (Riyadh)        -> "best video of the week?" in #clips-and-highlights
  Video milestones  a video passes 1,000, 5,000 ... views (looked at once an hour) -> #clips-and-highlights
  Video birthdays   a video came out on this day in an earlier year, at 4 PM -> #clips-and-highlights
  Fans of the month on the 1st at 3 PM -> who commented on the most videos last month, in #announcements
  Monthly report    on the 1st at 3 PM -> animated GIF with the month's numbers and charts, in #announcements
  Comment wall      new YouTube comments              -> posted in #comments (make that channel to turn it on)
  Top comments      every Sunday 3 PM (Riyadh)        -> the week's 5 most-liked comments in #comments
  YouTube replies   the owner replies to a comment in #comments -> posted under it on YouTube (youtube_reply.py)
  Fan answers       a fan answers YouPepsi on YouTube -> posted in #comments, can be replied to as well
  Question          every day 5 PM                    -> question of the day in #general (questions.txt), after the
                                                         best answer to the last one (most people reacted to it)
  Guess the video   Monday and Wednesday 6 PM         -> zoomed-in thumbnail and a poll in #general, answer a day later
  Fan clip          every Saturday 5 PM               -> the most-reacted clip from #fan-clips in #clips-and-highlights

Runs after each "YouTube to Discord" run (.github/workflows/fan-bot.yml). It posts
as the counter bot (secret SUB_COUNTER_BOT_TOKEN) and remembers things in fan_state.json. Daily sub counts
for the chart are in sub_history.json.

Channels are found by name. To use another channel, set its ID in a GitHub variable:
  MILESTONE_CHANNEL_ID  RECAP_CHANNEL_ID  POLL_CHANNEL_ID  COMMENTS_CHANNEL_ID
  VIDEO_MILESTONE_CHANNEL_ID  BIRTHDAY_CHANNEL_ID  FANS_CHANNEL_ID  MONTH_CHANNEL_ID
  QUESTION_CHANNEL_ID  GUESS_CHANNEL_ID  CLIP_CHANNEL_ID  FAN_CLIPS_CHANNEL_ID (where fans post them)
The value "off" turns that feature off.
COMMENTS_BLOCK_WORDS (comma-separated) hides comments with those words.

MODE: "" = normal, "check" = look at the setup and post nothing,
      "party" / "recap" / "poll" / "comments" / "top" / "video" / "birthday" / "fans" / "month" /
      "answers" / "question" / "best" / "guess" / "clip" = post a test of that one, without pinging.
"""

import json
import os
import re
import sys
import time
import urllib.error
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sub_counter import DiscordError, discord, discord_with_file, env, log  # noqa: E402
from thank_you_bot import api_get, escape_markdown, get_channel, get_video_ids  # noqa: E402
from fan_games import (answers_to_us, best_answer, best_clip, can_read_messages, post_answer, post_best_answer,  # noqa: E402
                       post_clip, post_guess, post_question)
from youtube_reply import LoginProblem, Temporary, login, send_replies, sign_in  # noqa: E402

STATE_FILE = os.environ.get("FAN_STATE_FILE", "fan_state.json")
HISTORY_FILE = os.environ.get("SUB_HISTORY_FILE", "sub_history.json")
RIYADH = timezone(timedelta(hours=3))
RECAP_DAY, RECAP_HOUR = 6, 15    # Sunday 3 PM  (Monday = 0)
POLL_DAY, POLL_HOUR = 4, 16      # Friday 4 PM
POLL_HOURS = 48
TOP_COMMENTS = 5
VIEW_GOALS = [1_000, 5_000, 10_000, 25_000, 50_000, 100_000, 250_000, 500_000, 1_000_000]
BIRTHDAY_HOUR, FANS_HOUR = 16, 15
FANS, FAN_MIN_COMMENTS = 3, 2
QUESTION_HOUR = 17
GUESS_DAYS, GUESS_HOUR = (0, 2), 18   # Monday and Wednesday 6 PM, the answer a day later
CLIP_DAY, CLIP_HOUR = 5, 17           # Saturday 5 PM
MAX_COMMENTS = 10                # per run; the rest wait for the next run
BLUE, GOLD = 0x16AAFA, 0xFFD84A
NUMBERS = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣"]
BLOCK_WORDS = ["fuck", "shit", "bitch", "nigg", "fagg", "porn", "sex", "nude", "kys"]

FEATURES = {  # name -> (variable, channel name, permissions it needs there)
    "party": ("MILESTONE_CHANNEL_ID", "announcements", ["View Channel", "Send Messages", "Attach Files", "Mention Everyone"]),
    "recap": ("RECAP_CHANNEL_ID", "announcements", ["View Channel", "Send Messages", "Embed Links", "Attach Files"]),
    "poll": ("POLL_CHANNEL_ID", "clips-and-highlights", ["View Channel", "Send Messages", "Create Polls"]),
    "video": ("VIDEO_MILESTONE_CHANNEL_ID", "clips-and-highlights", ["View Channel", "Send Messages", "Embed Links"]),
    "birthday": ("BIRTHDAY_CHANNEL_ID", "clips-and-highlights", ["View Channel", "Send Messages", "Embed Links"]),
    "fans": ("FANS_CHANNEL_ID", "announcements", ["View Channel", "Send Messages", "Embed Links"]),
    "month": ("MONTH_CHANNEL_ID", "announcements", ["View Channel", "Send Messages", "Embed Links", "Attach Files"]),
    "comments": ("COMMENTS_CHANNEL_ID", "comments", ["View Channel", "Send Messages", "Embed Links"]),
    "replies": ("COMMENTS_CHANNEL_ID", "comments", ["View Channel", "Send Messages", "Read Message History", "Add Reactions"]),
    "question": ("QUESTION_CHANNEL_ID", "general", ["View Channel", "Send Messages", "Embed Links", "Read Message History"]),
    "guess": ("GUESS_CHANNEL_ID", "general", ["View Channel", "Send Messages", "Embed Links", "Attach Files", "Create Polls"]),
    "clip": ("CLIP_CHANNEL_ID", "clips-and-highlights", ["View Channel", "Send Messages", "Embed Links"]),
    "fan clips": ("FAN_CLIPS_CHANNEL_ID", "fan-clips", ["View Channel", "Read Message History"]),
}
PERMISSION_BITS = {"Administrator": 3, "Add Reactions": 6, "View Channel": 10, "Send Messages": 11, "Embed Links": 14,
                   "Attach Files": 15, "Read Message History": 16, "Mention Everyone": 17, "Create Polls": 49}


def now():
    fake = os.environ.get("FAKE_NOW")
    return datetime.fromisoformat(fake) if fake else datetime.now(timezone.utc)


def parse_time(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def last_slot(moment, weekday, hour):
    """The most recent weekly posting time (Riyadh) at or before `moment`."""
    local = moment.astimezone(RIYADH)
    slot = local.replace(hour=hour, minute=0, second=0, microsecond=0) - timedelta(days=(local.weekday() - weekday) % 7)
    return slot if slot <= local else slot - timedelta(days=7)


def last_goal(n):
    step = 25 if n < 100 else 50 if n < 1000 else 500 if n < 10000 else 5000 if n < 100000 else 50000
    return n // step * step


def warn(msg):
    log(f"::warning::{msg}")


# ---------------------------------------------------------------- Discord setup

def plain_name(name):
    return re.sub(r"^[^a-z0-9]+", "", name.lower())


def permissions_in(channel, guild_id, roles, member):
    """The names of the permissions the bot has in a channel."""
    mine = set(member["roles"])
    bits = 0
    for r in roles:
        if r["id"] == guild_id or r["id"] in mine:
            bits |= int(r["permissions"])
    if not bits >> 3 & 1:
        rules = {o["id"]: o for o in channel.get("permission_overwrites", [])}

        def apply(bits, picked):
            deny = allow = 0
            for o in picked:
                deny |= int(o["deny"])
                allow |= int(o["allow"])
            return bits & ~deny | allow
        bits = apply(bits, [rules[guild_id]] if guild_id in rules else [])
        bits = apply(bits, [o for i, o in rules.items() if i in mine])
        me = member["user"]["id"]
        bits = apply(bits, [rules[me]] if me in rules else [])
    admin = bits >> 3 & 1
    return {name for name, bit in PERMISSION_BITS.items() if admin or bits >> bit & 1}


def find_channels(token, guild_id):
    """feature -> channel ID, for every feature that is ready. Explains the ones that aren't."""
    channels = [c for c in discord("GET", f"guilds/{guild_id}/channels", token) if c["type"] in (0, 5)]
    roles = discord("GET", f"guilds/{guild_id}/roles", token)
    me = discord("GET", "users/@me", token)["id"]
    member = discord("GET", f"guilds/{guild_id}/members/{me}", token)
    ready = {}
    for feature, (variable, wanted, needs) in FEATURES.items():
        setting = env(variable)
        if setting.lower() == "off":
            log(f"{feature}: turned off.")
            continue
        found = next((c for c in channels if (c["id"] == setting if setting else plain_name(c["name"]) == wanted)), None)
        if not found:
            log(f"{feature}: NOT SET UP. " + (f"{variable} is not a text channel in the server." if setting
                                             else f"Make a text channel called #{wanted}, or set {variable}."))
            continue
        have = permissions_in(found, guild_id, roles, member)
        missing = [n for n in needs if n not in have]
        blocking = [n for n in missing if n != "Mention Everyone"]
        if missing:
            warn(f"{feature}: in #{found['name']} the bot is missing: {', '.join(missing)}"
                 + ("" if blocking else " (it can post, but the ping may not notify anyone)"))
        else:
            log(f"{feature}: {'allowed' if feature == 'replies' else 'ready'} in #{found['name']}.")
        if not blocking:
            ready[feature] = found["id"]
    return ready


def send(token, channel, payload, gif=None, png=None):
    payload.setdefault("allowed_mentions", {"parse": []})
    path = f"channels/{channel}/messages"
    if png:
        return discord_with_file("POST", path, token, payload, "growth.png", png, "image/png")
    if gif:
        return discord_with_file("POST", path, token, payload, payload["attachments"][0]["filename"], gif)
    return discord("POST", path, token, payload)


# ---------------------------------------------------------------- YouTube

def get_all_videos(api_key, uploads):
    """Public videos, newest first."""
    ids = get_video_ids(api_key, uploads)
    videos = []
    for i in range(0, len(ids), 50):
        data = api_get("videos", api_key, part="snippet,statistics,status", id=",".join(ids[i:i + 50]))
        for v in data.get("items", []):
            s = v["snippet"]
            if v.get("status", {}).get("privacyStatus") != "public" or s.get("liveBroadcastContent") == "upcoming":
                continue
            stats = v.get("statistics", {})
            videos.append({"id": v["id"], "title": s["title"], "published": s["publishedAt"],
                           "views": int(stats.get("viewCount", 0)), "likes": int(stats.get("likeCount", 0)),
                           "comments": int(stats.get("commentCount", 0))})
    return sorted(videos, key=lambda v: v["published"], reverse=True)


def newest_threads(api_key, channel_id, page=None, part="snippet,replies"):
    """The 100 newest comments on the channel's videos, with some of the replies to each."""
    return api_get("commentThreads", api_key, part=part, allThreadsRelatedToChannelId=channel_id, order="time",
                   maxResults=100, textFormat="plainText", **({"pageToken": page} if page else {}))


def get_comments(api_key, channel_id, since=None):
    """Newest top-level comments on the channel's videos, newest first.

    One page (100), or with `since` every page back to that time (up to 1,000 comments)."""
    comments, page = [], None
    for _ in range(10 if since else 1):
        data = newest_threads(api_key, channel_id, page, "snippet")
        comments += read_comments(data)
        page = data.get("nextPageToken")
        if not page or not since or parse_time(comments[-1]["published"]) < since:
            break
    return [c for c in comments if not since or parse_time(c["published"]) >= since]


def read_comments(data):
    comments = []
    for t in data.get("items", []):
        s = t["snippet"]["topLevelComment"]["snippet"]
        comments.append({"id": t["id"], "video": t["snippet"].get("videoId") or s.get("videoId"),
                         "author": s.get("authorDisplayName", "Someone"),
                         "author_id": (s.get("authorChannelId") or {}).get("value"),
                         "avatar": s.get("authorProfileImageUrl"),
                         "text": s.get("textDisplay", ""), "likes": int(s.get("likeCount", 0)), "published": s["publishedAt"]})
    return comments


# ---------------------------------------------------------------- the four posts

def post_party(token, channel, goal, subs, role, test=False):
    from party_gif import render_party
    ping = "" if test or not role else f"<@&{role}> "
    send(token, channel, {
        "content": f"{'🧪 Test: ' if test else ''}{ping}🎉 **YouPepsi just hit {goal:,} subscribers!** 🎉\n"
                   f"We're at **{subs:,}** now. Thank you to every single one of you! 💙",
        "allowed_mentions": {"roles": [role]} if ping else {"parse": []},
        "attachments": [{"id": 0, "filename": "youpepsi-party.gif", "description": f"Confetti for {goal:,} subscribers"}],
    }, render_party(goal))


def signed(n):
    return f"+{n:,}" if n >= 0 else f"{n:,}"


def post_recap(token, channel, base, subs, views, videos, moment, history, test=False):
    since = parse_time(base["time"])
    old = base["videos"]
    # videos we had no number for count from 0 only if they came out after the last recap
    gains = [(v["views"] - old.get(v["id"], 0 if parse_time(v["published"]) >= since else v["views"]), v) for v in videos]
    top_gain, top = max(gains, key=lambda g: g[0], default=(0, None))
    fresh = sum(parse_time(v["published"]) >= since for v in videos)
    full_week = moment - since > timedelta(days=6)
    lines = []
    if subs is not None and base.get("subs") is not None:
        lines.append(f"👥 **{signed(subs - base['subs'])}** subscribers (now **{subs:,}**)")
    if views is not None and base.get("views") is not None:
        lines.append(f"👀 **{signed(views - base['views'])}** views (now **{views:,}**)")
    lines.append(f"🎬 **{fresh}** new video{'' if fresh == 1 else 's'}")
    embed = {"title": "📊 YouPepsi weekly recap", "color": BLUE,
             "footer": {"text": "Thanks for watching! See you next Sunday 💙"}}
    if top and top_gain > 0:
        lines.append(f"\n🏆 **Top video:** [{escape_markdown(top['title'])}](https://youtu.be/{top['id']})\n"
                     f"{signed(top_gain)} views")
        embed["image"] = {"url": f"https://i.ytimg.com/vi/{top['id']}/hqdefault.jpg"}
    start = since.astimezone(RIYADH)
    when = "This week" if full_week else f"Since {start:%A}, {start:%b} {start.day}"
    embed["description"] = f"**{when}:**\n" + "\n".join(lines)
    payload, chart = {"content": "🧪 Test recap" if test else "", "embeds": [embed]}, None
    if len(history) >= 2:
        from sub_chart import render_chart
        chart = render_chart(history)
        payload["embeds"].append({"color": BLUE, "image": {"url": "attachment://growth.png"}})
        payload["attachments"] = [{"id": 0, "filename": "growth.png", "description": "Line chart of YouPepsi's subscribers per day"}]
    send(token, channel, payload, png=chart)


def post_poll(token, channel, videos, moment, test=False):
    """Returns False when there aren't enough videos to vote on."""
    week = [v for v in videos if moment - parse_time(v["published"]) < timedelta(days=7)]
    picks = (week if len(week) >= 2 else videos)[:6]
    if len(picks) < 2:
        return False
    question = "Which was the best YouPepsi video this week?" if len(week) >= 2 else "Which of the latest YouPepsi videos is the best?"
    listing = "\n".join(f"{NUMBERS[i]} [{escape_markdown(v['title'])}](<https://youtu.be/{v['id']}>)" for i, v in enumerate(picks))
    answers = []
    for i, v in enumerate(picks):
        title = v["title"] if len(v["title"]) <= 55 else v["title"][:54].rstrip() + "…"
        answers.append({"poll_media": {"text": title, "emoji": {"name": NUMBERS[i]}}})
    send(token, channel, {"content": f"{'🧪 Test poll' if test else '🗳️ **Vote time!** Watch and pick your favourite:'}\n{listing}"[:2000],
                          "poll": {"question": {"text": question}, "answers": answers,
                                   "duration": 1 if test else POLL_HOURS, "allow_multiselect": False}})
    return True


def view_goal(views):
    return max((g for g in VIEW_GOALS if g <= views), default=0)


def video_embed(video, text, color):
    return {"title": video["title"][:250], "url": f"https://youtu.be/{video['id']}", "description": text, "color": color,
            "image": {"url": f"https://i.ytimg.com/vi/{video['id']}/hqdefault.jpg"}}


def post_video_goal(token, channel, video, goal, test=False):
    send(token, channel, {"content": f"{'🧪 Test: ' if test else ''}📈 **A YouPepsi video just passed {goal:,} views!** 🎉",
                          "embeds": [video_embed(video, f"👀 **{video['views']:,}** views now. Thank you for watching! 💙", GOLD)]})


def birthdays(videos, day):
    """(years, video) for videos that came out on this day in an earlier year, most watched first."""
    found = []
    for v in videos:
        born = parse_time(v["published"]).astimezone(RIYADH).date()
        if (born.month, born.day) == (day.month, day.day) and born.year < day.year:
            found.append((day.year - born.year, v))
    return sorted(found, key=lambda b: b[1]["views"], reverse=True)[:3]


def post_birthdays(token, channel, found, test=False):
    embeds = [video_embed(v, f"🎂 Turns **{y}** today! It has **{v['views']:,}** views so far.", BLUE) for y, v in found]
    send(token, channel, {"content": f"{'🧪 Test: ' if test else ''}🎂 **Happy video birthday!** Remember "
                                     f"{'this one' if len(found) == 1 else 'these'}?", "embeds": embeds})


def month_start(moment):
    return moment.astimezone(RIYADH).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def top_fans(comments, own_channel, start, end):
    """Fans who commented on the most different videos: (name, videos, comments), best first."""
    fans = {}
    for c in comments:
        if c["author_id"] in (None, own_channel) or is_blocked(c) or not start <= parse_time(c["published"]) < end:
            continue
        fan = fans.setdefault(c["author_id"], {"name": c["author"], "videos": set(), "comments": 0})
        fan["videos"].add(c["video"])
        fan["comments"] += 1
    ranked = sorted(fans.values(), key=lambda f: (len(f["videos"]), f["comments"]), reverse=True)
    return [(f["name"], len(f["videos"]), f["comments"]) for f in ranked if f["comments"] >= FAN_MIN_COMMENTS][:FANS]


def post_fans(token, channel, fans, start, test=False):
    lines = [f"{'🥇🥈🥉'[i]} **{escape_markdown(name[:100])}**: {n} comment{'' if n == 1 else 's'} on {v} video{'' if v == 1 else 's'}"
             for i, (name, v, n) in enumerate(fans)]
    send(token, channel, {"content": "🧪 Test" if test else "", "embeds": [{
        "title": f"👋 YouPepsi fans of the month: {start:%B}", "color": GOLD,
        "description": "They commented on the most videos. Thank you for all the support! 💙\n\n" + "\n".join(lines),
        "footer": {"text": "Comment on the videos to be here next month"}}]})


def uploads_per_month(videos, start):
    """[(first day of the month, videos)] for up to 12 months ending with the month of `start`."""
    counts = {}
    for v in videos:
        first = month_start(parse_time(v["published"])).date()
        counts[first] = counts.get(first, 0) + 1
    months, month = [], start.date()
    oldest = min(counts, default=month)
    while len(months) < 12 and (month >= oldest or not months):
        months.append((month, counts.get(month, 0)))
        month = month_start(datetime(month.year, month.month, 1, tzinfo=RIYADH) - timedelta(days=1)).date()
    while len(months) > 1 and months[-1][1] == 0:   # don't start the chart with empty months
        months.pop()
    return months[::-1]


def month_data(start, end, base, history, subs, views, videos):
    """Everything the monthly GIF shows. All of it is counted from YouTube's numbers."""
    name = f"{start:%B}"
    upto = {d: n for d, n in history.items() if d < end.date().isoformat()}
    before = [d for d in sorted(upto) if d < start.date().isoformat()]
    inside = [d for d in sorted(upto) if d >= start.date().isoformat()]

    def since(moment):  # says so when the counting began partway through the month
        return f"in {name}" if moment - start < timedelta(days=2) else f"since {moment:%b} {moment.day}"
    totals = []
    if inside:
        first = before[-1] if before else inside[0]
        counted = start if before else datetime.fromisoformat(first).replace(tzinfo=RIYADH)
        totals.append([upto[inside[-1]], "subscribers", f"{signed(upto[inside[-1]] - upto[first])} {since(counted)}"])
    elif subs is not None:
        totals.append([subs, "subscribers", ""])
    if views is not None:
        gained = f"{signed(views - base['views'])} {since(parse_time(base['time']).astimezone(RIYADH))}" if base.get("views") is not None else ""
        totals.append([views, "channel views", gained])
    fresh = [v for v in videos if start <= parse_time(v["published"]) < end]
    totals.append([len(fresh), "new video" if len(fresh) == 1 else "new videos", f"in {name}"])
    best = max(fresh, key=lambda v: (v["views"], v["likes"]), default=None)
    return {"month": name, "totals": totals,
            "got": f"{name}'s new video got" if len(fresh) == 1 else f"{name}'s {len(fresh)} new videos got",
            "got_numbers": [[sum(v[k] for v in fresh), k] for k in ("views", "likes", "comments")],
            "history": upto, "uploads": [[m.isoformat(), n] for m, n in uploads_per_month(videos, start)],
            "best": best and {k: best[k] for k in ("id", "title", "views", "likes", "comments")}}


def post_month(token, channel, data, test=False):
    from month_gif import render_month
    lines = [f"{'🧪 Test, this month so far: ' if test else ''}📈 **YouPepsi in {data['month']}**"]
    if data["best"]:
        best = data["best"]
        lines.append(f"🏆 Best video: [{escape_markdown(best['title'])}](<https://youtu.be/{best['id']}>)")
    lines.append("Thank you for helping the channel grow! 💙")
    said = "; ".join(f"{n:,} {label}" + (f" ({extra})" if extra else "") for n, label, extra in data["totals"])
    send(token, channel, {
        "content": "\n".join(lines),
        "attachments": [{"id": 0, "filename": "youpepsi-month.gif", "description": f"YouPepsi in {data['month']}: {said}"[:1000]}],
    }, gif=render_month(data))


def clean_comment(text):
    text = re.sub(r"(?i)\b(?:https?://|www\.|discord\.gg/)\S+", "[link removed]", text).strip()
    text = text[:500] + "…" if len(text) > 500 else text
    return escape_markdown(text)


def is_blocked(comment):
    words = BLOCK_WORDS + [w.strip().lower() for w in env("COMMENTS_BLOCK_WORDS").split(",") if w.strip()]
    text = f"{comment['author']} {comment['text']}".lower()
    return any(re.search(r"\b" + re.escape(w), text) for w in words)


def blocked_message(message):
    return is_blocked({"author": message["author"].get("username", ""), "text": message.get("content") or ""})


def top_comments(api_key, channel_id, moment):
    """The past week's most-liked comments by fans, best first. Comments with no likes don't count."""
    week = get_comments(api_key, channel_id, since=moment - timedelta(days=7))
    good = [c for c in week if c["likes"] > 0 and c["author_id"] != channel_id and not is_blocked(c)]
    return sorted(good, key=lambda c: c["likes"], reverse=True)[:TOP_COMMENTS]


def post_comments(token, channel, api_key, comments, test=False, top=False):
    ids = ",".join(sorted({c["video"] for c in comments if c["video"]}))
    titles = {v["id"]: v["snippet"]["title"] for v in api_get("videos", api_key, part="snippet", id=ids).get("items", [])} if ids else {}
    embeds = []
    for i, c in enumerate(comments):
        name = c["author"][:200]
        if top:
            name = f"{['🥇', '🥈', '🥉', '4.', '5.'][i]} {name}  ·  👍 {c['likes']:,}"
        e = {"author": {"name": name}, "description": f"💬 {clean_comment(c['text'])}", "color": GOLD if top else BLUE,
             "timestamp": c["published"]}
        if (c["avatar"] or "").startswith("https://"):
            e["author"]["icon_url"] = c["avatar"]
        if c.get("answer_to"):
            ours = " ".join(c["answer_to"].split())
            e["description"] += f"\n\n↩️ answering your “{clean_comment(ours if len(ours) <= 100 else ours[:99] + '…')}”"
        if c["video"]:   # the link has to stay at the very end, youtube_reply.py looks for it there
            e["description"] += (f"\n\non [{escape_markdown(titles.get(c['video'], 'this video'))}]"
                                 f"(https://www.youtube.com/watch?v={c['video']}&lc={c['id']})")
        embeds.append(e)
    title = "🏆 **Top comments of the week!** Want to be here next Sunday? Comment on the videos 💙" if top else ""
    if test:
        title = "🧪 Test: " + (title or "your newest comments")
    send(token, channel, {"content": title, "embeds": embeds})


# ---------------------------------------------------------------- main

def load_state(path=STATE_FILE):
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)  # a broken file stops the run instead of re-posting everything


def save_state(state, path=STATE_FILE):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1, sort_keys=True)
        f.write("\n")


def snapshot(subs, views, videos, moment):
    return {"time": moment.isoformat(), "subs": subs, "views": views, "videos": {v["id"]: v["views"] for v in videos}}


def main():
    mode = env("MODE").lower()
    api_key, yt_channel, token = env("YOUTUBE_API_KEY"), env("YOUTUBE_CHANNEL_ID"), env("DISCORD_BOT_TOKEN")
    if not (api_key and yt_channel and token):
        log("Needs YOUTUBE_API_KEY, YOUTUBE_CHANNEL_ID and SUB_COUNTER_BOT_TOKEN on GitHub.")
        return 1
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "channels.json"), encoding="utf-8") as f:
        server = json.load(f)["server_ping"]
    role = re.sub(r"\D", "", server["ping"])
    moment = now()
    state = load_state()
    problems = []
    history = load_state(HISTORY_FILE)
    today = moment.astimezone(RIYADH).date()

    try:
        ready = find_channels(token, server["server"])
        info = get_channel(api_key, yt_channel)
    except DiscordError as e:
        log(f"Discord said {e.status}: {e.body[:200]}")
        return 1 if mode else 0
    except (RuntimeError, urllib.error.URLError, TimeoutError) as e:
        log(f"Could not connect this time: {e}")
        return 1 if mode else 0
    subs, views, uploads = info["subscribers"], info["views"], info["uploads"]
    log(f"{info['title']}: {subs} subscribers, {views} views.")

    if subs is not None:
        history[today.isoformat()] = subs

    if mode == "check":
        try:
            threads = newest_threads(api_key, yt_channel)
            log(f"Newest comments found: {len(read_comments(threads))}. "
                f"Fan answers to YouPepsi: {len(answers_to_us(api_key, yt_channel, threads, {})[0])}.")
        except RuntimeError as e:
            warn(f"Could not read comments: {e}")
        try:
            log("Message Content Intent: " + ("on." if can_read_messages(token) else "OFF. Turn it on so the fan clip "
                "only counts real clips: discord.com/developers -> your bot -> Bot -> Message Content Intent."))
            if "fan clips" in ready:
                best = best_clip(token, server["server"], ready["fan clips"], moment)
                log(f"Best fan clip this week: {best[1]} people reacted." if best else "No fan clip with reactions this week.")
        except DiscordError as e:
            warn(f"fan clips: Discord said {e.status}: {e.body[:200]}")
        if not login():
            log("YouTube replies: NOT SET UP. Add the secret YT_REPLY_REFRESH_TOKEN (README, 'Reply on YouTube from Discord').")
        else:
            try:
                sign_in(login(), yt_channel)
                log("YouTube replies: the login works and may write comments.")
            except (LoginProblem, Temporary) as e:
                warn(f"YouTube replies: {e}")
        videos = get_all_videos(api_key, uploads)
        log(f"{len(videos)} public videos, the oldest from {videos[-1]['published'][:10]}." if videos else "No public videos.")
        log("This month so far: " + json.dumps(month_data(month_start(moment), moment.astimezone(RIYADH) + timedelta(days=1),
                                                          state.get("month") or {}, history, subs, views, videos)))
        log("Just a check: nothing was posted.")
        return 0

    if mode:
        if (channel := ready.get({"top": "comments", "answers": "comments", "best": "question"}.get(mode, mode))) is None \
                or mode == "clip" and "fan clips" not in ready:
            log(f"Can't test {mode} until it is set up (see above).")
            return 1
        try:
            if mode == "party":
                post_party(token, ready[mode], last_goal(subs or 0), subs or 0, role, test=True)
            elif mode == "comments":
                found = [c for c in get_comments(api_key, yt_channel) if c["author_id"] != yt_channel and not is_blocked(c)][:3]
                if found:
                    post_comments(token, channel, api_key, found[::-1], test=True)
            elif mode == "top":
                best = top_comments(api_key, yt_channel, moment)
                if not best:
                    log("No comment from the past 7 days has a like yet, so there is nothing to show.")
                    return 0
                post_comments(token, channel, api_key, best, test=True, top=True)
            elif mode == "answers":
                found = [c for c in answers_to_us(api_key, yt_channel, newest_threads(api_key, yt_channel), {})[0] if not is_blocked(c)]
                if not found:
                    log("No fan has answered YouPepsi on YouTube yet, so there is nothing to show.")
                    return 0
                post_comments(token, channel, api_key, found[-1:], test=True)
            elif mode == "question":
                post_question(token, channel, today, state.get("question", {}).get("next", 0), test=True)
            elif mode == "best":
                best = best_answer(token, server["server"], channel, moment - timedelta(days=2), blocked_message, test=True)
                if not best:
                    log("Nobody has a reaction on their reply to the last question yet, so there is nothing to show.")
                    return 0
                asked, answer, people = best
                post_best_answer(token, channel, server["server"], asked, answer, clean_comment(answer["content"]), people, test=True)
            elif mode == "clip":
                best = best_clip(token, server["server"], ready["fan clips"], moment)
                if not best:
                    log("No clip from a fan with a reaction in #fan-clips this week, so there is nothing to show.")
                    return 0
                post_clip(token, channel, server["server"], ready["fan clips"], *best, test=True)
            elif mode == "fans":
                start = moment - timedelta(days=30)
                fans = top_fans(get_comments(api_key, yt_channel, since=start), yt_channel, start, moment)
                if not fans:
                    log(f"Nobody wrote {FAN_MIN_COMMENTS}+ comments in the past 30 days, so there is nothing to show.")
                    return 0
                post_fans(token, channel, fans, moment.astimezone(RIYADH), test=True)
            else:
                videos = get_all_videos(api_key, uploads)
                if mode == "guess":
                    if not post_guess(token, channel, videos, state.get("guess", {}).get("used", []), moment.isoformat(), test=True):
                        log("Needs at least four videos with different titles.")
                        return 0
                elif mode == "poll":
                    post_poll(token, ready[mode], videos, moment, test=True)
                elif mode == "video":
                    best = max(videos, key=lambda v: v["views"])
                    post_video_goal(token, channel, best, view_goal(best["views"]) or VIEW_GOALS[0], test=True)
                elif mode == "month":
                    post_month(token, channel, month_data(month_start(moment), moment.astimezone(RIYADH) + timedelta(days=1),
                                                          state.get("month") or {}, history, subs, views, videos), test=True)
                elif mode == "birthday":
                    post_birthdays(token, channel, birthdays(videos, today) or [(1, videos[-1])], test=True)
                else:
                    post_recap(token, ready[mode], state.get("recap") or snapshot(subs, views, videos, moment),
                               subs, views, videos, moment, history, test=True)
        except DiscordError as e:
            log(f"Discord said {e.status}: {e.body[:300]}")
            return 1
        except (RuntimeError, urllib.error.URLError, TimeoutError) as e:
            log(f"That didn't work: {e}")
            return 1
        log(f"Sent a test {mode}.")
        return 0

    def attempt(feature, job):
        """One feature failing must not stop the others. State is saved after each, so nothing posts twice."""
        try:
            job()
        except DiscordError as e:
            problems.append(f"{feature}: Discord said {e.status}: {e.body[:200]}")
        except (RuntimeError, urllib.error.URLError, TimeoutError) as e:
            problems.append(f"{feature}: {e}")
        save_state(state)

    def party():
        if subs is None:
            return
        goal = last_goal(subs)
        if "goal" not in state:
            state["goal"] = goal
        elif goal > state["goal"] and "party" in ready:
            post_party(token, ready["party"], goal, subs, role)
            state["goal"] = goal
            log(f"Party for {goal:,} subscribers!")

    def recap():
        base = state.get("recap")
        if base and last_slot(moment, RECAP_DAY, RECAP_HOUR) <= parse_time(base["time"]):
            return
        if base and "recap" not in ready:
            return
        videos = get_all_videos(api_key, uploads)
        if base:
            post_recap(token, ready["recap"], base, subs, views, videos, moment, history)
            log("Posted the weekly recap.")
        state["recap"] = snapshot(subs, views, videos, moment)

    def poll():
        if "poll" not in state:
            state["poll"] = moment.isoformat()
        if last_slot(moment, POLL_DAY, POLL_HOUR) <= parse_time(state["poll"]) or "poll" not in ready:
            return
        posted = post_poll(token, ready["poll"], get_all_videos(api_key, uploads), moment)
        state["poll"] = moment.isoformat()
        log("Posted the weekly poll." if posted else "Not enough videos for a poll.")

    threads = {}   # fetched once per run, for the comment wall and the fan answers

    def newest():
        if not threads:
            threads.update(newest_threads(api_key, yt_channel))
        return threads

    def comments():
        if "comments" not in ready:
            state.pop("comments", None)  # starts fresh when it's turned on, without old comments flooding in
            return
        found = read_comments(newest())
        if "comments" not in state:
            state["comments"] = {"since": moment.isoformat(), "seen": [], "top": moment.isoformat()}
            log("Comment wall is on. New comments from now on get posted.")
            return
        memory = state["comments"]
        since, seen = parse_time(memory["since"]), set(memory["seen"])
        new = [c for c in reversed(found) if c["id"] not in seen and parse_time(c["published"]) > since]
        show = [c for c in new if c["author_id"] != yt_channel and not is_blocked(c)]
        skipped = {c["id"] for c in new} - {c["id"] for c in show}
        memory["seen"] = (memory["seen"] + sorted(skipped))[-300:]
        for i, c in enumerate(show[:MAX_COMMENTS]):   # each in its own message, so it can be replied to
            if i:
                time.sleep(1.1)                       # Discord takes 5 messages per 5 seconds
            post_comments(token, ready["comments"], api_key, [c])
            memory["seen"] = (memory["seen"] + [c["id"]])[-300:]
            save_state(state)
            log("Posted a new comment.")

    def answers():
        if "comments" not in ready:
            state.pop("answers", None)
            return
        memory = state.setdefault("answers", {"since": moment.isoformat(), "seen": {}, "counts": {}})
        since = max(parse_time(memory["since"]), moment - timedelta(days=3))
        found, counts = answers_to_us(api_key, yt_channel, newest(), memory["counts"])
        new = [c for c in found if c["id"] not in memory["seen"] and parse_time(c["published"]) > since and not is_blocked(c)]
        for i, c in enumerate(new[:MAX_COMMENTS]):
            time.sleep(1.1 if i else .5)
            post_comments(token, ready["comments"], api_key, [c])
            memory["seen"][c["id"]] = c["published"]
            save_state(state)
            log("Posted a fan's answer.")
        if len(new) <= MAX_COMMENTS:
            memory["counts"].update(counts)
        if new:   # forget what is too old to come up again
            memory["seen"] = {i: t for i, t in memory["seen"].items() if parse_time(t) > since}

    def question():
        if "question" not in ready or moment.astimezone(RIYADH).hour < QUESTION_HOUR:
            return
        memory = state.get("question", {"day": "", "next": 0})
        if memory["day"] == today.isoformat():
            return
        if memory["day"] and memory.get("best") != memory["day"]:
            memory["best"] = memory["day"]   # one try, so a problem here never holds up the new question
            state["question"] = memory
            save_state(state)
            try:
                asked_on = datetime.fromisoformat(memory["day"]).replace(tzinfo=RIYADH)
                best = best_answer(token, server["server"], ready["question"], asked_on, blocked_message)
                if best:
                    asked, answer, people = best
                    post_best_answer(token, ready["question"], server["server"], asked, answer, clean_comment(answer["content"]), people)
                log("Posted the best answer." if best else "No answer to the last question got a reaction.")
            except DiscordError as e:
                problems.append(f"best answer: Discord said {e.status}: {e.body[:200]}")
        state["question"] = {"day": today.isoformat(), "best": memory.get("best", ""), "next": post_question(token, ready["question"], today, memory["next"])}
        log("Posted the question of the day.")

    def guess():
        if "guess" not in ready:
            return
        memory = state.setdefault("guess", {"time": moment.isoformat(), "used": []})
        game = memory.get("open")
        if game and moment >= parse_time(game["answer_at"]):
            post_answer(token, game["channel"], game)
            del memory["open"]
            save_state(state)
            log("Posted the answer to Guess the video.")
        slot = max(last_slot(moment, day, GUESS_HOUR) for day in GUESS_DAYS)
        if memory.get("open") or slot <= parse_time(memory["time"]):
            return
        game = post_guess(token, ready["guess"], get_all_videos(api_key, uploads), memory["used"], slot.isoformat())
        if game:
            memory["open"] = dict(game, channel=ready["guess"], answer_at=(moment + timedelta(hours=24)).isoformat())
            memory["used"] = (memory["used"] + [game["video"]])[-60:]
        memory["time"] = moment.isoformat()
        log("Posted a Guess the video." if game else "Not enough different videos for Guess the video.")

    def clip():
        if "clip" not in ready or "fan clips" not in ready:
            return
        if last_slot(moment, CLIP_DAY, CLIP_HOUR) <= parse_time(state.setdefault("clip", moment.isoformat())):
            return
        best = best_clip(token, server["server"], ready["fan clips"], moment)
        if best:
            post_clip(token, ready["clip"], server["server"], ready["fan clips"], *best)
        state["clip"] = moment.isoformat()
        log("Posted the fan clip of the week." if best else "No fan clip with reactions this week.")

    def replies():
        if "replies" not in ready or not login():
            state.pop("replies", None)
            return
        sent = send_replies(token, server["server"], ready["replies"], yt_channel, state.setdefault("replies", {}),
                            moment, lambda: save_state(state))
        if sent:
            log(f"Answered {sent} comment(s) on YouTube.")

    def top():
        memory = state.get("comments")
        if "comments" not in ready or not memory:
            return
        if last_slot(moment, RECAP_DAY, RECAP_HOUR) <= parse_time(memory.setdefault("top", moment.isoformat())):
            return
        best = top_comments(api_key, yt_channel, moment)
        if best:
            post_comments(token, ready["comments"], api_key, best, top=True)
        memory["top"] = moment.isoformat()
        log(f"Posted the top {len(best)} comment(s) of the week." if best else "No liked comments this week.")

    def video_goals():
        first = "video_goals" not in state
        if not first and (moment.minute >= 5 or "video" not in ready):
            return  # once an hour is enough, and it saves YouTube quota
        videos = get_all_videos(api_key, uploads)
        if first:
            state["video_goals"] = {v["id"]: view_goal(v["views"]) for v in videos if view_goal(v["views"])}
            return
        memory, posted = state["video_goals"], 0
        for v in videos:
            goal = view_goal(v["views"])
            if goal > memory.get(v["id"], 0) and posted < 5:
                post_video_goal(token, ready["video"], v, goal)
                memory[v["id"]] = goal
                save_state(state)
                posted += 1
                log(f"{v['title']!r} passed {goal:,} views.")

    def birthday():
        if state.get("birthday") == today.isoformat() or moment.astimezone(RIYADH).hour < BIRTHDAY_HOUR or "birthday" not in ready:
            return
        found = birthdays(get_all_videos(api_key, uploads), today)
        if found:
            post_birthdays(token, ready["birthday"], found)
            log(f"Posted {len(found)} video birthday(s).")
        state["birthday"] = today.isoformat()

    def fans():
        end = month_start(moment)
        month = end.strftime("%Y-%m")
        if "fans" not in state:
            state["fans"] = month
        if state["fans"] == month or moment < end + timedelta(hours=FANS_HOUR) or "fans" not in ready:
            return
        start = month_start(end - timedelta(days=1))
        best = top_fans(get_comments(api_key, yt_channel, since=start), yt_channel, start, end)
        if best:
            post_fans(token, ready["fans"], best, start)
        state["fans"] = month
        log("Posted the fans of the month." if best else "No regular commenters last month.")

    def month():
        end = month_start(moment)
        name = end.strftime("%Y-%m")
        base = state.setdefault("month", {"name": name, "views": views, "time": moment.isoformat()})
        if base["name"] == name or moment < end + timedelta(hours=FANS_HOUR) or "month" not in ready:
            return
        post_month(token, ready["month"], month_data(month_start(end - timedelta(days=1)), end, base, history, subs, views,
                                                     get_all_videos(api_key, uploads)))
        state["month"] = {"name": name, "views": views, "time": moment.isoformat()}
        log("Posted the monthly report.")

    if history != load_state(HISTORY_FILE):
        save_state(history, HISTORY_FILE)
    for feature, job in (("video milestones", video_goals), ("video birthdays", birthday), ("monthly report", month), ("fans", fans), ("party", party), ("recap", recap), ("poll", poll), ("comments", comments), ("fan answers", answers), ("top comments", top), ("YouTube replies", replies),
                         ("question of the day", question), ("guess the video", guess), ("fan clip", clip)):
        attempt(feature, job)
    for p in problems:
        warn(p + " (will try again next run)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
