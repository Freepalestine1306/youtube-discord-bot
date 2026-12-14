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
  DISCORD_WEBHOOK_URL_2 ... DISCORD_WEBHOOK_URL_20
                       optional  Webhooks for more Discord channels or servers. Each
                                 one has its own memory, so a new one never gets old
                                 videos. Just add the secret; no file changes needed.
  DISCORD_PING_2 ... DISCORD_PING_20
                       optional  Who to ping in each of those. Empty = same as
                                 DISCORD_PING; "none" = ping nobody there.
  MESSAGE_VIDEO        optional  Message for normal videos (see placeholders)
  MESSAGE_SHORT        optional  Message for Shorts (see placeholders)
  BOT_NAME             optional  Name the message is posted under
  TEST_POST            optional  "true" = post the newest upload once, as a test
  STATE_FILE           optional  Where posted video IDs are kept (seen_videos.json)
  MAX_AGE_HOURS        optional  Never announce uploads older than this (48)
  CHANNELS_FILE        optional  Per-channel settings file (channels.json): pings, and
                                 "rocket_league", which sends Rocket League uploads to a
                                 different webhook instead of one chosen channel

Placeholders for the message templates: {ping} {channel} {title} {url}
Type \\n in a template for a new line.

Run once:            python3 youtube_to_discord.py
Keep running (PC):   python3 youtube_to_discord.py --loop 10     (checks every 10 min)
"""

import functools
import json
import os
import re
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
MAX_CHANNELS = 20       # DISCORD_WEBHOOK_URL plus _2 ... _20

NS = {
    "a": "http://www.w3.org/2005/Atom",
    "yt": "http://www.youtube.com/xml/schemas/2015",
    "media": "http://search.yahoo.com/mrss/",
}


def log(msg):
    print(msg, flush=True)


_EXTRA = None


def _extra_settings():
    """Every repo secret and variable, passed in by the workflow as JSON
    (ALL_SECRETS / ALL_VARS), so new channels need only a new secret."""
    global _EXTRA
    if _EXTRA is None:
        _EXTRA = {}
        for source in ("ALL_VARS", "ALL_SECRETS"):
            try:
                data = json.loads(os.environ.get(source) or "{}")
            except ValueError:
                continue
            if isinstance(data, dict):
                _EXTRA.update({str(k).upper(): str(v) for k, v in data.items() if v is not None})
    return _EXTRA


def env(name, default=""):
    return (os.environ.get(name) or _extra_settings().get(name.upper()) or default).strip()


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
            "description": (entry.findtext("media:group/media:description", default="",
                                           namespaces=NS) or "").strip(),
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
            "description": (sn.get("description") or "").strip(),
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


@functools.lru_cache(maxsize=256)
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
    """seen = what server 1 has been sent; targets = the same list for servers 2 and 3."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        targets = data.get("targets") if isinstance(data.get("targets"), dict) else {}
        state = {"initialized": bool(data.get("initialized")), "seen": list(data.get("seen", [])),
                 "targets": {str(k): list(v) for k, v in targets.items()}}
        if data.get("rocket_league_test"):
            state["rocket_league_test"] = str(data["rocket_league_test"])
        if data.get("channel_test"):
            state["channel_test"] = str(data["channel_test"])
        return state
    except FileNotFoundError:
        return {"initialized": False, "seen": [], "targets": {}}
    except (ValueError, OSError) as e:
        log(f"  Couldn't read {path} ({e}); starting fresh.")
        return {"initialized": False, "seen": [], "targets": {}}


def save_state(path, state):
    # Trim in place: the posting loop keeps hold of these same lists.
    del state["seen"][:-KEEP_IDS]
    targets = state.setdefault("targets", {})
    for key in targets:
        del targets[key][:-KEEP_IDS]
    out = {"initialized": state["initialized"], "seen": state["seen"]}
    if targets:  # only written once there is a second server, so one-server files stay as before
        out["targets"] = targets
    if state.get("rocket_league_test"):
        out["rocket_league_test"] = state["rocket_league_test"]
    if state.get("channel_test"):
        out["channel_test"] = state["channel_test"]
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)
        f.write("\n")
    os.replace(tmp, path)


# ---------------------------------------------------------------- main

def _letters(text):
    return "".join(ch for ch in (text or "").lower() if ch.isalnum())


def is_rocket_league(video):
    """True when the upload is about Rocket League: "Rocket League" or #rocketleague
    in the title, or in the description when the title doesn't say Fortnite."""
    title = _letters(video.get("title"))
    if "rocketleague" in title:
        return True
    if "fortnite" in title:
        return False
    return "rocketleague" in _letters(video.get("description"))


