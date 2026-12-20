#!/usr/bin/env python3
"""
YouTube -> Discord "thank you" bot.

Posts in your #thank-you channel when your YouTube channel gets new
subscribers, when any of your videos gets new likes, and every time your
channel passes another 500 views (500, 1,000, 1,500 ...).

YouTube does not tell bots WHO subscribed or liked, only the totals, so the
posts say how many new subscribers/likes there are and the new total.

Needs (as GitHub secrets/variables, see the workflow file):
  YOUTUBE_API_KEY        free key for the YouTube Data API v3
  YOUTUBE_CHANNEL_ID     your channel ID (starts with UC)
  DISCORD_WEBHOOK_URL    webhook of your #thank-you channel

Optional:
  MESSAGE_SUB    your own text for new subscribers
  MESSAGE_LIKE   your own text for new likes
  MESSAGE_VIEWS  your own text for view milestones
  VIEWS_STEP     post every this many views (default 500)
  BOT_NAME       name shown on the posts
  PICTURE        "big" (default), "small" or "none": the picture on each post
  TEST_POST      "true" = send a test message now, change nothing

Pictures: put thank_you_sub.png, thank_you_like.png and thank_you_views.png
in the main folder of the repo. The bot shows them on its posts (the repo must be public). If a
picture is missing, that post just goes without one.

Placeholders you can use in MESSAGE_SUB:
  {new} {s} {total} {channel}
Placeholders you can use in MESSAGE_LIKE:
  {new} {s} {likes} {video} {title} {url} {channel}
Placeholders you can use in MESSAGE_VIEWS:
  {extra} {milestone} {views} {channel}
({video} is the video's title as a link. {s} becomes "s" when the number is
more than 1. Type \\n for a new line.)

Standard library only, so there is nothing to install.
"""

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

API_BASE = os.environ.get("YOUTUBE_API_BASE", "https://www.googleapis.com/youtube/v3/")
STATE_FILE = os.environ.get("STATE_FILE", "thank_you_state.json")

DEFAULT_SUB = "🎉 +{new} new subscriber{s}! {channel} is now at **{total}** subscribers. Thank you! ❤️"
DEFAULT_LIKE = "👍 +{new} like{s} on **{video}**! Now at {likes} likes. Thank you! 🙏"

DEFAULT_VIEWS = "👀 Thank you for giving me an extra {extra} views! {channel} just passed **{milestone}** views! 🎉"

SUB_PICTURE = "thank_you_sub.png"
LIKE_PICTURE = "thank_you_like.png"
VIEWS_PICTURE = "thank_you_views.png"
SUB_COLOR = 0x16AAFA
LIKE_COLOR = 0x43C6FD
VIEWS_COLOR = 0x0A7CC4
DEFAULT_VIEWS_STEP = 500

# A video that YouTube shows us for the first time counts its likes from 0
# if it was published within this many hours (so likes on a brand-new upload
# get thanked). Older videos we haven't seen before are just counted quietly.
NEW_VIDEO_HOURS = 24

MAX_PAGES = 20          # up to 1,000 videos
DISCORD_LIMIT = 1900    # Discord allows 2,000 characters per message
MAX_MESSAGES = 10       # never post more than this many messages in one run


def log(msg):
    print(msg, flush=True)


def env(name, default=""):
    value = os.environ.get(name)
    if value is None or not value.strip():
        return default
    return value.strip()


def fill(template, **values):
    """Fill {placeholders} without crashing on other { } in the text."""
    text = template.replace("\\n", "\n")
    for key, value in values.items():
        text = text.replace("{" + key + "}", str(value))
    return text


def escape_markdown(text):
    for ch in ("\\", "*", "_", "~", "`", "|", ">", "[", "]"):
        text = text.replace(ch, "\\" + ch)
    return text


