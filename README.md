<p align="left">
  <img src="https://raw.githubusercontent.com/McHusky/discord-voice-announcer/main/icon.png" width="64" align="left" style="margin-right:15px;" />
</p>

# discord-voice-announcer

![GHCR](https://img.shields.io/badge/GHCR-Docker-blue)
![Unraid](https://img.shields.io/badge/Unraid-template-orange)

A lightweight Discord Gateway bot that announces when someone joins or leaves a voice channel using a friendly English text-to-speech voice.

The bot listens for voice-state changes, briefly joins the affected channel, plays an announcement and disconnects again. It is designed for self-hosted Unraid environments without persistent voice connections, inbound ports or a database.

---

## Features

- Discord Gateway events (no polling)
- Automatic voice-channel join and leave announcements
- Channel switches announced as a leave in the old channel and a join in the new one
- Female English voice by default: **Microsoft Jenny Neural** (`en-US-JennyNeural`)
- Sequential announcement queue to handle events across multiple voice channels
- Optional voice-channel allowlist and leave-announcement toggle
- Global `/voiceannouncer-volume` slash command, discoverable from the bot profile, for personal volume/mute setup (usable only on the configured server)
- No inbound ports, database or persistent voice connection
- Unraid Docker template and automated GHCR image builds via GitHub Actions

---

# Requirements

- A Discord Bot Token and your Discord Server ID
- Bot permissions: **View Channels**, **Connect** and **Speak** (plus **Use Voice Activity** if your channel settings require it)
- Outbound internet access to Discord and the Microsoft Edge online TTS service
- Unraid with Docker enabled (or another Docker host with `linux/amd64` support)
- **No privileged Gateway intents required**: SERVER MEMBERS INTENT, MESSAGE CONTENT INTENT and PRESENCE INTENT can remain disabled

---

# 1️⃣ Create a Discord Bot

## Step 1 – Open Developer Portal

Go to: https://discord.com/developers/applications

## Step 2 – Create Application

- Click **New Application**
- Choose a name (e.g. **Discord Voice Announcer**)
- Click **Create**

## Step 3 – Configure the Bot

- Open **Bot** in the left sidebar
- A bot user is normally created automatically; if **Add Bot** is shown, click it
- Keep **Public Bot** disabled if only you should be allowed to invite it

## Step 4 – Gateway Intents

Under **Bot → Privileged Gateway Intents**, leave these disabled:

- **PRESENCE INTENT**
- **SERVER MEMBERS INTENT**
- **MESSAGE CONTENT INTENT**

The bot uses the regular `GUILD_VOICE_STATES` Gateway intent, which does not require a privileged-intent switch in the Developer Portal.

## Step 5 – Invite the Bot to Your Server

Go to **Installation** (or **OAuth2 → URL Generator**).

**Scope**

- `bot`
- `applications.commands` (required for the slash command and its discovery in the bot profile)

**Bot Permissions**

- View Channels
- Connect
- Speak
- Use Voice Activity (recommended)

Copy the installation URL, open it in your browser and add the bot to your server. **Administrator** permission is not required.

## Step 6 – Copy the Token and Server ID

- Under **Bot → Token**, click **Reset Token** if necessary, then copy your bot token
- In Discord, enable **User Settings → Advanced → Developer Mode**
- Right-click your server → **Copy Server ID**

⚠️ Keep your bot token secret. Never commit it to GitHub.

---

# 2️⃣ Installing

### 📦 Using the Template in Unraid (Recommended)

First publish the project to **`McHusky/discord-voice-announcer`**, let the included GitHub Actions workflow build `ghcr.io/mchusky/discord-voice-announcer:latest`, and make the GHCR package public (or otherwise accessible to Unraid).

**The GitHub repository and container image must exist before the following download/install steps will work.**

For the initial installation only, run this command in the Unraid terminal:

```bash
mkdir -p /boot/config/plugins/dockerMan/templates-user
wget -O /boot/config/plugins/dockerMan/templates-user/discord-voice-announcer.xml \
  https://raw.githubusercontent.com/McHusky/discord-voice-announcer/main/unraid-templates/discord-voice-announcer.xml
```

Then in Unraid:

1. Go to **Docker → Add Container**
2. Select the **discord-voice-announcer** template
3. Fill in the variables:

| Variable | Description |
| --- | --- |
| `DISCORD_TOKEN` | Your secret Discord Bot Token (masked in Unraid) |
| `GUILD_ID` | Your Discord Server ID |
| `VOICE_CHANNEL_IDS` | Optional comma-separated voice-channel IDs; blank = all normal voice channels |
| `ANNOUNCE_LEAVES` | `true` (default) or `false` |
| `TTS_VOICE` | `en-US-JennyNeural` (default); e.g. `en-GB-SoniaNeural` |
| `TTS_RATE` | `-5%` (default); e.g. `+0%` or `+10%` |
| `TTS_TIMEOUT_SECONDS` | TTS request timeout; default `25` seconds |
| `LOG_LEVEL` | Default `WARNING` |

4. Click **Apply** and start the container

No port mappings, appdata folder or database are needed. The image includes FFmpeg and Opus support. The template uses a read-only filesystem, temporary RAM storage for generated audio and disabled Docker logging (`--log-driver=none`).

### 🛠 Alternative Installation (Manual CLI)

If you prefer not to use the Unraid template, you can run the container manually after its image has been published.

**Pull the image:**

```bash
docker pull ghcr.io/mchusky/discord-voice-announcer:latest
```

**Run the container:**

```bash
docker run -d \
  --name discord-voice-announcer \
  -e DISCORD_TOKEN="YOUR_DISCORD_BOT_TOKEN" \
  -e GUILD_ID="YOUR_SERVER_ID" \
  -e ANNOUNCE_LEAVES="true" \
  -e TTS_VOICE="en-US-JennyNeural" \
  -e TTS_RATE="-5%" \
  --restart unless-stopped \
  --init \
  --read-only \
  --tmpfs /tmp:rw,noexec,nosuid,size=64m \
  --log-driver=none \
  --cap-drop=ALL \
  --security-opt=no-new-privileges:true \
  ghcr.io/mchusky/discord-voice-announcer:latest
```

⚠️ Typing a token in a terminal command can expose it in shell history. The masked Unraid template field is recommended.

**Check container status:**

```bash
docker inspect discord-voice-announcer --format 'Status={{.State.Status}} ExitCode={{.State.ExitCode}}'
```

Normal `docker logs` output is unavailable while `--log-driver=none` is enabled.

---

# 3️⃣ Configure Voice Announcements

1. Enter your bot token as `DISCORD_TOKEN` and server ID as `GUILD_ID` in Unraid.
2. Leave `VOICE_CHANNEL_IDS` empty to monitor **all regular voice channels**. To restrict the bot, enable Discord Developer Mode, right-click the desired voice channels, copy their IDs and enter them separated by commas.
3. Keep `ANNOUNCE_LEAVES=true` to announce departures, or set it to `false` to announce joins only.
4. Leave `TTS_VOICE=en-US-JennyNeural` and `TTS_RATE=-5%` for the default friendly female English voice.
5. Start the container, join a voice channel with a normal user account, and test joining, leaving and switching channels.

**Example spoken announcements:**

```text
Max joined the channel.
Max left the channel.
```

The bot generates the short audio clip first, enters the voice channel to play it and disconnects immediately afterwards. It works through one voice action at a time because Discord allows only one active voice connection per bot per server. Multiple events may therefore be announced with a delay. Announcements queued for more than 45 seconds are discarded as stale (for example, during volume setup).

**Notes:**

- When the last person leaves a channel, the bot may still play a leave announcement there even though nobody remains to hear it.
- The bot ignores other bots, Stage channels and changes such as mute/deafen/video toggles.
- Each temporary bot connection can trigger Discord's normal join/leave sounds for listeners; the bot cannot disable those sounds on their behalf.
- If a voice channel is full or its permissions deny access, an announcement may be skipped.

---

# 🔊 Personal Volume and Mute (Discord)

Use the **`/voiceannouncer-volume`** slash command so that the bot stays visible long enough to configure its **individual user volume** in your Discord client.

1. Join a normal voice channel that the announcer monitors.
2. In any text channel on the server, type **`/voiceannouncer-volume`** and submit the command.
3. After pending announcements finish, the bot joins your voice channel for **90 seconds**.
4. Right-click **Discord Voice Announcer** in the voice participant list. Set **User Volume** (for example, **30%**) or choose **Mute**. On mobile, long-press the bot's profile and adjust its volume (set to **0%** if there is no individual mute option).
5. The bot plays a brief English test sentence about every **20 seconds** so you can hear the result. It disconnects automatically when the setup time expires.

**Bot profile commands:** `/voiceannouncer-volume` is registered **globally** so Discord can list it in the app/bot profile's **Commands** section. Click the bot avatar or name to open its profile. Depending on your Discord client, the command list may appear under **Commands**, **Try My Commands** or **View All Commands**. Command availability is still limited to server channels, and the bot additionally checks `GUILD_ID` before doing anything. Discord controls the exact layout and visibility of profile commands.

**Private command reply (English):**

> I'll join your voice channel for **90 seconds** after any pending announcements have finished. Right-click my name and adjust **User Volume** or select **Mute**. I'll play a short test announcement approximately every 20 seconds so you can check the volume. Your settings only affect what you hear, not other listeners.

All validation, cooldown and busy responses from the command are in English as well.

**This is a personal Discord setting.** Only you hear the changed volume; everyone else continues to hear the announcer at their own chosen level. The bot **cannot implement a true `/mute` or `/volume` command that changes just one listener's audio**: individual playback controls are managed by each Discord client, not by the bot API.

**Limits:** One volume-setup session may run or wait at a time, and a user can start a new session at most once every **120 seconds**. Since Discord allows only one voice connection per bot per server, join/leave announcements from other channels wait during the 90-second setup period; events older than 45 seconds are skipped. If you leave the channel, setup ends early. The bot's join and leave may still trigger Discord's normal notification sounds; changing the bot's volume does not silence those client notification sounds.

### If the slash command is missing

- Confirm the bot was installed with the `bot` and `applications.commands` scopes. If in doubt, re-authorize the application via the Discord Developer Portal's **Installation** page.
- Restart the container. The bot registers a **global** `/voiceannouncer-volume` command and removes the previous server-scoped version at startup; this prevents duplicates in the server.
- Global commands can take a little while to show in Discord's UI. Refresh/restart the Discord client and check the bot profile again.
- Verify `GUILD_ID` is the server where you run the command; the bot rejects calls from any other server.
- Ensure your role has Discord's **Use Application Commands** permission and check any per-command restrictions under **Server Settings → Integrations**.
- If profile discovery still differs from another bot, note that Discord controls the profile command panel; the bot cannot force the exact same visual layout on all clients.

**Do not use Server Mute:** that is a moderator action affecting everyone, not a personal preference.

---

# 🐞 Troubleshooting

#### Bot is offline or unresponsive

- Make sure the Unraid container is running and `DISCORD_TOKEN` and `GUILD_ID` are correct.
- Confirm the bot was invited to the same Discord server and can see the voice channels.
- Check that the Unraid host can reach Discord over the internet.

#### Bot does not join a voice channel

- Check **View Channels**, **Connect** and **Speak** permissions on that specific channel.
- Check `VOICE_CHANNEL_IDS` if you configured a channel allowlist.
- A full channel, temporary Discord voice problem or another pending announcement can delay/prevent the connection.

#### Bot joins but does not speak

- The container needs outbound internet access to the Microsoft Edge TTS service.
- Verify the container image was built with FFmpeg, Opus and the Discord voice dependencies.
- Try the default `TTS_VOICE=en-US-JennyNeural` and `TTS_RATE=-5%` settings.
- Edge TTS uses an unofficial service endpoint, so occasional outages or incompatibilities are possible.

#### Container stops immediately

Check its exit status:

```bash
docker inspect discord-voice-announcer --format 'ExitCode={{.State.ExitCode}} Error={{.State.Error}}'
```

Invalid or missing required variables can cause startup to fail. If needed, temporarily enable Docker logs in the Unraid container's advanced settings to diagnose the issue.

#### No Docker logs

This is intentional: the Unraid template sets `--log-driver=none` to avoid recording activity logs. For troubleshooting, temporarily remove that flag from **Extra Parameters**, recreate the container, and use `docker logs -f discord-voice-announcer`. Restore the flag afterwards if you want logging disabled.

#### Cannot download the image

Check that GitHub Actions successfully published `ghcr.io/mchusky/discord-voice-announcer:latest` and that the GHCR package is public or authenticated for your Unraid host.

---

# 🛡 Security Notes

- Never commit or share your Discord Bot Token. Store it in the masked Unraid template field.
- The bot joins voice channels with its microphone reception disabled (`self_deaf=True`) and does not record participants' audio.
- **Discord display names and the announcement text are sent to Microsoft Edge TTS** to synthesize speech. Inform server members about this external service.
- Generated MP3 files exist only temporarily in the container's `/tmp` RAM filesystem and are removed after playback.
- No database, permanent voice connection or inbound port is needed. Events missed while the bot is offline cannot be replayed.
- The container runs as a non-root user with a read-only filesystem and restricted Linux privileges.

---

# 📄 License

MIT. See [LICENSE](LICENSE).