def is_fortnite(video):
    """True when the upload is about Fortnite (title, or description if the title
    names no game). Rocket League wins if both are mentioned."""
    if is_rocket_league(video):
        return False
    if "fortnite" in _letters(video.get("title")):
        return True
    return "fortnite" in _letters(video.get("description"))


def role_ping(video, roles):
    """channels.json "role_pings": the game's role (Fortnite or Rocket League) plus the
    "everything" role (Upload Pings). Uploads about another game ping only "everything"."""
    parts = []
    if is_rocket_league(video):
        parts.append(roles.get("rocket_league", ""))
    elif is_fortnite(video):
        parts.append(roles.get("fortnite", ""))
    parts.append(roles.get("everything", ""))
    return " ".join(p for p in parts if p)


def announce(video, target, bot_name, templates):
    webhook, ping = target["url"], target["ping"]
    if target.get("role_pings"):
        ping = role_ping(video, target["role_pings"])
    if target.get("rocket_league_url") and is_rocket_league(video):
        webhook = target["rocket_league_url"]
        log("  Rocket League upload: posting it in the Rocket League channel instead.")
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

    bot_name = env("BOT_NAME")
    templates = {"video": env("MESSAGE_VIDEO", DEFAULT_VIDEO),
                 "short": env("MESSAGE_SHORT", DEFAULT_SHORT)}
    state_path = env("STATE_FILE", "seen_videos.json")
    try:
        max_age = timedelta(hours=float(env("MAX_AGE_HOURS", "48")))
    except ValueError:
        max_age = timedelta(hours=48)
    targets = get_targets()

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
        results = []
        for t in targets:
            log(f" Server {t['key']}:")
            results.append(announce(newest, t, bot_name, templates))
        return 0 if all(results) else 1

    state = load_state(state_path)
    if not state["initialized"]:
        ids = [v["id"] for v in videos]
        state = {"initialized": True, "seen": ids,
                 "targets": {t["key"]: list(ids) for t in targets if t["key"] != "1"}}
        save_state(state_path, state)
        log(f"First run: noted the {len(videos)} existing video(s) without posting them. "
            "From now on every new upload goes to Discord.")
        return 0

    # A server added later starts from what server 1 has already had, so it never
    # gets old videos, but does get anything new that server 1 is about to get too.
    for t in targets:
        if t["key"] != "1" and t["key"] not in state["targets"]:
            state["targets"][t["key"]] = list(state["seen"])
            log(f"Server {t['key']} is new: it will get every upload from now on (no old videos).")
    save_state(state_path, state)
    rocket_league_test(targets, bot_name, state, state_path)
    channel_test(targets, videos, bot_name, templates, state, state_path)

    now = datetime.now(timezone.utc)
    failed = False
    for t in targets:
        seen_list = state["seen"] if t["key"] == "1" else state["targets"][t["key"]]
        if not post_new(t, seen_list, videos, now, max_age, bot_name, templates, state_path, state):
            failed = True
    return 1 if failed else 0


def get_targets():
    """Channel 1 = DISCORD_WEBHOOK_URL; channels 2-20 = DISCORD_WEBHOOK_URL_2 ... _20.
    DISCORD_PING_n picks who to ping there; empty = same as DISCORD_PING; "none" = nobody."""
    base_ping = env("DISCORD_PING")
    settings = channel_file()
    file_pings = channel_file_pings(settings)
    rocket = rocket_league_route(settings)
    roles = role_pings_settings(settings)
    by_webhook = webhook_pings(settings)
    server_ping = server_ping_settings(settings)
    targets = []
    for n in range(1, MAX_CHANNELS + 1):
        key, suffix = str(n), ("" if n == 1 else f"_{n}")
        if rocket and key == rocket["slot"]:
            continue  # the Rocket League webhook only gets Rocket League uploads (see below)
        url = env("DISCORD_WEBHOOK_URL" + suffix)
        if not url:
            continue
        # A GitHub variable wins, then channels.json, then DISCORD_PING. Channel 1 is the
        # exception: DISCORD_PING is also everyone's default, so channels.json wins there.
        if key == "1":
            ping = file_pings.get("1") or base_ping
        else:
            ping = env("DISCORD_PING" + suffix) or file_pings.get(key) or base_ping
        if ping.lower() == "none":
            ping = ""
        if server_ping and key not in server_ping["except"] and webhook_id(url) not in by_webhook:
            if webhook_server(url) == server_ping["server"]:
                ping = server_ping["ping"]
                log(f"Server {key} is in Discord server {server_ping['server']}: pings {ping}.")
        if webhook_id(url) in by_webhook:
            ping = by_webhook[webhook_id(url)]
            ping = "" if ping.lower() == "none" else ping
        target = {"key": key, "url": url, "ping": ping}
        if rocket and webhook_id(url) == rocket["instead_of"]:
            target["rocket_league_url"] = rocket["url"]
        if roles and key == roles["channel"]:
            target["role_pings"] = roles
        targets.append(target)
    swapped = [t["key"] for t in targets if "rocket_league_url" in t]
    if rocket and not swapped:
        log("  Note: no channel's webhook matches rocket_league.instead_of_webhook_id in "
            "channels.json, so Rocket League uploads go everywhere as usual.")
    elif swapped:
        log(f"Rocket League uploads: server {', '.join(swapped)} gets them in the "
            "Rocket League channel instead.")
    pinged = [t["key"] for t in targets if "role_pings" in t]
    if pinged:
        log(f"Role pings: server {', '.join(pinged)} pings the game's role and Upload Pings "
            "instead of its usual ping.")
    return targets


