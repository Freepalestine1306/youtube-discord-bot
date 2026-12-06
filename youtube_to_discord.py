#!/usr/bin/env python3
"""
YouTube -> Discord upload notifier.

Checks a YouTube channel for new uploads and posts each one to a Discord
channel through a webhook. Built to run on a schedule with GitHub Actions,
but it runs anywhere Python 3.8+ is installed. Standard library only, so
there is nothing to install.

Settings (environment variables):
  YOUTUBE_CHANNEL_ID   required  The channel ID (starts with "UC", 24 characters)
  DISCORD_WEBHOOK_URL  required  Webhook URL from the Discord channel's settings
  YOUTUBE_API_KEY      optional  YouTube Data API v3 key. More reliable than
                                 the public RSS feed, which sometimes hiccups.
  DISCORD_PING         optional  Who to ping, e.g. "@everyone" or "<@&ROLE_ID>"
  MESSAGE_VIDEO        optional  Message for normal videos (see placeholders)
  MESSAGE_SHORT        optional  Message for Shorts (see placeholders)
  BOT_NAME             optional  Name the message is posted under
  TEST_POST            optional  "true" = post the newest upload once, as a test
  STATE_FILE           optional  Where posted video IDs are kept (seen_videos.json)
  MAX_AGE_HOURS        optional  Never announce uploads older than this (48)

Placeholders for the message templates: {ping} {channel} {title} {url}
Type \\n in a template for a new line.

Run once:            python3 youtube_to_discord.py
Keep running (PC):   python3 youtube_to_discord.py --loop 10     (checks every 10 min)
"""

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

FEED_URL = "https://www.youtube.com/feeds/videos.xml?channel_id={cid}"
API_URL = "https://www.googleapis.com/youtube/v3/playlistItems"
SHORTS_URL = "https://www.youtube.com/shorts/{vid}"
WATCH_URL = "https://www.youtube.com/watch?v={vid}"

BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
# Discord rejects the default Python user agent, so the bot names itself.
BOT_UA = "DiscordBot (https://github.com, 1.0) youtube-to-discord"

DEFAULT_VIDEO = "{ping} 🎬 **{channel}** just uploaded a new video!\n**{title}**\n{url}"
DEFAULT_SHORT = "{ping} ⚡ New Short from **{channel}**!\n**{title}**\n{url}"

KEEP_IDS = 300          # how many posted video IDs to remember
MAX_POSTS_PER_RUN = 10  # safety cap so a glitch can never flood the channel

NS = {
    "a": "http://www.w3.org/2005/Atom",
    "yt": "http://www.youtube.com/xml/schemas/2015",
}


def log(msg):
    print(msg, flush=True)


def env(name, default=""):
    return (os.environ.get(name) or default).strip()


def parse_time(text):
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        return None


def http_get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def with_retries(fn, what, tries=3, wait=5):
    for attempt in range(1, tries + 1):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001 - any failure means "try again"
            log(f"  {what} failed (try {attempt}/{tries}): {e}")
            if attempt < tries:
                time.sleep(wait * attempt)
    return None


# ---------------------------------------------------------------- reading YouTube

def parse_feed(xml_bytes):
    """Turn the channel's RSS (Atom) feed into a list of videos."""
    root = ET.fromstring(xml_bytes)
    if not root.tag.endswith("feed"):
        raise ValueError("response was not a YouTube feed")
    channel = (root.findtext("a:title", default="", namespaces=NS) or "").strip()
    videos = []
    for entry in root.findall("a:entry", NS):
        vid = entry.findtext("yt:videoId", default="", namespaces=NS).strip()
        if not vid:
            continue
        videos.append({
            "id": vid,
            "title": (entry.findtext("a:title", default="", namespaces=NS) or "").strip(),
            "published": parse_time(entry.findtext("a:published", default="", namespaces=NS)),
            "channel": (entry.findtext("a:author/a:name", default="", namespaces=NS) or channel).strip(),
        })
    return videos


def fetch_rss(cid):
    return parse_feed(http_get(FEED_URL.format(cid=cid)))


