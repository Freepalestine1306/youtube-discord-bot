#!/usr/bin/env python3
"""
Discord events for your scheduled YouTube videos.

Every time you schedule a video on YouTube, this makes a Discord event for it
in your server, starting at the time the video comes out, with the video's
thumbnail as the picture and its link as the location. People can click
"Interested" and Discord reminds them when it starts.

It keeps the event in step with YouTube:
  * change the time on YouTube        -> the event moves too
  * change the title or thumbnail     -> the event updates
  * unschedule or delete the video    -> the event is removed
  * publish it early                  -> the event goes live right away
  * delete the event in Discord       -> the bot leaves that video alone

Scheduled videos stay private until they come out, so only your own YouTube
login can see them: that's the three YT_OAUTH_* secrets (README, "Discord
events"). Until they're added, the bot can still see Premieres you schedule,
using the YOUTUBE_API_KEY you already have.

Settings (GitHub secrets and variables, see .github/workflows/discord-events.yml):
  DISCORD_BOT_TOKEN     a bot with the "Create Events" permission
                        (secret EVENTS_BOT_TOKEN, or else the counter bot's SUB_COUNTER_BOT_TOKEN)
  YOUTUBE_CHANNEL_ID    your channel ID (starts with UC)
  YT_OAUTH_CLIENT_ID, YT_OAUTH_CLIENT_SECRET, YT_OAUTH_REFRESH_TOKEN
                        your YouTube login, so the bot can see scheduled (private) videos
  YOUTUBE_API_KEY       used for Premieres while the login isn't set up

Optional variables:
  EVENTS_SERVER_IDS     only make events in these servers (IDs, comma-separated).
                        Default: every server the bot is in.
  EVENT_NAME            event title. Default "{title}"
  EVENT_DESCRIPTION     event text. Placeholders: {title} {channel} {kind} {icon} {url} {time}
  EVENT_LENGTH_MINUTES  how long the event lasts. Default 60
  EVENT_TIMEZONE        time zone for the log and {time}. Default Asia/Riyadh

Standard library only, so there is nothing to install.
"""

import base64
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

YOUTUBE_API = os.environ.get("YOUTUBE_API_BASE", "https://www.googleapis.com/youtube/v3/")
TOKEN_URL = os.environ.get("GOOGLE_TOKEN_URL", "https://oauth2.googleapis.com/token")
DISCORD_API = os.environ.get("DISCORD_API_BASE", "https://discord.com/api/v10/")
USER_AGENT = "DiscordBot (https://github.com/Freepalestine1306/youtube-discord-bot, 1.0)"
STATE_FILE = os.environ.get("EVENT_STATE_FILE", "event_state.json")

DEFAULT_NAME = "{title}"
DEFAULT_DESCRIPTION = ("{icon} New {channel} {kind} coming out!\n**{title}**\n\n"
                       "Click **Interested** 🔔 and Discord will remind you when it drops.\n{url}")
SHORT_MAX_SECONDS = 180   # Shorts can be up to 3 minutes
MIN_LEAD = timedelta(minutes=2)   # Discord won't take an event that starts in the past
FORGET_AFTER = timedelta(hours=12)


def log(msg):
    print(msg, flush=True)


def env(name, default=""):
    value = os.environ.get(name)
    if value is None or not value.strip():
        return default
    return value.strip()


def now_utc():
    fake = os.environ.get("EVENT_BOT_NOW")  # only used by the tests
    if fake:
        return datetime.fromisoformat(fake.replace("Z", "+00:00"))
    return datetime.now(timezone.utc)


def parse_time(text):
    if not text:
        return None
    try:
        t = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def iso(t):
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")


def local_zone():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(env("EVENT_TIMEZONE", "Asia/Riyadh"))
    except Exception:  # noqa: BLE001 - unknown zone, just use UTC
        return timezone.utc


def nice_time(t):
    return t.astimezone(local_zone()).strftime("%a %d %b, %H:%M")


def short_hash(data):
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha1(data).hexdigest()[:12]


def seconds(duration):
    """'PT1M5S' -> 65. 0 if unknown."""
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", duration or "")
    if not m:
        return 0
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return ((d * 24 + h) * 60 + mi) * 60 + s


