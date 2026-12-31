#!/usr/bin/env python3
"""
Discord -> YouTube replies, for the comment wall in fan_bot.py.

The server owner uses Discord's Reply on one of the bot's posts in #comments, and the
bot puts that text under the same comment on YouTube, as the channel. Then it reacts
with a tick. Replies from anyone else are ignored, so fans can chat there normally.

Uses the same Google app as event_bot.py, with its own login that is allowed to write:
  YT_OAUTH_CLIENT_ID, YT_OAUTH_CLIENT_SECRET   (already there for the events)
  YT_REPLY_REFRESH_TOKEN                       made with the scope youtube.force-ssl
Optional: REPLY_USER_IDS, more Discord user IDs that may answer (comma-separated).
"""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sub_counter import DiscordError, discord, env, log  # noqa: E402

YOUTUBE_API = os.environ.get("YOUTUBE_API_BASE", "https://www.googleapis.com/youtube/v3/")
TOKEN_URL = os.environ.get("GOOGLE_TOKEN_URL", "https://oauth2.googleapis.com/token")
WRITE_SCOPE = "https://www.googleapis.com/auth/youtube.force-ssl"
DISCORD_EPOCH = 1420070400000
HEAD_START = timedelta(minutes=30)   # when it's turned on, replies this recent still count
GIVE_UP = timedelta(days=1)
MAX_REPLIES = 10                     # per run; 50 of YouTube's 10,000 daily units each
REPLY = 19                           # Discord's message type for a reply
# The link post_comments() puts at the very end of each comment. Only that one counts,
# so nothing a fan types can send the answer somewhere else.
COMMENT_LINK = re.compile(r"\(https://www\.youtube\.com/watch\?v=[\w-]+&lc=([\w.-]+)\)$")


class LoginProblem(Exception):
    """The YouTube login has to be fixed by the owner. Replies wait until then."""


class Temporary(Exception):
    """YouTube had a hiccup. Try again next run."""


class Refused(Exception):
    """This one reply can't be posted. The text is shown to the owner."""


# ---------------------------------------------------------------- YouTube

def _error(e):
    body = e.read().decode("utf-8", "replace")
    try:
        err = json.loads(body)["error"]
        if isinstance(err, dict):
            return err.get("message", ""), [x.get("reason", "") for x in err.get("errors") or []]
        return str(err), [str(err)]
    except (ValueError, KeyError, TypeError):
        return body[:200], []


def login():
    """(client ID, client secret, refresh token), or None if it isn't set up."""
    keys = (env("YT_OAUTH_CLIENT_ID"), env("YT_OAUTH_CLIENT_SECRET"), env("YT_REPLY_REFRESH_TOKEN"))
    return keys if all(keys) else None


def sign_in(keys, yt_channel):
    """An access token that may write comments as `yt_channel`."""
    body = urllib.parse.urlencode({"client_id": keys[0], "client_secret": keys[1], "refresh_token": keys[2],
                                   "grant_type": "refresh_token"}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(TOKEN_URL, data=body, method="POST"), timeout=30) as resp:
            answer = json.load(resp)
        token = answer["access_token"]
    except urllib.error.HTTPError as e:
        message, reasons = _error(e)
        if e.code in (400, 401):
            raise LoginProblem("the login has run out or was removed" if "invalid_grant" in reasons
                               else f"Google didn't accept the login ({message or e.code})") from None
        raise Temporary(f"Google's login service said {e.code}: {message}") from None
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as e:
        raise Temporary(f"Could not reach Google's login service: {e}") from None
    if WRITE_SCOPE not in answer.get("scope", WRITE_SCOPE).split():
        raise LoginProblem("the login may only read YouTube, it was made without the youtube.force-ssl permission")
    mine = [c.get("id") for c in youtube("GET", "channels", token, part="id", mine="true").get("items", [])]
    if yt_channel not in mine:
        raise LoginProblem("the login belongs to a different YouTube channel, not YouPepsi")
    return token