def fetch_api(cid, key):
    """Read the channel's uploads playlist with the YouTube Data API (1 quota unit)."""
    query = urllib.parse.urlencode({
        "part": "snippet,contentDetails,status",
        "playlistId": "UU" + cid[2:],  # every channel's uploads playlist
        "maxResults": 15,
        "key": key,
    })
    try:
        data = json.loads(http_get(f"{API_URL}?{query}"))
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = json.loads(e.read()).get("error", {}).get("message", "")
        except Exception:  # noqa: BLE001
            pass
        raise RuntimeError(f"YouTube API HTTP {e.code} {detail}".strip()) from None
    videos = []
    for item in data.get("items", []):
        if item.get("status", {}).get("privacyStatus", "public") != "public":
            continue
        sn, cd = item.get("snippet", {}), item.get("contentDetails", {})
        vid = cd.get("videoId") or sn.get("resourceId", {}).get("videoId")
        if not vid:
            continue
        videos.append({
            "id": vid,
            "title": sn.get("title", "").strip(),
            "published": parse_time(cd.get("videoPublishedAt") or sn.get("publishedAt")),
            "channel": (sn.get("videoOwnerChannelTitle") or sn.get("channelTitle") or "").strip(),
        })
    return videos


def get_uploads(cid, api_key):
    """Latest uploads, or None if YouTube couldn't be read this time."""
    if api_key:
        videos = with_retries(lambda: fetch_api(cid, api_key), "YouTube API")
        if videos is not None:
            return videos
        log("  Falling back to the RSS feed.")
    return with_retries(lambda: fetch_rss(cid), "YouTube RSS feed")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def is_short(vid):
    """youtube.com/shorts/<id> answers 200 for a Short and redirects for a normal video."""
    opener = urllib.request.build_opener(_NoRedirect)
    for method in ("HEAD", "GET"):
        req = urllib.request.Request(SHORTS_URL.format(vid=vid), method=method,
                                     headers={"User-Agent": BROWSER_UA})
        try:
            with opener.open(req, timeout=15) as resp:
                return resp.status == 200
        except urllib.error.HTTPError as e:
            if e.code == 405 and method == "HEAD":
                continue
            return False
        except Exception:  # noqa: BLE001 - can't tell, call it a normal video
            return False
    return False


# ---------------------------------------------------------------- Discord

def render(template, **values):
    text = template.replace("\\n", "\n")
    for key, value in values.items():
        text = text.replace("{" + key + "}", value)
    return text.strip()


def allowed_mentions(ping):
    parse = []
    if "@everyone" in ping or "@here" in ping:
        parse.append("everyone")
    if "<@&" in ping:
        parse.append("roles")
    elif "<@" in ping:
        parse.append("users")
    return {"parse": parse}


def post_discord(webhook, content, ping="", username=""):
    payload = {"content": content[:2000], "allowed_mentions": allowed_mentions(ping)}
    if username:
        payload["username"] = username
    body = json.dumps(payload).encode()
    for attempt in range(1, 4):
        req = urllib.request.Request(webhook, data=body, method="POST", headers={
            "Content-Type": "application/json", "User-Agent": BOT_UA})
        try:
            with urllib.request.urlopen(req, timeout=20):
                return True
        except urllib.error.HTTPError as e:
            raw = e.read()
            if e.code == 429:  # rate limited: wait as told, then retry
                try:
                    wait = float(json.loads(raw).get("retry_after", 2))
                except Exception:  # noqa: BLE001
                    wait = 2
                time.sleep(min(wait, 30))
                continue
            if e.code >= 500:
                log(f"  Discord HTTP {e.code} (try {attempt}/3)")
                time.sleep(3 * attempt)
                continue
            log(f"  Discord refused the message: HTTP {e.code} {raw[:300].decode(errors='replace')}")
            if e.code in (401, 404):
                log("  -> The webhook URL is wrong or the webhook was deleted. Make a new one.")
            return False
        except Exception as e:  # noqa: BLE001
            log(f"  Couldn't reach Discord (try {attempt}/3): {e}")
            time.sleep(3 * attempt)
    return False


# ---------------------------------------------------------------- memory