class Problem(Exception):
    """Something the owner has to fix. Shown in the log, and gives the run a red X."""


class Temporary(Exception):
    """YouTube or Discord had a hiccup. Try again next run."""


# ---------------------------------------------------------------- YouTube

def _http_error_reason(e):
    body = e.read().decode("utf-8", "replace")
    try:
        err = json.loads(body).get("error")
        if isinstance(err, dict):
            reasons = [x.get("reason", "") for x in err.get("errors") or []]
            return err.get("message", ""), reasons
        return str(err or ""), [str(err or "")]
    except Exception:  # noqa: BLE001
        return body[:300], []


def google_access_token(client_id, client_secret, refresh_token):
    body = urllib.parse.urlencode({
        "client_id": client_id, "client_secret": client_secret,
        "refresh_token": refresh_token, "grant_type": "refresh_token",
    }).encode()
    req = urllib.request.Request(TOKEN_URL, data=body, method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.load(resp)["access_token"]
    except urllib.error.HTTPError as e:
        message, reasons = _http_error_reason(e)
        if e.code in (400, 401) and "invalid_grant" in reasons + [message]:
            raise Problem(
                "Google says the YouTube login (YT_OAUTH_REFRESH_TOKEN) has expired or was removed. "
                "Make a new one (README, 'Discord events', step 3) and replace the secret. "
                "If this keeps happening about a week later, the Google app is still in Testing: "
                "Google Auth Platform -> Audience -> Publish app.") from None
        if e.code in (400, 401):
            raise Problem(
                "Google didn't accept the YouTube login. Check that YT_OAUTH_CLIENT_ID and "
                "YT_OAUTH_CLIENT_SECRET are copied exactly, and that the refresh token was made "
                f"with that same client. (Google said: {message or e.code})") from None
        raise Temporary(f"Google login service said {e.code}: {message}") from None
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as e:
        raise Temporary(f"Could not reach Google's login service: {e}") from None


def yt_get(resource, params, token=None, key=None):
    params = dict(params)
    headers = {"User-Agent": "youpepsi-event-bot"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    else:
        params["key"] = key
    req = urllib.request.Request(YOUTUBE_API + resource + "?" + urllib.parse.urlencode(params),
                                 headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        message, reasons = _http_error_reason(e)
        if "quotaExceeded" in reasons or "rateLimitExceeded" in reasons:
            raise Temporary("YouTube's daily quota is used up; it resets at midnight Pacific time.") from None
        if "playlistNotFound" in reasons:
            return {"items": []}
        if e.code == 403 and "accessNotConfigured" in reasons:
            raise Problem("The YouTube Data API v3 isn't turned on in the Google project that the "
                          "YouTube login was made in. Google Cloud -> APIs & Services -> Library -> "
                          "YouTube Data API v3 -> Enable.") from None
        if e.code in (400, 403) and not token:
            raise Problem(f"YouTube didn't accept YOUTUBE_API_KEY: {message}") from None
        raise Temporary(f"YouTube said {e.code}: {message}") from None
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        raise Temporary(f"Could not reach YouTube: {e}") from None


SEARCH_EVERY = timedelta(hours=2)  # backup search: 100 quota units, so not every run


def read_youtube(cfg, extra_ids, state, now):
    """Your newest 50 uploads plus the videos the bot already has events for.

    Returns ({video_id: video}, owner) where owner says whether private
    (scheduled) videos are visible.
    """
    cid = cfg["channel_id"]
    if cfg["oauth"]:
        token = google_access_token(*cfg["oauth"])
        auth = {"token": token}
        mine = [c.get("id") for c in yt_get("channels", {"part": "id", "mine": "true"}, **auth).get("items", [])]
        if cid not in mine:
            raise Problem(
                f"The YouTube login belongs to a different channel ({', '.join(mine) or 'no channel'}), "
                f"not {cid}. Make the refresh token again and, when Google asks, pick the YouPepsi "
                "channel / account.")
        owner = True
    else:
        auth = {"key": cfg["api_key"]}
        owner = False

    listing = yt_get("playlistItems", {"part": "contentDetails", "playlistId": "UU" + cid[2:],
                                       "maxResults": 50}, **auth)
    ids = []
    for item in listing.get("items", []):
        vid = item.get("contentDetails", {}).get("videoId")
        if vid and vid not in ids:
            ids.append(vid)
    # Backup: also ask YouTube's search for your own newest videos now and then, in case a
    # freshly scheduled video is slow to show up in the uploads list.
    last = parse_time(state.get("last_search"))
    if owner and (last is None or now - last >= SEARCH_EVERY):
        try:
            found = yt_get("search", {"part": "id", "forMine": "true", "type": "video",
                                      "order": "date", "maxResults": 50}, **auth)
            for item in found.get("items", []):
                vid = item.get("id", {}).get("videoId")
                if vid and vid not in ids:
                    ids.append(vid)
            state["last_search"] = iso(now)
        except Temporary as e:
            log(f"Backup search skipped this time: {e}")
    for vid in extra_ids:
        if vid not in ids:
            ids.append(vid)

    videos = {}
    for i in range(0, len(ids), 50):
        chunk = ids[i:i + 50]
        data = yt_get("videos", {"part": "snippet,status,contentDetails,liveStreamingDetails",
                                 "id": ",".join(chunk), "maxResults": 50}, **auth)
        for item in data.get("items", []):
            videos[item["id"]] = item
    return videos, owner


def scheduled_for(video):
    """When the video comes out, if it's scheduled (or an upcoming Premiere / stream)."""
    status, snippet = video.get("status", {}), video.get("snippet", {})
    if status.get("privacyStatus") == "private" and status.get("publishAt"):
        return parse_time(status["publishAt"])
    live = video.get("liveStreamingDetails") or {}
    if (snippet.get("liveBroadcastContent") == "upcoming" and status.get("privacyStatus") == "public"
            and live.get("scheduledStartTime") and not live.get("actualStartTime")):
        return parse_time(live["scheduledStartTime"])
    return None


def is_out(video):
    status, snippet = video.get("status", {}), video.get("snippet", {})
    return status.get("privacyStatus") == "public" and snippet.get("liveBroadcastContent") != "upcoming"


def kind_of(video):
    if (video.get("snippet", {}).get("liveBroadcastContent") == "upcoming"):
        return "Premiere", "📺"
    length = seconds(video.get("contentDetails", {}).get("duration"))
    if 0 < length <= SHORT_MAX_SECONDS:
        return "Short", "⚡"
    return "video", "🎬"


def thumbnail(video):
    """(data URI, hash) of the video's thumbnail, or (None, None)."""
    thumbs = video.get("snippet", {}).get("thumbnails") or {}
    for size in ("maxres", "standard", "high", "medium", "default"):
        url = (thumbs.get(size) or {}).get("url")
        if not url:
            continue
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "youpepsi-event-bot"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = resp.read()
                mime = (resp.headers.get("Content-Type") or "image/jpeg").split(";")[0]
        except Exception:  # noqa: BLE001 - try a smaller size
            continue
        if data and len(data) < 8_000_000:
            return f"data:{mime};base64," + base64.b64encode(data).decode(), short_hash(data)
    return None, None


def render(template, **values):
    text = template.replace("\\n", "\n")
    for key, value in values.items():
        text = text.replace("{" + key + "}", str(value))
    return text


def event_details(video, start, cfg):
    snippet = video.get("snippet", {})
    title = (snippet.get("title") or "New video").strip()
    channel = (snippet.get("channelTitle") or "YouPepsi").strip()
    kind, icon = kind_of(video)
    url = f"https://youtu.be/{video['id']}"
    values = {"title": title, "channel": channel, "kind": kind, "icon": icon, "url": url,
              "time": nice_time(start)}
    name = render(cfg["name_template"], **values).strip()[:100] or title[:100]
    description = render(cfg["description_template"], **values).strip()[:1000]
    return {"name": name, "description": description, "location": url[:100]}


# ---------------------------------------------------------------- Discord

class DiscordError(Exception):
    def __init__(self, status, body):
        super().__init__(f"{status} {body[:200]}")
        self.status = status
        self.body = body
        try:
            self.code = json.loads(body).get("code")
        except Exception:  # noqa: BLE001
            self.code = None


def discord(method, path, token, payload=None, dry_run=False):
    if dry_run and method != "GET":
        return {"id": "dry-run"}
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    for attempt in range(3):
        req = urllib.request.Request(
            DISCORD_API + path, data=data, method=method,
            headers={"Authorization": f"Bot {token}", "Content-Type": "application/json",
                     "User-Agent": USER_AGENT, "X-Audit-Log-Reason": "Scheduled YouTube video"})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            err = DiscordError(e.code, e.read().decode("utf-8", "replace"))
            if e.code == 429 and attempt < 2:
                try:
                    wait = float(json.loads(err.body).get("retry_after", 2))
                except Exception:  # noqa: BLE001
                    wait = 2
                if wait <= 30:
                    time.sleep(wait + 0.5)
                    continue
            raise err from None
        except (urllib.error.URLError, TimeoutError) as e:
            raise Temporary(f"Could not reach Discord: {e}") from None
    raise Temporary("Discord kept asking the bot to slow down.")


def bot_servers(token, wanted):
    """[(id, name)] of the servers to make events in."""
    try:
        guilds = discord("GET", "users/@me/guilds", token)
    except DiscordError as e:
        if e.status == 401:
            raise Problem("Discord says the bot token is wrong. Copy a fresh token (Developer Portal -> "
                          "your bot -> Bot -> Reset Token) and update the secret.") from None
        raise Temporary(f"Discord said {e.status} when listing the bot's servers.") from None
    names = {g["id"]: g.get("name", g["id"]) for g in guilds}
    if not wanted:
        return list(names.items())
    servers = []
    for gid in wanted:
        if gid in names:
            servers.append((gid, names[gid]))
        else:
            log(f"The bot isn't in server {gid}, so no events there. Invite it with its OAuth2 link "
                "(bot + Create Events), or remove that ID from EVENTS_SERVER_IDS.")
    return servers


def permission_help(server_name):
    return (f"In the server '{server_name}', the bot isn't allowed to make events. "
            "Server Settings -> Roles -> click the bot's role -> Permissions -> turn on "
            "'Create Events' -> Save Changes.")


# ---------------------------------------------------------------- state

def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            data = json.load(f)
        videos = data.get("videos") if isinstance(data.get("videos"), dict) else {}
        return {"videos": videos, "last_search": data.get("last_search")}
    except FileNotFoundError:
        return {"videos": {}}
    except (ValueError, OSError) as e:
        log(f"Couldn't read {STATE_FILE} ({e}); starting fresh.")
        return {"videos": {}}


def save_state(state):
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, sort_keys=True)
        f.write("\n")
    os.replace(tmp, STATE_FILE)


# ---------------------------------------------------------------- the work

class Run:
    def __init__(self, cfg, servers):
        self.cfg = cfg
        self.token = cfg["token"]
        self.dry = cfg["dry_run"]
        self.servers = servers
        self.problems = []

    def verb(self, done):
        return {"Made": "Would make", "Updated": "Would update", "Removed": "Would remove"}[done] if self.dry else done

    def call(self, method, path, payload=None):
        return discord(method, path, self.token, payload, self.dry)

    # one scheduled video
    def sync_scheduled(self, vid, video, start, entry):
        details = event_details(video, start, self.cfg)
        end = start + timedelta(minutes=self.cfg["length"])
        image, thumb_hash = thumbnail(video)
        full = {
            "name": details["name"], "description": details["description"],
            "scheduled_start_time": iso(start), "scheduled_end_time": iso(end),
            "privacy_level": 2, "entity_type": 3,
            "entity_metadata": {"location": details["location"]},
        }
        if image:
            full["image"] = image
        all_ok = True
        for gid, gname in self.servers:
            eid = entry["servers"].get(gid)
            if eid == "removed":
                continue
            try:
                if eid is None:
                    created = self.call("POST", f"guilds/{gid}/scheduled-events", full)
                    entry["servers"][gid] = created.get("id")
                    log(f"  {self.verb('Made')} an event in '{gname}' for {vid}, starting {nice_time(start)}.")
                    continue
                changes = {}
                if entry.get("start") != iso(start):
                    changes.update(scheduled_start_time=iso(start), scheduled_end_time=iso(end))
                if entry.get("name") != short_hash(details["name"]):
                    changes["name"] = details["name"]
                if entry.get("desc") != short_hash(details["description"]):
                    changes["description"] = details["description"]
                if image and entry.get("thumb") != thumb_hash:
                    changes["image"] = image
                if not changes:
                    continue
                try:
                    self.call("PATCH", f"guilds/{gid}/scheduled-events/{eid}", changes)
                except DiscordError as e:
                    if e.status != 400 or "scheduled_start_time" not in changes:
                        raise
                    # The event already started in Discord (e.g. moved after its old time),
                    # so its time can't change any more: replace it.
                    self.delete_event(gid, eid)
                    entry["servers"][gid] = None
                    created = self.call("POST", f"guilds/{gid}/scheduled-events", full)
                    entry["servers"][gid] = created.get("id")
                what = ", ".join(sorted({"scheduled_start_time": "time", "scheduled_end_time": "time",
                                         "name": "title", "description": "text",
                                         "image": "picture"}[k] for k in changes))
                log(f"  {self.verb('Updated')} the event in '{gname}' for {vid} ({what}).")
            except DiscordError as e:
                all_ok = False
                if e.status == 404 and eid:
                    entry["servers"][gid] = "removed"
                    log(f"  The event for {vid} in '{gname}' was deleted in Discord, so the bot "
                        "leaves this video alone there.")
                elif e.status == 403:
                    self.problems.append(permission_help(gname))
                    log("  " + permission_help(gname))
                else:
                    log(f"  Discord said {e.status} for {vid} in '{gname}': {e.body[:300]}")
                    if e.status == 400:
                        self.problems.append(f"Discord didn't accept the event for {vid}: {e.body[:300]}")
        if all_ok:
            entry.update(start=iso(start), end=iso(end), name=short_hash(details["name"]),
                         desc=short_hash(details["description"]))
            if thumb_hash:
                entry["thumb"] = thumb_hash
            entry.pop("live_since", None)

    def delete_event(self, gid, eid):
        try:
            self.call("DELETE", f"guilds/{gid}/scheduled-events/{eid}")
        except DiscordError as e:
            if e.status not in (403, 404):
                raise

    def remove_all(self, vid, entry, why):
        ok = True
        for gid, eid in entry["servers"].items():
            if not eid or eid == "removed":
                continue
            try:
                self.delete_event(gid, eid)
            except DiscordError as e:
                ok = False
                log(f"  Couldn't delete the event for {vid} in server {gid}: {e.status} {e.body[:200]}")
        if ok:
            log(f"  {self.verb('Removed')} the event(s) for {vid}: {why}.")
        return ok

    def set_status(self, vid, entry, status):
        for gid, eid in entry["servers"].items():
            if not eid or eid == "removed":
                continue
            try:
                self.call("PATCH", f"guilds/{gid}/scheduled-events/{eid}", {"status": status})
            except DiscordError as e:
                log(f"  Couldn't change the event for {vid} in server {gid}: {e.status} {e.body[:200]}")


def config():
    oauth = (env("YT_OAUTH_CLIENT_ID"), env("YT_OAUTH_CLIENT_SECRET"), env("YT_OAUTH_REFRESH_TOKEN"))
    token = env("DISCORD_BOT_TOKEN")
    if token.lower().startswith("bot "):
        token = token[4:].strip()
    try:
        length = max(1, int(env("EVENT_LENGTH_MINUTES", "60")))
    except ValueError:
        length = 60
    wanted = [x for x in re.split(r"[\s,]+", env("EVENTS_SERVER_IDS")) if x]
    return {
        "token": token,
        "channel_id": env("YOUTUBE_CHANNEL_ID"),
        "api_key": env("YOUTUBE_API_KEY"),
        "oauth": oauth if all(oauth) else None,
        "oauth_partly": any(oauth) and not all(oauth),
        "servers": wanted,
        "name_template": env("EVENT_NAME", DEFAULT_NAME),
        "description_template": env("EVENT_DESCRIPTION", DEFAULT_DESCRIPTION),
        "length": length,
        "dry_run": env("DRY_RUN").lower() in ("true", "1", "yes"),
    }


def main():
    cfg = config()
    if not cfg["token"]:
        log("Discord events aren't set up yet (needs EVENTS_BOT_TOKEN or SUB_COUNTER_BOT_TOKEN), "
            "so there's nothing to do.")
        return 0
    if not cfg["channel_id"].startswith("UC"):
        log("YOUTUBE_CHANNEL_ID should be your channel ID, starting with UC.")
        return 1
    if cfg["oauth_partly"]:
        log("Only some of YT_OAUTH_CLIENT_ID / YT_OAUTH_CLIENT_SECRET / YT_OAUTH_REFRESH_TOKEN are set. "
            "Add all three for scheduled videos.")
        return 1
    if not cfg["oauth"] and not cfg["api_key"]:
        log("No YouTube access yet: add the three YT_OAUTH_* secrets (README, 'Discord events').")
        return 0
    if cfg["dry_run"]:
        log("Check only: nothing will be made or changed in Discord.")

    state = load_state()
    now = now_utc()
    try:
        servers = bot_servers(cfg["token"], cfg["servers"])
        videos, owner = read_youtube(cfg, list(state["videos"]), state, now)
    except Problem as e:
        log(str(e))
        return 1
    except Temporary as e:
        log(f"{e} Trying again next run.")
        return 0
    private = sum(1 for v in videos.values() if v.get("status", {}).get("privacyStatus") == "private")
    log(f"Looked at {len(videos)} of your videos ({private} private) and {len(servers)} server(s).")
    if not owner:
        log("Without the YouTube login the bot can only see Premieres, not scheduled videos. "
            "To add it, see README, 'Discord events'.")
    if not servers:
        log("The bot isn't in any server yet. Invite it with its OAuth2 link (bot + Create Events).")
        return 1

    run = Run(cfg, servers)
    seen = 0
    try:
        # 1. every scheduled video gets an event in every server
        for vid, video in videos.items():
            start = scheduled_for(video)
            if not start or start <= now:
                continue  # not scheduled, or its time has come (Discord starts the event itself)
            entry = state["videos"].get(vid)
            if entry is None:
                if start < now + MIN_LEAD:
                    continue  # comes out any moment; too late for an event
                entry = {"servers": {}, "source": "owner" if owner else "public"}
                state["videos"][vid] = entry
            seen += 1
            log(f"Scheduled: {vid}, comes out {nice_time(start)}.")
            run.sync_scheduled(vid, video, start, entry)

        # 2. videos the bot made events for that aren't scheduled any more
        for vid in list(state["videos"]):
            entry = state["videos"][vid]
            video = videos.get(vid)
            start = scheduled_for(video) if video else None
            if start and start > now:
                continue
            end = parse_time(entry.get("end")) or now
            old_start = parse_time(entry.get("start")) or now
            if video is None:
                if owner or entry.get("source") == "public":
                    if run.remove_all(vid, entry, "the video was deleted or made private"):
                        del state["videos"][vid]
                elif now > end + FORGET_AFTER:
                    del state["videos"][vid]
                continue
            if is_out(video):
                live_since = parse_time(entry.get("live_since"))
                if now < old_start - MIN_LEAD and not live_since:
                    log(f"{vid} came out early, so its event(s) are live now.")
                    run.set_status(vid, entry, 2)
                    entry["live_since"] = iso(now)
                elif live_since and now > live_since + timedelta(minutes=cfg["length"]):
                    run.set_status(vid, entry, 3)
                    del state["videos"][vid]
                elif not live_since and now > end + timedelta(hours=1):
                    del state["videos"][vid]  # Discord ended the event by itself
                continue
            status = video.get("status", {}).get("privacyStatus")
            if status in ("private", "unlisted") and not video.get("status", {}).get("publishAt"):
                if run.remove_all(vid, entry, "it isn't scheduled any more"):
                    del state["videos"][vid]
            elif now > end + FORGET_AFTER:
                del state["videos"][vid]
    except Temporary as e:
        log(f"{e} Trying again next run.")
    finally:
        if not cfg["dry_run"]:
            save_state(state)

    if seen == 0:
        log("No scheduled videos right now." if owner else "No upcoming Premieres right now.")
    for p in dict.fromkeys(run.problems):
        log("ACTION NEEDED: " + p)
    return 1 if run.problems else 0


if __name__ == "__main__":
    sys.exit(main())
