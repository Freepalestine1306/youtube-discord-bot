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
import re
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
            **({"Content-Type": "application/json"} if data else {}),
            "User-Agent": USER_AGENT,
            "X-Audit-Log-Reason": "Subscriber counter update",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = resp.read()
            return json.loads(body) if body else None   # reactions answer with nothing
    except urllib.error.HTTPError as e:
        raise DiscordError(e.code, e.read().decode("utf-8", "replace")) from None


def discord_with_file(method, path, token, payload, filename, data, mime="image/gif"):
    """Send a message with one file attached (multipart/form-data)."""
    boundary = "----youpepsi" + os.urandom(12).hex()
    parts = [
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"payload_json\"\r\n"
        f"Content-Type: application/json\r\n\r\n".encode() + json.dumps(payload).encode() + b"\r\n",
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"files[0]\"; filename=\"{filename}\"\r\n"
        f"Content-Type: {mime}\r\n\r\n".encode() + data + b"\r\n",
        f"--{boundary}--\r\n".encode(),
    ]
    req = urllib.request.Request(
        DISCORD_API + path, data=b"".join(parts), method=method,
        headers={
            "Authorization": f"Bot {token}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "User-Agent": USER_AGENT,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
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


LIVE_MARK = "LIVE sub count"
LIVE_NUMBER = re.compile(r"\*\*([\d,]+)\*\* subscribers")


def live_text(subs):
    return f"🔴 **{LIVE_MARK}** · YouPepsi has **{subs:,}** subscribers"


def explain_gif(err, channel_id):
    """Plain-language reason for a Discord error on the live GIF message."""
    if err.status == 401:
        return "Discord says the bot token is wrong. Copy a fresh token and update SUB_COUNTER_BOT_TOKEN.", True
    if err.status == 403:
        try:
            code = json.loads(err.body).get("code")
        except Exception:  # noqa: BLE001
            code = None
        if code == 50001:
            return ("The bot can't see the live GIF channel. Edit Channel -> Permissions -> add the bot -> "
                    "View Channel ✓."), True
        return ("The bot can't post in the live GIF channel. Edit Channel -> Permissions -> add the bot -> "
                "Send Messages ✓, Attach Files ✓, Read Message History ✓."), True
    if err.status == 404:
        return f"Discord can't find channel {channel_id}. Check SUB_GIF_CHANNEL_ID.", True
    if err.status == 429:
        return "Discord asked the bot to slow down, so the GIF will update on a later run.", False
    return f"Discord said {err.status}: {err.body[:300]}", True


def update_gif(token, channel_id, subs):
    """Keep one message in the channel showing the count rolling, as a GIF.

    Only does something when the number changed. Edits the bot's existing
    message (no new pings), or posts it the first time.
    """
    try:
        me = discord("GET", "users/@me", token)["id"]
        channel = discord("GET", f"channels/{channel_id}", token)
        messages = discord("GET", f"channels/{channel_id}/messages?limit=50", token)
        mine = next((m for m in messages
                     if m.get("author", {}).get("id") == me and LIVE_MARK in (m.get("content") or "")), None)
        if mine is None and not messages and channel.get("last_message_id"):
            log("The live GIF channel has messages but the bot can't read them. Edit Channel -> Permissions -> "
                "add the bot -> Read Message History ✓. (Not posting, so it doesn't post a new GIF every time.)")
            return 1
        old = None
        if mine:
            found = LIVE_NUMBER.search(mine.get("content") or "")
            old = int(found.group(1).replace(",", "")) if found else None
            if old == subs:
                log(f"Live GIF already shows {subs:,}. Nothing to change.")
                return 0

        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from sub_gif import render_gif  # needs Pillow; only loaded when the GIF is used
        gif = render_gif(old, subs)
        payload = {
            "content": live_text(subs),
            "attachments": [{"id": 0, "filename": "live-subs.gif",
                             "description": f"YouPepsi subscriber count rolling to {subs:,}"}],
            "allowed_mentions": {"parse": []},
        }
        if mine:
            discord_with_file("PATCH", f"channels/{channel_id}/messages/{mine['id']}", token,
                              payload, "live-subs.gif", gif)
            log(f"Live GIF updated: {f'{old:,}' if old is not None else '?'} -> {subs:,}.")
        else:
            discord_with_file("POST", f"channels/{channel_id}/messages", token, payload, "live-subs.gif", gif)
            log(f"Posted the live GIF message showing {subs:,}.")
        return 0
    except DiscordError as e:
        reason, is_error = explain_gif(e, channel_id)
        log(reason)
        return 1 if is_error else 0
    except (urllib.error.URLError, TimeoutError) as e:
        log(f"Could not reach Discord this time: {e}")
        return 1


def main():
    api_key = env("YOUTUBE_API_KEY")
    yt_channel = env("YOUTUBE_CHANNEL_ID")
    token = env("DISCORD_BOT_TOKEN")
    channel_id = env("CHANNEL_ID")
    gif_channel_id = env("GIF_CHANNEL_ID")
    template = env("NAME_TEMPLATE", DEFAULT_NAME)
    if "{subs}" not in template:
        template = template + " {subs}"

    if not token or not (channel_id or gif_channel_id):
        log("The subscriber counter isn't set up yet (needs SUB_COUNTER_BOT_TOKEN and "
            "SUB_COUNTER_CHANNEL_ID or SUB_GIF_CHANNEL_ID), so there's nothing to do.")
        return 0
    if token.lower().startswith("bot "):
        token = token[4:].strip()
    missing = [n for n, v in (("YOUTUBE_API_KEY", api_key), ("YOUTUBE_CHANNEL_ID", yt_channel)) if not v]
    if missing:
        log("Missing setting(s): " + ", ".join(missing) + ". Add them in Settings -> Secrets and variables -> Actions.")
        return 1
    for name, value in (("SUB_COUNTER_CHANNEL_ID", channel_id), ("SUB_GIF_CHANNEL_ID", gif_channel_id)):
        if value and not value.isdigit():
            log(f"{name} should be only numbers (right-click the channel -> Copy Channel ID), not {value!r}.")
            return 1

    try:
        subs = get_subscribers(api_key, yt_channel)
    except (RuntimeError, urllib.error.URLError, TimeoutError, ValueError) as e:
        log(f"Could not read YouTube this time: {e}")
        return 1
    if subs is None:
        log("Your channel hides its subscriber count, so there's no number to show.")
        return 0

    rc = 0
    if channel_id:
        rc |= update_name(token, channel_id, template, subs)
    if gif_channel_id:
        rc |= update_gif(token, gif_channel_id, subs)
    return rc


def update_name(token, channel_id, template, subs):
    """Rename the counter voice channel, only when the number changed."""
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
