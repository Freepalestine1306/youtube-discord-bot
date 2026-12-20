#!/usr/bin/env python3
"""
YouTube subscriber counter for Discord.

Renames a Discord voice channel so it shows your subscriber count, for
example "📺 Subscribers: 250". It only renames the channel when the number
changes.

Webhooks can't rename channels, so this needs a small Discord bot (just its
token, the bot never has to be "online").

Needs (as GitHub secrets/variables, see .github/workflows/sub-counter.yml):
  YOUTUBE_API_KEY      free key for the YouTube Data API v3 (same one the thank-you bot uses)
  YOUTUBE_CHANNEL_ID   your channel ID (starts with UC)
  DISCORD_BOT_TOKEN    the counter bot's token        (secret SUB_COUNTER_BOT_TOKEN)
  CHANNEL_ID           the voice channel to rename    (variable SUB_COUNTER_CHANNEL_ID)

Optional:
  NAME_TEMPLATE        your own channel name, with {subs} where the number goes
                       (variable SUB_COUNTER_NAME). Default: "📺 Subscribers: {subs}"

Until the bot token and channel ID are added, it does nothing and says so.
Standard library only, so there is nothing to install.
"""

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

YOUTUBE_API = os.environ.get("YOUTUBE_API_BASE", "https://www.googleapis.com/youtube/v3/")
DISCORD_API = os.environ.get("DISCORD_API_BASE", "https://discord.com/api/v10/")
USER_AGENT = "DiscordBot (https://github.com/Freepalestine1306/youtube-discord-bot, 1.0)"
DEFAULT_NAME = "📺 Subscribers: {subs}"
MAX_NAME = 100  # Discord's limit for channel names


def log(msg):
    print(msg, flush=True)


def env(name, default=""):
    value = os.environ.get(name)
    if value is None or not value.strip():
        return default
    return value.strip()


def get_subscribers(api_key, channel_id):
    """Subscriber count, or None if the channel hides it."""
    url = YOUTUBE_API + "channels?" + urllib.parse.urlencode(
        {"part": "statistics", "id": channel_id, "key": api_key})
    req = urllib.request.Request(url, headers={"User-Agent": "youpepsi-sub-counter"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.load(resp)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        try:
            reason = json.loads(body)["error"]["message"]
        except Exception:  # noqa: BLE001
            reason = body[:300]
        raise RuntimeError(f"YouTube said {e.code}: {reason}") from None
    items = data.get("items") or []
    if not items:
        raise RuntimeError(f"YouTube found no channel with the ID {channel_id!r}. Check YOUTUBE_CHANNEL_ID.")
    stats = items[0].get("statistics", {})
    if stats.get("hiddenSubscriberCount") or "subscriberCount" not in stats:
        return None
    return int(stats["subscriberCount"])


class DiscordError(Exception):
    def __init__(self, status, body):
        super().__init__(status)
        self.status = status
        self.body = body


def discord(method, path, token, payload=None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        DISCORD_API + path, data=data, method=method,
        headers={
            "Authorization": f"Bot {token}",
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
            "X-Audit-Log-Reason": "Subscriber counter update",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        raise DiscordError(e.code, e.read().decode("utf-8", "replace")) from None


def explain(err, channel_id):
    """Plain-language reason for a Discord error, and whether it's worth a red X."""
    if err.status == 401:
        return "Discord says the bot token is wrong. Copy a fresh token and update SUB_COUNTER_BOT_TOKEN.", True
    if err.status == 403:
        try:
            code = json.loads(err.body).get("code")
        except Exception:  # noqa: BLE001
            code = None
        if code == 50001:
            return ("The bot can't see that channel. Either it isn't in your server yet (use the invite link), "
                    "or the channel hides it: Edit Channel -> Permissions -> add the bot -> View Channel ✓."), True
        return ("The bot can see the channel but isn't allowed to rename it. Edit Channel -> Permissions -> "
                "add the bot -> Manage Channel ✓ (and View Channel ✓)."), True
    if err.status == 404:
        return (f"Discord can't find channel {channel_id}. Check SUB_COUNTER_CHANNEL_ID, and that the bot "
                "was added to your server."), True
    if err.status == 429:
        try:
            wait = float(json.loads(err.body).get("retry_after", 0))
        except Exception:  # noqa: BLE001
            wait = 0
        when = f" (about {int(wait // 60) + 1} min)" if wait else ""
        return ("Discord only lets a bot rename a channel twice every 10 minutes, "
                f"so the new number will go up on a later run{when}."), False
    return f"Discord said {err.status}: {err.body[:300]}", True


def main():
    api_key = env("YOUTUBE_API_KEY")
    yt_channel = env("YOUTUBE_CHANNEL_ID")
    token = env("DISCORD_BOT_TOKEN")
    channel_id = env("CHANNEL_ID")
    template = env("NAME_TEMPLATE", DEFAULT_NAME)
    if "{subs}" not in template:
        template = template + " {subs}"

    if not token or not channel_id:
        log("The subscriber counter isn't set up yet (needs SUB_COUNTER_BOT_TOKEN and "
            "SUB_COUNTER_CHANNEL_ID), so there's nothing to do.")
        return 0
    if token.lower().startswith("bot "):
        token = token[4:].strip()
    missing = [n for n, v in (("YOUTUBE_API_KEY", api_key), ("YOUTUBE_CHANNEL_ID", yt_channel)) if not v]
    if missing:
        log("Missing setting(s): " + ", ".join(missing) + ". Add them in Settings -> Secrets and variables -> Actions.")
        return 1
    if not channel_id.isdigit():
        log(f"SUB_COUNTER_CHANNEL_ID should be only numbers (right-click the channel -> Copy Channel ID), not {channel_id!r}.")
        return 1

    try:
        subs = get_subscribers(api_key, yt_channel)
    except (RuntimeError, urllib.error.URLError, TimeoutError, ValueError) as e:
        log(f"Could not read YouTube this time: {e}")
        return 1
    if subs is None:
        log("Your channel hides its subscriber count, so there's no number to show.")
        return 0

    new_name = template.replace("{subs}", f"{subs:,}")[:MAX_NAME]

    try:
        channel = discord("GET", f"channels/{channel_id}", token)
        if channel.get("name") == new_name:
            log(f"Already showing {new_name!r}. Nothing to change.")
            return 0
        discord("PATCH", f"channels/{channel_id}", token, {"name": new_name})
    except DiscordError as e:
        reason, is_error = explain(e, channel_id)
        log(reason)
        return 1 if is_error else 0
    except (urllib.error.URLError, TimeoutError) as e:
        log(f"Could not reach Discord this time: {e}")
        return 1

    log(f"Renamed the channel from {channel.get('name')!r} to {new_name!r}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