def picture_url(filename):
    """Public link to a picture in this GitHub repo, or None if it isn't there."""
    repo = env("GITHUB_REPOSITORY")
    if not repo or not os.path.exists(filename):
        return None
    branch = env("GITHUB_REF_NAME", "main")
    base = env("PICTURE_BASE_URL", f"https://raw.githubusercontent.com/{repo}/{branch}/")
    return base + urllib.parse.quote(filename)


def milestone_of(views, step):
    """The last step passed: 1,234 views with a step of 500 -> 1,000."""
    if views is None:
        return None
    return (views // step) * step


def video_link(title, url, as_embed):
    # In a normal message, <...> stops Discord from adding a big video preview.
    return f"[{title}]({url})" if as_embed else f"[{title}](<{url}>)"


# ---------------------------------------------------------------- YouTube

def api_get(endpoint, api_key, **params):
    params["key"] = api_key
    url = API_BASE + endpoint + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "youpepsi-thank-you-bot"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        reason = ""
        try:
            reason = json.loads(body)["error"]["message"]
        except Exception:  # noqa: BLE001
            reason = body[:300]
        raise RuntimeError(f"YouTube said {e.code}: {reason}") from None


def get_channel(api_key, channel_id):
    data = api_get("channels", api_key, part="snippet,statistics,contentDetails", id=channel_id)
    items = data.get("items") or []
    if not items:
        raise RuntimeError(f"YouTube found no channel with the ID {channel_id!r}. Check YOUTUBE_CHANNEL_ID.")
    ch = items[0]
    stats = ch.get("statistics", {})
    subs = None
    if not stats.get("hiddenSubscriberCount") and "subscriberCount" in stats:
        subs = int(stats["subscriberCount"])
    views = int(stats["viewCount"]) if "viewCount" in stats else None
    return {
        "title": ch.get("snippet", {}).get("title", "The channel"),
        "subscribers": subs,
        "views": views,
        "uploads": ch.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads"),
    }


def get_video_ids(api_key, uploads_playlist):
    ids, page_token = [], None
    for _ in range(MAX_PAGES):
        params = {"part": "contentDetails", "playlistId": uploads_playlist, "maxResults": 50}
        if page_token:
            params["pageToken"] = page_token
        data = api_get("playlistItems", api_key, **params)
        for item in data.get("items", []):
            vid = item.get("contentDetails", {}).get("videoId")
            if vid and vid not in ids:
                ids.append(vid)
        page_token = data.get("nextPageToken")
        if not page_token:
            break
    return ids


def get_videos(api_key, video_ids):
    videos = {}
    for i in range(0, len(video_ids), 50):
        chunk = video_ids[i:i + 50]
        data = api_get("videos", api_key, part="snippet,statistics", id=",".join(chunk))
        for item in data.get("items", []):
            stats = item.get("statistics", {})
            if "likeCount" not in stats:  # likes hidden on this video
                continue
            snippet = item.get("snippet", {})
            videos[item["id"]] = {
                "likes": int(stats["likeCount"]),
                "title": snippet.get("title", "your video"),
                "published": snippet.get("publishedAt", ""),
            }
    return videos


def is_recent(published, hours=NEW_VIDEO_HOURS):
    try:
        when = datetime.fromisoformat(published.replace("Z", "+00:00"))
    except ValueError:
        return False
    return datetime.now(timezone.utc) - when < timedelta(hours=hours)


# ---------------------------------------------------------------- Discord

def make_embed(text, color, picture=None, size="big"):
    embed = {"description": text, "color": color}
    if picture and size == "big":
        embed["image"] = {"url": picture}
    elif picture and size == "small":
        embed["thumbnail"] = {"url": picture}
    return embed


def post_discord(webhook, content, bot_name="", embeds=None):
    payload = {"content": content, "allowed_mentions": {"parse": []}}
    if embeds:
        payload["embeds"] = embeds
    if bot_name:
        payload["username"] = bot_name
    body = json.dumps(payload).encode("utf-8")
    for attempt in range(3):
        req = urllib.request.Request(
            webhook, data=body, method="POST",
            headers={"Content-Type": "application/json", "User-Agent": "youpepsi-thank-you-bot"},
        )
        try:
            with urllib.request.urlopen(req, timeout=30):
                return True
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 2:
                try:
                    wait = float(json.loads(e.read().decode()).get("retry_after", 2))
                except Exception:  # noqa: BLE001
                    wait = 2
                time.sleep(min(wait, 30) + 0.5)
                continue
            log(f"Discord refused the message ({e.code}). Check THANK_YOU_WEBHOOK_URL.")
            return False
        except urllib.error.URLError as e:
            log(f"Could not reach Discord: {e.reason}")
            if attempt < 2:
                time.sleep(3)
                continue
            return False
    return False


def chunk_lines(lines, limit=DISCORD_LIMIT):
    """Join lines into as few Discord messages as possible."""
    messages, current = [], ""
    for line in lines:
        line = line[:limit]
        if current and len(current) + 1 + len(line) > limit:
            messages.append(current)
            current = line
        else:
            current = f"{current}\n{line}" if current else line
    if current:
        messages.append(current)
    return messages


# ---------------------------------------------------------------- state

def load_state(path):
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        log(f"{path} was unreadable, starting fresh.")
    return None


def save_state(path, state):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, sort_keys=True)
        f.write("\n")


