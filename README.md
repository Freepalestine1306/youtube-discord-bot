# YouTube → Discord upload bot

Every time a new video or Short goes public on your YouTube channel, this bot posts it in a Discord channel:

> ⚡ New Short from **YouPepsi**!
> **Fortnite aura edit**
> https://www.youtube.com/shorts/…

Discord turns the link into a playable video preview. Normal videos get the 🎬 "just uploaded a new video!" message instead.

It runs for free on GitHub, every 10 minutes, so your computer doesn't need to stay on. It remembers what it already posted, so nothing gets posted twice, and it never spams your old videos.

Setup takes about 10 minutes.

---

## 1. Make a Discord webhook

A webhook lets the bot post in one channel.

1. In Discord, hover over the channel where the posts should go and click the ⚙️ gear (**Edit Channel**).
2. Go to **Integrations → Webhooks → New Webhook**.
3. Give it a name (for example *YouPepsi Uploads*) and, if you like, your channel logo as its picture. That name and picture are what people will see on the posts.
4. Click **Copy Webhook URL** and keep it somewhere for step 4.

You need the **Manage Webhooks** permission on the server (server owners have it).

> Treat the webhook URL like a password: anyone who has it can post in that channel.

## 2. Find your YouTube channel ID

1. Sign in to YouTube with the channel's account.
2. Open **youtube.com/account_advanced**.
3. Copy the **Channel ID**. It starts with `UC` and is 24 characters long.

Your @handle won't work here; it has to be the `UC…` ID.

## 3. Put the bot on GitHub

1. Make a free account at github.com if you don't have one.
2. Click **+ → New repository**. Name it `youtube-discord-bot`, choose **Public**, and click **Create repository**.
   * Public is fine: your webhook URL goes into GitHub *Secrets* (step 4), which nobody can see, even in a public repo. Public repos also get unlimited free running time.
   * If you'd rather make it private, private repos only get a monthly allowance of free minutes, and checking every 10 minutes would use it up. In that case, change `*/10` to `*/30` in the workflow file (checks every 30 minutes).
3. On the new repo page, click **uploading an existing file**, drag in `youtube_to_discord.py` and `README.md`, and click **Commit changes**.
4. Click **Add file → Create new file**. For the name, type exactly:
   `.github/workflows/youtube-to-discord.yml`
   (typing the `/` makes the folders). Paste in the contents of that file from this folder, then **Commit changes**.

If you use git, you can instead unzip this folder and push it as-is.

## 4. Add your settings

In the repo, go to **Settings → Secrets and variables → Actions**.

* **Secrets** tab → **New repository secret**
  * Name: `DISCORD_WEBHOOK_URL`, Value: the webhook URL from step 1
* **Variables** tab → **New repository variable**
  * Name: `YOUTUBE_CHANNEL_ID`, Value: the `UC…` ID from step 2

## 5. Turn it on and test it

1. Open the **Actions** tab. If GitHub asks, click to enable workflows.
2. Click **YouTube to Discord** on the left → **Run workflow** → tick **"Post my newest video to Discord now, as a test"** → **Run workflow**.
3. In about 30 seconds your newest video should appear in Discord. The test doesn't change anything.

That's it. From now on it checks every 10 minutes. The first normal run quietly notes your existing videos without posting them; after that, every new upload gets posted.

---

## Optional extras

Add these in the same **Settings → Secrets and variables → Actions** page.