ROCKET_LEAGUE_TEST_MESSAGE = ("🚗 From now on, new **YouPepsi** Rocket League videos "
                              "will be posted here!")


def rocket_league_test(targets, bot_name, state, state_path):
    """channels.json "rocket_league": {"test": "<label>"} posts one message in the Rocket
    League channel only, once per label (remembered in seen_videos.json), to check the
    webhook works without posting anything in the other channels."""
    settings = channel_file()
    rl = settings.get("rocket_league") if isinstance(settings.get("rocket_league"), dict) else {}
    label = str(rl.get("test", "")).strip()
    if not label or state.get("rocket_league_test") == label:
        return
    route = rocket_league_route(settings)
    if not route or not any("rocket_league_url" in t for t in targets):
        log("Rocket League test: not set up yet (secret missing or webhook ID not matched).")
        return
    if post_discord(route["url"], ROCKET_LEAGUE_TEST_MESSAGE, username=bot_name):
        state["rocket_league_test"] = label
        save_state(state_path, state)
        log("Rocket League test: message posted in the Rocket League channel.")
    else:
        log("Rocket League test: Discord refused the message; check DISCORD_WEBHOOK_URL_10.")


def channel_test(targets, videos, bot_name, templates, state, state_path):
    """channels.json "test": {"label": "<label>", "channels": ["1"]} re-posts the newest
    upload once per label, only in those channels and with their usual ping, so a
    channel's settings can be checked without posting anywhere else."""
    test = channel_file().get("test")
    if not isinstance(test, dict):
        return
    label = str(test.get("label", "")).strip()
    keys = {str(k) for k in test.get("channels", []) if str(k).strip()}
    if not label or not keys or not videos or state.get("channel_test") == label:
        return
    newest = max(videos, key=lambda v: v["published"] or datetime.min.replace(tzinfo=timezone.utc))
    chosen = [t for t in targets if t["key"] in keys]
    ok = all(announce(newest, t, bot_name, templates) for t in chosen) if chosen else False
    if ok:
        state["channel_test"] = label
        save_state(state_path, state)
        log(f"Channel test: posted the newest upload in channel(s) {', '.join(sorted(keys))}.")
    else:
        log("Channel test: not posted (channel not set up, or Discord refused); will try again.")


def webhook_id(url):
    """The number in https://discord.com/api/webhooks/<id>/<token>."""
    parts = urllib.parse.urlsplit(url or "").path.strip("/").split("/")
    if "webhooks" in parts and parts.index("webhooks") + 1 < len(parts):
        return parts[parts.index("webhooks") + 1]
    return ""


def channel_file():
    """Settings from channels.json in the repo (pings and the Rocket League swap)."""
    path = env("CHANNELS_FILE", "channels.json")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except (ValueError, OSError) as e:
        log(f"  Couldn't read {path} ({e}); ignoring it.")
        return {}
    return data if isinstance(data, dict) else {}


def channel_file_pings(settings):
    """Per-channel ping choices, e.g. {"ping": {"3": "none", "4": "@everyone"}}.
    Lets pings be set without GitHub variables."""
    pings = settings.get("ping")
    if not isinstance(pings, dict):
        return {}
    return {str(k): str(v).strip() for k, v in pings.items() if v is not None and str(v).strip()}


