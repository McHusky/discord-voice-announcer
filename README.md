# discord-voice-announcer

A lightweight Discord voice bot for **Unraid** that announces when someone joins or leaves a voice channel. Inspired by [discord-voice-tracker](https://github.com/McHusky/discord-voice-tracker) and [discord-n8n-bot](https://github.com/McHusky/discord-n8n-bot).

The bot connects to Discord's Gateway continuously, **but only joins a voice channel long enough to play an announcement**, then disconnects. No slash commands, database, inbound ports, or persistent voice connection.

**Default voice:** female US English `en-US-JennyNeural` using `edge-tts`.

## Features

- **Join:** when Max enters a voice channel, the bot briefly joins and says `Max joined the channel.`, then leaves.
- **Leave:** when Max leaves, the bot briefly joins the previous channel, says `Max left the channel.`, then leaves.
- **Move:** announces the leave in the old channel, then the join in the new one.
- Ignores bots, mute/deafen/video changes, and Stage channels.
- Processes announcements sequentially, because Discord supports only one voice connection per bot per guild.
- Watches all regular voice channels in one server by default; optionally allowlist specific channel IDs.
- Privacy-friendly container: non-root process, read-only filesystem, ephemeral `/tmp` RAM storage, no volume or database.
- Similar to `discord-voice-tracker`: GitHub Actions publishes `:latest` to GHCR; Unraid installs from an XML template.

**Important:** The `left` announcement plays even if the last human has already left the channel. In that case no one hears it. Full channels, missing permissions, or temporary external TTS issues can prevent playback. Rapid bursts of events are queued and may be announced late; when the 100-event queue is full, new announcements are dropped.

## Requirements

- Unraid with Docker enabled (x86-64 / `linux/amd64`).
- A Discord bot token and server ID.
- Discord permissions: **View Channels**, **Connect**, **Speak** in the relevant voice channels. The bot can also need **Use Voice Activity** when restricted by server/channel settings.
- Outbound Internet access (Discord Gateway/Voice, plus Microsoft Edge online text-to-speech).
- No privileged Discord intents needed. The bot uses only `guilds` and `voice_states`; no Message Content, Presence, or Server Members intent.

## 1. Create and invite a Discord bot

1. Go to [Discord Developer Portal](https://discord.com/developers/applications) and create an application.
2. Open **Bot**, create/copy the bot token, and keep it private.
3. Under **Installation** / **OAuth2 URL Generator**, use the `bot` scope and grant **View Channels**, **Connect**, **Speak** (plus **Use Voice Activity** when needed). Invite the bot to the server. Administrator is **not** required.
4. Turn on Discord **User Settings > Advanced > Developer Mode**. Right-click the Discord server and **Copy Server ID** (`GUILD_ID`).
5. Optional: right-click any voice channels and **Copy Channel ID** if you want a restricted list.

## 2. Publish via GitHub Actions / GHCR

The following is intentionally designed for a **new** GitHub repository named **`McHusky/discord-voice-announcer`**. At the time this project ZIP is delivered, the repository/image is **not** created or published automatically.

1. Create the repository `discord-voice-announcer` in the `McHusky` account (choose an empty repo; do not generate a README there).
2. Upload/commit all files from this project, including hidden folders and `.github/workflows/docker-publish.yml`, to the `main` branch. **Never include a real `.env` or token.**
3. Open GitHub **Actions** and verify that **Test and publish Docker image to GHCR** succeeded.
4. Under your GitHub **Packages**, locate the `discord-voice-announcer` package and set its visibility to **Public** (GHCR packages may default to private). Otherwise Unraid cannot pull it anonymously.
5. The published image will be `ghcr.io/mchusky/discord-voice-announcer:latest`.

Every later push to `main` runs tests and publishes a new `:latest` image. Unraid still needs to pull/install the updated image; pushing code does not silently restart your existing container.

### Example Git commands

From the project folder on a computer that can push to your GitHub account:

```bash
git init -b main
git add .
git commit -m "Initial Unraid voice announcer"
git remote add origin https://github.com/McHusky/discord-voice-announcer.git
git push -u origin main
```

## 3. Install on Unraid (recommended)

**Only do this after the repository and GHCR image have been published.** In the Unraid Terminal:

```bash
mkdir -p /boot/config/plugins/dockerMan/templates-user
wget -O /boot/config/plugins/dockerMan/templates-user/discord-voice-announcer.xml \
  https://raw.githubusercontent.com/McHusky/discord-voice-announcer/main/unraid-templates/discord-voice-announcer.xml
```

Then:

1. Open **Unraid > Docker > Add Container**.
2. Choose the `discord-voice-announcer` user template from the template dropdown.
3. Set **DISCORD_TOKEN** and **GUILD_ID**. Keep the optional fields at their defaults unless required.
4. Click **Apply** to pull and run the container.
5. Enter a normal voice channel from a real Discord user account, and check that the bot joins, speaks, and leaves.

No ports, WebUI, mapped folders, database, n8n instance or GPU required. The image includes **FFmpeg and libopus**, so you don't need to install them on Unraid. Voice dependencies (`PyNaCl` and `davey`) are pinned explicitly: `discord.py[voice]` in 2.7.1 constrains `PyNaCl` to an older line, while `PyNaCl 1.6.2` includes the 2026 libsodium security fix. This newer combination is checked by the GitHub Docker build, but still needs a real Discord playback test.

### Environment variables

| Name | Required | Default | Meaning |
| --- | --- | --- | --- |
| `DISCORD_TOKEN` | Yes | - | Secret token, entered using Unraid's masked variable field. |
| `GUILD_ID` | Yes | - | Discord server ID. The older `DISCORD_GUILD_ID` name is also accepted in local configuration. |
| `VOICE_CHANNEL_IDS` | No | empty | Comma-separated list of voice-channel IDs; empty means all normal voice channels. |
| `ANNOUNCE_LEAVES` | No | `true` | Also announce departures. |
| `TTS_VOICE` | No | `en-US-JennyNeural` | Friendly female US English voice. Alternative: `en-GB-SoniaNeural`. |
| `TTS_RATE` | No | `-5%` | Rate such as `+0%`, `-5%`, `+10%`. |
| `TTS_TIMEOUT_SECONDS` | No | `25` | Timeout for online TTS generation. |
| `LOG_LEVEL` | No | `WARNING` | `DEBUG`, `INFO`, `WARNING` or `ERROR`. |

### Optional: Run with Docker Compose

If you want to run/build locally instead of using the Unraid XML template:

```bash
cp .env.example .env
# Edit .env and set your real token and server ID.
docker compose up --build -d
```

The included `compose.yaml` builds the same container with the same read-only/tmpfs protections, and disables Docker logging for privacy.

## Updating

Commit changes to `main`, wait for GitHub Actions to publish the new GHCR image, then update the container in Unraid by pulling the new image and recreating the container (for example via **Docker > Check for Updates** and **Apply Update**).

For troubleshooting status without Docker logs:

```bash
docker inspect discord-voice-announcer --format 'Status={{.State.Status}} ExitCode={{.State.ExitCode}} Error={{.State.Error}}'
```

The XML template intentionally sets `--log-driver=none` to avoid storing user activity logs, matching the privacy approach of the voice tracker. **For troubleshooting only**, edit the container's **Extra Parameters** in Unraid Advanced View and remove `--log-driver=none`; apply/recreate the container. This enables normal Docker logs for newly created containers:

```bash
docker logs -f discord-voice-announcer
```

Then restore `--log-driver=none` if you prefer not to store operational logs. The program avoids writing user display names in its logs.

## Troubleshooting

- **Cannot pull GHCR image**: the repo must be pushed, GitHub Actions must succeed, and the GHCR **package** must be public.
- **Container exits immediately**: check the required `DISCORD_TOKEN` and `GUILD_ID` fields and the exit status. Enable logs temporarily.
- **Bot online but does not speak**: ensure it has `View Channels`, `Connect`, `Speak` (and `Use Voice Activity` where necessary). Verify the specified `GUILD_ID` and optional channel IDs. Full voice channels may block it.
- **Bot joins but remains silent**: check TTS Internet reachability, `/tmp` settings, and FFmpeg/opus image build output; temporarily enable logs.
- **Last user left, but no one heard the announcement**: expected; the channel is empty by then.
- **TTS has intermittent failures**: `edge-tts` relies on an unofficial Microsoft online service; compatibility and uptime are not guaranteed.

## Privacy and security

- The bot never records or receives voice audio, and joins with `self_deaf=True`.
- Discord nicknames and the sentence being spoken **are sent to the third-party Microsoft Edge TTS service** for synthesis. Inform server members.
- MP3 files are created only in the temporary `/tmp` RAM filesystem and deleted immediately after playback.
- No event database or appdata. No inbound ports. Token is provided at runtime, never baked into the Docker image.
- Unraid masking prevents casual disclosure in the UI but Docker administrators can still inspect environment variables; protect admin access and backups.
- The read-only container uses `--cap-drop=ALL`, `--security-opt=no-new-privileges:true`, and a non-root process.

## Local tests

```bash
python -m unittest discover -s tests -v
python -m compileall -q bot.py config.py logic.py
```

These are local logic and configuration checks. A real voice call needs a valid token and a Discord server. A Docker build needs Docker to be available.

## License

MIT. See [LICENSE](LICENSE).