# ---------------------------------------------------------------- main

def main():
    api_key = env("YOUTUBE_API_KEY")
    channel_id = env("YOUTUBE_CHANNEL_ID")
    webhook = env("DISCORD_WEBHOOK_URL")
    bot_name = env("BOT_NAME")
    sub_template = env("MESSAGE_SUB", DEFAULT_SUB)
    like_template = env("MESSAGE_LIKE", DEFAULT_LIKE)
    views_template = env("MESSAGE_VIEWS", DEFAULT_VIEWS)
    try:
        views_step = max(1, int(env("VIEWS_STEP", str(DEFAULT_VIEWS_STEP))))
    except ValueError:
        views_step = DEFAULT_VIEWS_STEP
    test_post = env("TEST_POST").lower() == "true"
    size = env("PICTURE", "big").lower()
    if size not in ("big", "small", "none"):
        size = "big"
    sub_pic = like_pic = views_pic = None
    if size != "none":
        sub_pic, like_pic = picture_url(SUB_PICTURE), picture_url(LIKE_PICTURE)
        views_pic = picture_url(VIEWS_PICTURE)
        for name, url in ((SUB_PICTURE, sub_pic), (LIKE_PICTURE, like_pic), (VIEWS_PICTURE, views_pic)):
            if not url:
                log(f"No picture called {name} in the repo, so those posts go without one.")
    as_embed = size != "none"

    missing = [n for n, v in (("YOUTUBE_API_KEY", api_key),
                              ("YOUTUBE_CHANNEL_ID", channel_id),
                              ("THANK_YOU_WEBHOOK_URL", webhook)) if not v]
    if missing:
        log("Missing setting(s): " + ", ".join(missing) + ". Add them in Settings -> Secrets and variables -> Actions.")
        return 1

    try:
        channel = get_channel(api_key, channel_id)
        videos = {}
        if channel["uploads"]:
            videos = get_videos(api_key, get_video_ids(api_key, channel["uploads"]))
    except (RuntimeError, urllib.error.URLError, TimeoutError, ValueError) as e:
        log(f"Could not read YouTube this time: {e}")
        return 1

    name = channel["title"]
    log(f"{name}: {channel['subscribers']} subscribers, {channel['views']} views, {len(videos)} videos with public likes.")

    if test_post:
        subs = channel["subscribers"]
        text = f"✅ The thank-you bot is connected! {name} has **{subs if subs is not None else 'hidden'}** subscribers right now."
        embeds = None
        if as_embed:
            embeds = [
                make_embed("This is how a new subscriber will look 🎉", SUB_COLOR, sub_pic, size),
                make_embed("This is how new likes will look 👍", LIKE_COLOR, like_pic, size),
                make_embed(f"This is how every extra {views_step:,} views will look 👀", VIEWS_COLOR, views_pic, size),
            ]
        ok = post_discord(webhook, text, bot_name, embeds)
        log("Test message sent." if ok else "Test message failed.")
        return 0 if ok else 1

    state = load_state(STATE_FILE)
    if state is None:
        save_state(STATE_FILE, {
            "subscribers": channel["subscribers"],
            "likes": {vid: v["likes"] for vid, v in videos.items()},
            "views_milestone": milestone_of(channel["views"], views_step),
        })
        log("First run: saved your current counts. From now on, new subscribers and likes get posted.")
        return 0

    old_likes = state.get("likes", {}) or {}
    new_state = {"subscribers": state.get("subscribers"), "likes": dict(old_likes),
                 "views_milestone": state.get("views_milestone")}
    failed = False

    # --- subscribers
    old_subs, subs = state.get("subscribers"), channel["subscribers"]
    if subs is not None:
        if old_subs is not None and subs > old_subs:
            gained = subs - old_subs
            text = fill(sub_template, new=gained, s="" if gained == 1 else "s", total=subs, channel=name)
            log(f"+{gained} subscriber(s), now {subs}.")
            if as_embed:
                sent = post_discord(webhook, "", bot_name, [make_embed(text, SUB_COLOR, sub_pic, size)])
            else:
                sent = post_discord(webhook, text, bot_name)
            if sent:
                new_state["subscribers"] = subs
            else:
                failed = True
        else:
            new_state["subscribers"] = subs  # first count, no change, or someone unsubscribed

    # --- views: one post each time the channel passes another step (500, 1,000 ...)
    views, old_ms = channel["views"], state.get("views_milestone")
    reached = milestone_of(views, views_step)
    views_posted = False
    if reached is not None:
        if old_ms is None:
            new_state["views_milestone"] = reached  # first time: just remember where we are
        elif reached > old_ms:
            text = fill(views_template, extra=f"{reached - old_ms:,}", milestone=f"{reached:,}",
                        views=f"{views:,}", channel=name)
            log(f"Passed {reached:,} views (now {views:,}).")
            if as_embed:
                sent = post_discord(webhook, "", bot_name, [make_embed(text, VIEWS_COLOR, views_pic, size)])
            else:
                sent = post_discord(webhook, text, bot_name)
            if sent:
                new_state["views_milestone"] = reached
                views_posted = True
            else:
                failed = True
        # if views went down (YouTube removed some), keep the old milestone so it isn't thanked twice

    # --- likes
    lines, like_updates = [], {}
    for vid, v in videos.items():
        if vid in old_likes:
            before = old_likes[vid]
        elif is_recent(v["published"]):
            before = 0
        else:
            like_updates[vid] = v["likes"]  # older video we haven't seen yet: just count it
            continue
        like_updates[vid] = v["likes"]
        gained = v["likes"] - before
        if gained > 0:
            lines.append(fill(
                like_template, new=gained, s="" if gained == 1 else "s", likes=v["likes"],
                video=video_link(escape_markdown(v["title"]), f"https://youtu.be/{vid}", as_embed),
                title=escape_markdown(v["title"]), url=f"https://youtu.be/{vid}", channel=name,
            ))
            log(f"+{gained} like(s) on {v['title']!r}, now {v['likes']}.")

    messages = chunk_lines(lines)[:MAX_MESSAGES]
    if as_embed:
        likes_ok = all(post_discord(webhook, "", bot_name, [make_embed(m, LIKE_COLOR, like_pic, size)])
                       for m in messages)
    else:
        likes_ok = all(post_discord(webhook, m, bot_name) for m in messages)
    if likes_ok:
        # keep only videos that still exist, so the file stays small
        new_state["likes"] = {vid: like_updates[vid] for vid in like_updates}
    else:
        failed = True
        log("Will try the likes again next run.")

    if not lines and subs == old_subs and not views_posted:
        log("Nothing new.")
    save_state(STATE_FILE, new_state)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