| Name | Type | What it does |
|---|---|---|
| `DISCORD_PING` | Variable | Pings people with each post. `@everyone`, `@here`, or a role as `<@&ROLE_ID>` (turn on Developer Mode in Discord, then right-click the role → **Copy Role ID**). |
| `MESSAGE_VIDEO` | Variable | Your own message for normal videos. |
| `MESSAGE_SHORT` | Variable | Your own message for Shorts. |
| `BOT_NAME` | Variable | Name shown on the posts (otherwise the webhook's name). |
| `YOUTUBE_API_KEY` | Secret | Makes the bot more reliable (see below). |

### Rocket League uploads (channels.json)

The `rocket_league` part of `channels.json` sends Rocket League uploads to #rocket-league-chit-chatting **instead of** #fortnite-chit-chatting. Every other channel still gets every upload, as before.

* An upload counts as Rocket League when its title says "Rocket League" or `#rocketleague` (or the description does, as long as the title doesn't say Fortnite).
* The Rocket League channel's webhook link goes in the secret `DISCORD_WEBHOOK_URL_10`. That slot is only used for Rocket League uploads.
* `instead_of_webhook_id` is the number in #fortnite-chit-chatting's webhook link (`.../webhooks/<number>/...`). If you ever make a new webhook there, put its number here.
* Until the secret is added, nothing changes.

### Role pings (channels.json)

The `role_pings` part of `channels.json` makes #fortnite-chit-chatting (channel 5) ping roles instead of @everyone. The same goes for Rocket League uploads, which go to #rocket-league-chit-chatting:

* Fortnite uploads ping **@Fortnite** and **@Upload Pings**.
* Rocket League uploads ping **@Rocket League** and **@Upload Pings**.
* Uploads about anything else ping only **@Upload Pings**.

Each role is written as `<@&ROLE_ID>`. To get a role's ID, turn on Developer Mode in Discord, then go to Server Settings → Roles → ⋯ → Copy Role ID.

### No ping in a channel by its webhook (channels.json)

`ping_by_webhook` sets the ping for a channel by its webhook ID, the number in `.../api/webhooks/<ID>/...` (never the secret part after it). It wins over every other ping setting. #general in the Youpepsi server (`1579835914782515200`) pings **@Upload Pings** on every upload.

### Upload Pings in every Youpepsi channel (channels.json)

`server_ping` makes every channel in the Youpepsi server ping **@Upload Pings** on every upload. Channel 1 is left out (`except`). Each run, the bot reads each webhook's own info to see which server it belongs to (it doesn't post anything to do this), so channels in other servers keep their own ping. `ping_by_webhook` still wins, and `role_pings` still adds the game's role in the game channels.

**Message placeholders:** `{ping}` `{channel}` `{title}` `{url}`. Type `\n` for a new line.
Example: `{ping} 🔥 {channel} dropped a new video: {title}\n{url}`

### YouTube API key (optional, recommended)

Without a key, the bot reads your channel's public RSS feed. That feed sometimes fails for a while. The bot handles it (it just tries again on the next run), but an announcement can come a little late. With a free API key it reads YouTube's official API instead and only falls back to the feed if that fails.

1. Go to **console.cloud.google.com** and create a project.
2. **APIs & Services → Library**, search **YouTube Data API v3**, click **Enable**.
3. **APIs & Services → Credentials → Create credentials → API key**. Restrict the key to *YouTube Data API v3*.
4. Add it as the secret `YOUTUBE_API_KEY`.

Each check uses 1 unit of the free 10,000-units-a-day quota, so checking every 10 minutes uses about 144 a day.

### Subscriber counter channel (sub_counter.py)

Renames a voice channel to show your subscriber count, like **📺 Subscribers: 250**. It runs after each "YouTube to Discord" run and only renames the channel when the number changes. It uses the same `YOUTUBE_API_KEY` as the thank-you bot. Until it's set up, its runs just say "isn't set up yet" and stay green.

1. **Make the bot:** discord.com/developers/applications → **New Application** → **Bot** → **Reset Token** → copy the token.
2. **Add it to your server:** **OAuth2 → URL Generator** → tick **bot**, then **Manage Channels** and **View Channels** → open the link → pick your server → **Authorize**.
3. **Make the channel:** create a voice channel, and in its permissions set **Connect** to ✗ for @everyone so nobody joins it. Turn on Developer Mode (User Settings → Advanced), right-click the channel → **Copy Channel ID**.
4. **On GitHub:** add the secret `SUB_COUNTER_BOT_TOKEN` (the token) and the variable `SUB_COUNTER_CHANNEL_ID` (the channel ID).
5. **Test:** Actions → **Subscriber counter** → **Run workflow**.

**Live GIF message (optional):** set the variable `SUB_GIF_CHANNEL_ID` to a text channel's ID and the bot keeps one message there, "🔴 LIVE sub count", with a GIF of the number rolling from the old count to the new one. It edits that same message whenever the count changes (no new pings). In that channel, give the bot **View Channel, Send Messages, Attach Files and Read Message History**. The GIF is drawn by `sub_gif.py` with the Lilita One font in `assets/` (SIL Open Font License, see `assets/OFL.txt`).

Optional variable `SUB_COUNTER_NAME` changes the channel name; put `{subs}` where the number goes, e.g. `🔴 YouPepsi subs: {subs}`.

### Discord events for scheduled videos (event_bot.py)

Every time you schedule a video on YouTube, the bot makes a Discord **event** for it, starting when the video comes out, with the thumbnail as its picture and the video link as its location. People click **Interested** and Discord reminds them when it starts. Making an event doesn't ping anyone.

It keeps the event up to date: move the time, change the title or thumbnail, and the event changes too. Unschedule or delete the video and the event goes away. Publish early and the event goes live right away. If you delete an event yourself in Discord, the bot leaves that video alone.

It runs after each "YouTube to Discord" run (no extra cron-job.org job) and makes the event in every server the bot is in. It uses the counter bot (`SUB_COUNTER_BOT_TOKEN`) unless you add a separate bot as the secret `EVENTS_BOT_TOKEN`.

**1. Let the bot make events:** in each server, Server Settings → Roles → the bot's role → Permissions → turn on **Create Events** → Save Changes.

**2. Let the bot see your scheduled videos.** Scheduled videos stay private until they come out, so the bot needs your YouTube login once. (Without it, it only sees Premieres.)

1. Go to **console.cloud.google.com** and pick the project you made the YouTube API key in.
2. Search for **Google Auth Platform** → **Get started**. App name: `YouPepsi bot`, your email → **Next** → Audience: **External** → **Next** → your email → **Next** → tick the agreement → **Continue** → **Create**.
3. **Audience** (left) → **Publish app** → **Confirm**. (If you skip this, the login stops working after 7 days.)
4. **Clients** (left) → **Create client** → Application type **Web application** → under *Authorized redirect URIs* click **Add URI** and paste `https://developers.google.com/oauthplayground` → **Create**. Copy the **Client ID** and **Client secret** (the secret is only shown now).
5. Open **developers.google.com/oauthplayground** → ⚙️ (top right) → tick **Use your own OAuth credentials** → paste the Client ID and secret.
6. In the box at the bottom of the list on the left (*Input your own scopes*), paste `https://www.googleapis.com/auth/youtube.readonly` → **Authorize APIs**.
7. Sign in with the account that owns YouPepsi (pick the YouPepsi channel if it asks). On "Google hasn't verified this app" click **Advanced** → **Go to YouPepsi bot** (it's your own app) → **Continue**.
8. Click **Exchange authorization code for tokens** and copy the **Refresh token**.
9. On GitHub, add three secrets: `YT_OAUTH_CLIENT_ID`, `YT_OAUTH_CLIENT_SECRET`, `YT_OAUTH_REFRESH_TOKEN`.

**3. Test:** Actions → **Discord events** → **Run workflow** → tick **Just check** → **Run workflow**. The log lists your scheduled videos without making anything.

Optional variables: `EVENTS_SERVER_IDS` (only these servers, comma-separated IDs), `EVENT_NAME` (default `{title}`), `EVENT_DESCRIPTION` (placeholders `{title}` `{channel}` `{kind}` `{icon}` `{url}` `{time}`), `EVENT_LENGTH_MINUTES` (default 60).
Each run uses about 3 units of YouTube quota, plus a 100-unit backup search every 2 hours (about 2,000 a day in total).
Discord lets a bot rename a channel only twice every 10 minutes, so on a busy day the number can lag a few minutes. YouTube also rounds counts above 1,000 (e.g. 1,234 shows as 1,230).

### Fan bot: party, recap, poll and comment wall (fan_bot.py)

Runs after each "YouTube to Discord" run and posts as the counter bot (`SUB_COUNTER_BOT_TOKEN`).

* **Milestone party:** passing a goal (every 50 subs up to 1,000, then every 500) posts a confetti GIF in **#announcements** and pings @Upload Pings.
* **Weekly recap:** Sundays at 3 PM Riyadh time in **#announcements**: new subs, views, uploads, the top video and a chart of your subs growing (from `sub_history.json`).
* **Weekly poll:** Fridays at 4 PM in **#clips-and-highlights**, open for 48 hours.
* **Video milestones:** when a video passes 1,000, 5,000, 10,000, 25,000, 50,000, 100,000 views and so on, in **#clips-and-highlights**. Checked once an hour.
* **Video birthdays:** at 4 PM, videos that came out on this day in an earlier year, in **#clips-and-highlights**.
* **Fans of the month:** on the 1st at 3 PM in **#announcements**, the 3 people who commented on the most videos last month.
* **Monthly report:** on the 1st at 3 PM in **#announcements**: an animated GIF (`month_gif.py`) with last month's real numbers: subs, views, uploads, likes, comments, your sub chart, videos per month and the best video.
* **Comment wall:** new YouTube comments in **#comments**, each in its own message. Make that channel to turn it on. Links are removed and comments with swear words are skipped.
* **Top comments:** Sundays at 3 PM in **#comments**: the 5 most-liked comments from the past 7 days.
* **Fan answers:** when a fan writes under a YouTube comment where YouPepsi said something, it shows up in **#comments** too. You can answer it from Discord like any other comment.
* **Question of the day:** every day at 5 PM in **#general**. The questions are in `questions.txt`, one per line, so you can add your own. A line like `08-17: ...` is asked on that date. Fans answer with Discord's **Reply** on the question. A day later, the answer that the most people reacted to gets posted and its writer pinged (your own answers don't count).
* **Guess the video:** Mondays and Wednesdays at 6 PM in **#general**: a very zoomed-in part of one of your thumbnails and a poll with 4 titles: two from the same game and two from another one. Only gaming and anime videos are used (the list `GAMES` in `fan_games.py`). A day later the bot posts the answer and who got it right.
* **Fan clip of the week:** Saturdays at 5 PM: the clip in **#fan-clips** that the most people reacted to goes in **#clips-and-highlights**, and the winner gets pinged. Your own clips don't count. For this, turn on **Message Content Intent**: discord.com/developers/applications → your bot → **Bot** → *Message Content Intent*. Without it the bot can't tell a clip from a normal message, so any message with reactions may win.

Channels are found by name. To use another one, set its ID as the variable `MILESTONE_CHANNEL_ID`, `RECAP_CHANNEL_ID`, `POLL_CHANNEL_ID`, `COMMENTS_CHANNEL_ID`, `VIDEO_MILESTONE_CHANNEL_ID`, `BIRTHDAY_CHANNEL_ID`, `FANS_CHANNEL_ID`, `MONTH_CHANNEL_ID`, `QUESTION_CHANNEL_ID`, `GUESS_CHANNEL_ID`, `CLIP_CHANNEL_ID` or `FAN_CLIPS_CHANNEL_ID` (where fans post their clips) (`off` turns that feature off). `COMMENTS_BLOCK_WORDS` (comma-separated) blocks extra words.

**Permissions for the bot's role:** Send Messages, Embed Links, Attach Files, Create Polls, Read Message History, and Mention @everyone, @here and All Roles (for the party ping).

#### Reply on YouTube from Discord (youtube_reply.py)

In **#comments**, use Discord's **Reply** on a comment the bot posted, and the bot puts your text under that comment on YouTube, as your channel. It takes up to about 6 minutes, then the bot reacts with ✅ (or ❌ and says why).

* Only the **server owner** can do this. Anyone else's replies stay in Discord. To let someone else answer as your channel, put their Discord user ID in the variable `REPLY_USER_IDS` (comma-separated).
* Leave the **@ ON** when you reply, or the bot can't read the message. (Not needed when *Message Content Intent* is on.)
* On a post with several comments (like the top 5), start with the number of the one you mean, counting from the top: `2 thank you!` The number isn't posted.
* Only words and normal emojis go to YouTube. Pictures, stickers and server emojis are left out.
* Editing or deleting the message in Discord later doesn't change YouTube.

**Setup.** The Discord events login may only *read* YouTube, so this needs a second one that may write. It uses the same Google app (its client ID and secret are already on GitHub):

1. Open **developers.google.com/oauthplayground** → ⚙️ (top right) → tick **Use your own OAuth credentials** → paste the Client ID and Client secret of `YouPepsi bot`. (Lost the secret? console.cloud.google.com → **Google Auth Platform** → **Clients** → your client → **Add secret**. Don't turn off the old one, the bots use it.)
2. In *Input your own scopes* (bottom left), paste `https://www.googleapis.com/auth/youtube.force-ssl` → **Authorize APIs**.
3. Sign in and pick the **YouPepsi** channel → **Advanced** → **Go to YouPepsi bot** → **Continue**. Google says the app can manage your videos and comments: there is no smaller permission for writing comments. The bot only uses it to add replies.
4. **Exchange authorization code for tokens** → copy the **Refresh token**.
5. On GitHub: **Settings → Secrets and variables → Actions → New repository secret** → name `YT_REPLY_REFRESH_TOKEN`, paste the token.
6. In Discord, the bot needs **View Channel, Send Messages, Read Message History** and **Add Reactions** in #comments.
7. **Test:** Actions → **Fan bot** → **Run workflow** → `check`. The log should say *"the login works and may write comments"*.

Once `YT_REPLY_REFRESH_TOKEN` is there, the Discord events use it too, so there is only one login to keep working. If it stops, make a new token and put it in that one secret.

To turn replies off, delete the secret (the events then use `YT_OAUTH_REFRESH_TOKEN` again). Removing "YouPepsi bot" at myaccount.google.com/connections stops **every** token at once, so both bots need a new one after that.

**Test:** Actions → **Fan bot** → **Run workflow**. `check` looks at the setup and posts nothing; the others post a test without pinging. What it remembers is in `fan_state.json`.

---

## How it works

* GitHub runs `youtube_to_discord.py` every 10 minutes.
* It reads your channel's latest public uploads and compares them with `seen_videos.json`, the bot's list of videos it already posted. GitHub saves that file back into the repo after each run (you'll see "Update posted videos" commits; that's normal).
* For each new upload it checks whether it's a Short, then posts the right message, oldest first, so a batch of Shorts shows up in order.
* Safety rules: it never posts more than 10 at once, never posts videos older than 48 hours, and if Discord refuses a message, it doesn't mark that video as done, so the next run tries again.

## If something goes wrong

* **I uploaded but nothing appeared yet.** GitHub's timer can run late at busy times (sometimes 15–30 minutes), and YouTube can take a few minutes to list a new upload. Check the **Actions** tab: each run's log says what it found.
* **GitHub emailed me that a run failed.** Open the run. "Discord refused the message" with 401/404 means the webhook was deleted or the URL is wrong: make a new webhook and update `DISCORD_WEBHOOK_URL`. The missed video is posted on the next successful run.
* **"doesn't look like a channel ID"**: you used the @handle or a link. Use the `UC…` ID from step 2.
* **The schedule got paused.** GitHub pauses schedules in public repos with no activity for 60 days. The workflow refreshes itself to prevent that, but if GitHub ever shows "This scheduled workflow is disabled", click **Enable workflow** on the Actions tab.
* **A Short was announced as a video, or the other way round.** Shorts detection is a best guess from YouTube's Shorts link. The link still opens the right video either way.

## Running it on your own computer instead

If you have a computer that's always on, you can skip GitHub. You need Python 3.8+, nothing else.

macOS / Linux:
```
export DISCORD_WEBHOOK_URL="https://discord.com/api/webhooks/..."
export YOUTUBE_CHANNEL_ID="UC..."
python3 youtube_to_discord.py --loop 10
```

Windows (Command Prompt):
```
set DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/...
set YOUTUBE_CHANNEL_ID=UC...
python youtube_to_discord.py --loop 10
```

It checks every 10 minutes until you close the window.