def server_ping_settings(settings):
    """channels.json "server_ping": {"server": "<Discord server ID>", "ping": "<@&ROLE_ID>",
    "except": ["1"]}. Every channel whose webhook is in that server pings this role,
    except the listed channel numbers. ping_by_webhook still wins, and role_pings
    still adds the game's role in its channel."""
    sp = settings.get("server_ping")
    if not isinstance(sp, dict):
        return None
    server = str(sp.get("server", "")).strip()
    ping = str(sp.get("ping", "")).strip()
    if not server.isdigit() or not ping:
        return None
    return {"server": server, "ping": ping,
            "except": {str(k).strip() for k in sp.get("except", []) if str(k).strip()}}


@functools.lru_cache(maxsize=None)
def webhook_server(url):
    """The Discord server (guild) ID a webhook belongs to. Reads the webhook's own info
    with a GET; posts nothing. Empty string if it can't be read."""
    def get():
        req = urllib.request.Request(url, headers={"User-Agent": BOT_UA})
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))
    data = with_retries(get, f"Reading webhook {webhook_id(url)}", tries=2, wait=3)
    return str(data.get("guild_id") or "") if isinstance(data, dict) else ""


def webhook_pings(settings):
    """channels.json "ping_by_webhook": {"<webhook ID>": "none" or a ping}. The webhook ID
    is the number in .../api/webhooks/<ID>/... (not the secret part), so this finds the
    right channel whatever number its secret has. Wins over every other ping setting."""
    pings = settings.get("ping_by_webhook")
    if not isinstance(pings, dict):
        return {}
    return {str(k).strip(): str(v).strip() for k, v in pings.items()
            if str(k).strip().isdigit() and v is not None and str(v).strip()}


ROLE_MENTION = re.compile(r"^<@&\d{5,25}>$")


def role_pings_settings(settings):
    """channels.json "role_pings": {"channel": "5", "fortnite": "<@&ID>",
    "rocket_league": "<@&ID>", "everything": "<@&ID>"}. In that channel (and, for
    Rocket League uploads, the Rocket League channel it swaps to) the upload pings
    these roles instead of the channel's normal ping. Returns None if not set up."""
    rp = settings.get("role_pings")
    if not isinstance(rp, dict):
        return None
    channel = str(rp.get("channel", "")).strip()
    roles = {k: str(rp.get(k, "")).strip() for k in ("fortnite", "rocket_league", "everything")}
    roles = {k: v for k, v in roles.items() if ROLE_MENTION.match(v)}
    if not channel.isdigit() or not roles:
        return None
    return {"channel": channel, **roles}


def rocket_league_route(settings):
    """channels.json "rocket_league": Rocket League uploads go to the webhook in slot
    "webhook" (secret DISCORD_WEBHOOK_URL_<n>) instead of the channel whose webhook ID is
    "instead_of_webhook_id". Every other channel, and every other upload, is unchanged.
    Returns None when it isn't set up (no secret yet), so the bot works as before."""
    rl = settings.get("rocket_league")
    if not isinstance(rl, dict):
        return None
    slot = str(rl.get("webhook", "")).strip()
    instead_of = str(rl.get("instead_of_webhook_id", "")).strip()
    if not slot.isdigit() or not instead_of or slot == "1":
        return None
    url = env("DISCORD_WEBHOOK_URL_" + slot)
    if not url:
        return None
    return {"slot": slot, "url": url, "instead_of": instead_of}


def post_new(target, seen_list, videos, now, max_age, bot_name, templates, state_path, state):
    """Post one server's new uploads, oldest first. Returns False if Discord refused one."""
    seen = set(seen_list)
    new = [v for v in videos if v["id"] not in seen]
    if not new:
        log(f"Server {target['key']}: no new uploads.")
        return True
    log(f"Server {target['key']}: {len(new)} new upload(s).")
    new.sort(key=lambda v: v["published"] or now)  # oldest first, so Discord reads in order
    if len(new) > MAX_POSTS_PER_RUN:
        skipped = new[:-MAX_POSTS_PER_RUN]
        log(f"  {len(new)} new at once; only posting the newest {MAX_POSTS_PER_RUN}.")
        seen_list.extend(v["id"] for v in skipped)
        new = new[-MAX_POSTS_PER_RUN:]
    ok = True
    for video in new:
        if video["published"] and now - video["published"] > max_age:
            log(f"  Skipping old video (published {video['published']:%Y-%m-%d}): {video['title']}")
            seen_list.append(video["id"])
            continue
        if announce(video, target, bot_name, templates):
            seen_list.append(video["id"])
            save_state(state_path, state)  # save after each post so nothing is posted twice
        else:
            ok = False
            log("  Not marking it as posted for this server; the next run will try again.")
            break
    save_state(state_path, state)
    return ok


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