def load_state(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return {"initialized": bool(data.get("initialized")), "seen": list(data.get("seen", []))}
    except FileNotFoundError:
        return {"initialized": False, "seen": []}
    except (ValueError, OSError) as e:
        log(f"  Couldn't read {path} ({e}); starting fresh.")
        return {"initialized": False, "seen": []}


def save_state(path, state):
    state["seen"] = state["seen"][-KEEP_IDS:]
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
        f.write("\n")
    os.replace(tmp, path)


# ---------------------------------------------------------------- main

def announce(video, webhook, ping, bot_name, templates):
    short = is_short(video["id"])
    url = (SHORTS_URL if short else WATCH_URL).format(vid=video["id"])
    text = render(templates["short" if short else "video"], ping=ping,
                  channel=video["channel"] or "The channel", title=video["title"], url=url)
    kind = "Short" if short else "video"
    log(f"  Posting {kind}: {video['title']} ({url})")
    return post_discord(webhook, text, ping=ping, username=bot_name)


def run_once():
    cid = env("YOUTUBE_CHANNEL_ID")
    webhook = env("DISCORD_WEBHOOK_URL")
    missing = [n for n, v in (("YOUTUBE_CHANNEL_ID", cid), ("DISCORD_WEBHOOK_URL", webhook)) if not v]
    if missing:
        log(f"Missing setting(s): {', '.join(missing)}. See README.md.")
        return 1
    if not (cid.startswith("UC") and len(cid) == 24):
        log(f"'{cid}' doesn't look like a channel ID. It starts with UC and is 24 characters "
            "long (a handle like @name won't work). See README.md for how to find it.")
        return 1

    ping = env("DISCORD_PING")
    bot_name = env("BOT_NAME")
    templates = {"video": env("MESSAGE_VIDEO", DEFAULT_VIDEO),
                 "short": env("MESSAGE_SHORT", DEFAULT_SHORT)}
    state_path = env("STATE_FILE", "seen_videos.json")
    try:
        max_age = timedelta(hours=float(env("MAX_AGE_HOURS", "48")))
    except ValueError:
        max_age = timedelta(hours=48)

    log(f"Checking channel {cid} ...")
    videos = get_uploads(cid, env("YOUTUBE_API_KEY"))
    if videos is None:
        log("Couldn't read the channel this time (YouTube's feed sometimes hiccups). "
            "Nothing was missed; the next run will pick it up.")
        return 0

    if env("TEST_POST").lower() in ("1", "true", "yes"):
        if not videos:
            log("Test: the channel has no public videos to post yet.")
            return 0
        newest = max(videos, key=lambda v: v["published"] or datetime.min.replace(tzinfo=timezone.utc))
        log("Test post (does not change what the bot remembers):")
        return 0 if announce(newest, webhook, ping, bot_name, templates) else 1

    state = load_state(state_path)
    if not state["initialized"]:
        state = {"initialized": True, "seen": [v["id"] for v in videos]}
        save_state(state_path, state)
        log(f"First run: noted the {len(videos)} existing video(s) without posting them. "
            "From now on every new upload goes to Discord.")
        return 0

    seen = set(state["seen"])
    new = [v for v in videos if v["id"] not in seen]
    if not new:
        log("No new uploads.")
        return 0

    now = datetime.now(timezone.utc)
    new.sort(key=lambda v: v["published"] or now)  # oldest first, so Discord reads in order
    if len(new) > MAX_POSTS_PER_RUN:
        skipped = new[:-MAX_POSTS_PER_RUN]
        log(f"  {len(new)} new at once; only posting the newest {MAX_POSTS_PER_RUN}.")
        state["seen"].extend(v["id"] for v in skipped)
        new = new[-MAX_POSTS_PER_RUN:]

    failed = False
    for video in new:
        if video["published"] and now - video["published"] > max_age:
            log(f"  Skipping old video (published {video['published']:%Y-%m-%d}): {video['title']}")
            state["seen"].append(video["id"])
            continue
        if announce(video, webhook, ping, bot_name, templates):
            state["seen"].append(video["id"])
            save_state(state_path, state)  # save after each post so nothing is posted twice
        else:
            failed = True
            log("  Not marking it as posted; the next run will try again.")
            break
    save_state(state_path, state)
    return 1 if failed else 0


def main(argv):
    if len(argv) >= 2 and argv[1] == "--loop":
        minutes = float(argv[2]) if len(argv) > 2 else 10
        log(f"Running every {minutes:g} minute(s). Press Ctrl+C to stop.")
        while True:
            try:
                run_once()
            except Exception as e:  # noqa: BLE001 - keep the loop alive
                log(f"Unexpected error: {e}")
            time.sleep(minutes * 60)
    return run_once()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