def youtube(method, resource, token, payload=None, **params):
    req = urllib.request.Request(
        YOUTUBE_API + resource + "?" + urllib.parse.urlencode(params), method=method,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json", "User-Agent": "youpepsi-fan-bot"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        message, reasons = _error(e)
        if {"quotaExceeded", "rateLimitExceeded", "userRateLimitExceeded"} & set(reasons) or e.code == 429 or e.code >= 500:
            raise Temporary(f"YouTube said {e.code}: {message}") from None
        if e.code == 401 or {"insufficientPermissions", "accessNotConfigured", "ineligibleAccount"} & set(reasons):
            raise LoginProblem(f"YouTube said: {message}") from None
        if e.code == 404:
            raise Refused("that comment isn't on YouTube anymore") from None
        raise Refused(f"YouTube said no: {re.sub(r'<[^>]+>', '', message)[:200] or e.code}") from None
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        raise Temporary(f"Could not reach YouTube: {e}") from None


def words(text):
    """The words of a comment without the @name in front, to compare two of them."""
    text = re.sub(r"[\u200b-\u200f\u2060\ufeff]", "", text).split()
    return text[1:] if len(text) > 1 and text[0].startswith("@") else text


def answer_comment(token, yt_channel, comment, text, written):
    """Post `text` under a comment. Looks first, so a run that got cut off can't make it post twice."""
    if "." in comment:   # a reply: YouTube only has one level, so it goes in the same thread with the fan's @name
        found = youtube("GET", "comments", token, part="snippet", id=comment, textFormat="plainText").get("items")
        if not found:
            raise Refused("that comment isn't on YouTube anymore")
        name = found[0]["snippet"].get("authorDisplayName", "")
        comment = comment.split(".")[0]
        text = f"{name} {text}" if name.startswith("@") else text
    there = youtube("GET", "comments", token, part="snippet", parentId=comment, maxResults=100, textFormat="plainText")
    for r in there.get("items", []):
        s = r["snippet"]
        when = datetime.fromisoformat(s["publishedAt"].replace("Z", "+00:00"))
        if ((s.get("authorChannelId") or {}).get("value") == yt_channel and when >= written - timedelta(minutes=1)
                and words(s.get("textDisplay", "")) == words(text)):
            log("That reply is already on YouTube.")
            return
    youtube("POST", "comments", token, {"snippet": {"parentId": comment, "textOriginal": text}}, part="snippet")


# ---------------------------------------------------------------- Discord

def snowflake(moment):
    """The Discord message ID that a message sent at `moment` would have."""
    return (int(moment.timestamp() * 1000) - DISCORD_EPOCH) << 22


def sent_at(message_id):
    return datetime.fromtimestamp(((int(message_id) >> 22) + DISCORD_EPOCH) / 1000, timezone.utc)


def for_youtube(message):
    """Discord text without the things that only mean something on Discord."""
    names = {u["id"]: u.get("global_name") or u["username"] for u in message.get("mentions", [])}
    text = re.sub(r"<@!?(\d+)>", lambda m: names.get(m[1], ""), message.get("content") or "")
    text = re.sub(r"<a?:\w+:\d+>|<(?:@&|#|t:)[^>\s]*>", "", text)
    text = re.sub(r"<(https?://[^>\s]+)>", r"\1", text)
    text = re.sub(r"\*\*(.+?)\*\*", r"*\1*", text)       # YouTube's bold has one star
    text = re.sub(r"~~(.+?)~~", r"-\1-", text)
    text = re.sub(r"\|\|(.+?)\|\|", r"\1", text)
    return re.sub(r"[ \t]{2,}", " ", text).strip()


def read_new(token, channel, after):
    """Messages after an ID, oldest first."""
    found = []
    for _ in range(5):
        page = discord("GET", f"channels/{channel}/messages?limit=100&after={after}", token)
        found += page
        if len(page) < 100:
            break
        after = max(int(m["id"]) for m in page)
    return sorted(found, key=lambda m: int(m["id"]))


def comments_in(post):
    """The YouTube comments that a post on the wall shows, top to bottom (None for one without a link)."""
    links = [COMMENT_LINK.search(e.get("description") or "") for e in post.get("embeds", [])]
    return [m and m[1] for m in links] if any(links) else []


def pick(comments, text):
    """(comment, text). A post with several comments, like the top 5, needs the number of the one that is meant."""
    if len(comments) == 1:
        return comments[0], text
    m = re.match(r"#?(\d{1,2})(?:[.):,-]+\s*|\s+)(?=\S)", text)
    if not m or not 1 <= int(m[1]) <= len(comments):
        raise Refused(f"that post has {len(comments)} comments in it. Reply again and start with the number of the one "
                      "you mean, counting from the top, like this: `2 thank you!`")
    if not comments[int(m[1]) - 1]:
        raise Refused("I can't find that comment on YouTube")
    return comments[int(m[1]) - 1], text[m.end():]


def react(token, channel, message, emoji):
    try:
        discord("PUT", f"channels/{channel}/messages/{message}/reactions/{urllib.parse.quote(emoji)}/@me", token)
    except (DiscordError, urllib.error.URLError, TimeoutError) as e:
        log(f"::warning::Could not react {emoji}: {e}")  # the reply itself is already handled


def tell(token, channel, message, text):
    try:
        discord("POST", f"channels/{channel}/messages", token, {
            "content": text, "allowed_mentions": {"parse": []},
            "message_reference": {"message_id": message, "fail_if_not_exists": False}})
    except (DiscordError, urllib.error.URLError, TimeoutError) as e:
        log(f"::warning::Could not write in the channel: {e}")


# ---------------------------------------------------------------- the job

def send_replies(token, guild_id, channel, yt_channel, memory, moment, save):
    """Handle the owner's new replies. `memory` keeps the last message that is done; `save` stores it."""
    memory.setdefault("since", snowflake(moment - HEAD_START))
    new = read_new(token, channel, memory["since"])
    replies = [m for m in new if m.get("type") == REPLY and not m["author"].get("bot") and m.get("referenced_message")]
    if replies:
        me = discord("GET", "users/@me", token)["id"]
        may = {discord("GET", f"guilds/{guild_id}", token)["owner_id"]} | set(re.findall(r"\d+", env("REPLY_USER_IDS")))
        replies = [m for m in replies if m["author"]["id"] in may and m["referenced_message"]["author"]["id"] == me]
        for m in replies:
            post = m["referenced_message"]
            if not post.get("embeds"):   # in case Discord left the comment out of the copy inside the reply
                post = discord("GET", f"channels/{channel}/messages/{post['id']}", token)
            m["comments"] = comments_in(post)
        replies = [m for m in replies if m["comments"]]
    if not replies:
        if new:
            memory["since"] = int(new[-1]["id"])
        return 0

    try:
        access = sign_in(login(), yt_channel)
    except LoginProblem as e:
        if not memory.get("told"):
            tell(token, channel, replies[0]["id"], f"⚠️ I can't answer on YouTube yet: {e}. "
                 "I'll post this as soon as the login is fixed.")
            memory["told"] = True
        raise RuntimeError(f"YouTube login: {e}") from None
    except Temporary as e:
        raise RuntimeError(str(e)) from None
    memory.pop("told", None)

    sent = 0
    for m in replies[:MAX_REPLIES]:
        try:
            text = for_youtube(m)
            if not m.get("content") and not m.get("attachments") and not m.get("sticker_items"):
                raise Refused("I can't read that message. Reply again and leave the **@ ON** next to the message box")
            if not text:
                raise Refused("YouTube replies can only have words and normal emojis")
            target, text = pick(m["comments"], text)
            answer_comment(access, yt_channel, target, text, sent_at(m["id"]))
        except Refused as e:
            react(token, channel, m["id"], "❌")
            tell(token, channel, m["id"], f"❌ Not posted on YouTube: {e}.")
            log(f"Not posted: {e}")
        except LoginProblem as e:
            raise RuntimeError(f"YouTube login: {e}") from None
        except Temporary as e:
            if moment - sent_at(m["id"]) < GIVE_UP:
                raise RuntimeError(str(e)) from None
            react(token, channel, m["id"], "❌")
            tell(token, channel, m["id"], "❌ Not posted on YouTube: it didn't work for a whole day, so I stopped trying.")
        else:
            react(token, channel, m["id"], "✅")
            sent += 1
        memory["since"] = int(m["id"])
        save()
        time.sleep(.5)
    if len(replies) <= MAX_REPLIES:
        memory["since"] = int(new[-1]["id"])
    return sent
