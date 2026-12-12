<p align="left">
  <img src="https://raw.githubusercontent.com/McHusky/discord-voice-announcer/main/icon.png" width="64" align="left" style="margin-right:15px;" />
</p>

# discord-voice-announcer

![Docker / GHCR](https://img.shields.io/badge/GHCR-Docker-blue)
![Unraid](https://img.shields.io/badge/Unraid-one%20container-orange)
![Discord](https://img.shields.io/badge/Discord-two%20bots-5865F2)

Two independent Discord bots, **VoiceAnnouncer (join)** and **VoiceAnnouncer (leave)**, announce when human users enter or leave voice channels. Both identities run in **one Docker container**, with separate Discord tokens, voice connections and announcement queues. A single slash command brings both into a channel temporarily so each listener can adjust their individual Discord volume.

**Designed for Unraid, GitHub Actions and GHCR**, in the style of the [discord-voice-tracker](https://github.com/McHusky/discord-voice-tracker) project. No database, persistent appdata directory or inbound port is needed.

---

## Features

- **Join bot:** `Max joined the channel.`
- **Leave bot (disconnect):** `Max left the channel.`
- **Leave bot (own channel switch):** `Max switched to channel Gaming.` — announced in the **previous** channel.
- **Leave bot (moderator move, when uniquely correlatable):** `Anna moved Max to channel Gaming.` — also spoken in the **previous** channel. This is a conservative, best-effort match against Discord's audit log, never a guaranteed identification.
- **Join bot (channel switch):** `Max joined the channel.` — announced in the **destination** channel.
- **Parallel playback:** the leave and join bots can announce the same move concurrently in two different channels.
- **All destination names:** the leave bot announces the actual destination voice channel name, **even if that channel is private, permission-restricted, or outside `VOICE_CHANNEL_IDS`**. The allowlist still controls where an announcement is played (the previous channel), not whether the destination is named.
- **No loops:** bot accounts, including the announcers themselves, are ignored.
- **Short voice presence:** bots join, speak and disconnect; they do not remain in channels permanently.
- **Faster join presence:** the join bot starts connecting to the destination voice channel immediately while the TTS audio is synthesized in parallel; it speaks once the audio is ready. It does **not** wait for the leave bot's moderator audit lookup.
- **Separate work queues:** events for each bot are serialized for that bot alone, while the two bots can operate concurrently.
- **Voice:** friendly female English Jenny Neural (`en-US-JennyNeural`), configurable speaking rate.
- **`/voiceannouncer-volume`:** both bots enter your voice channel together for 90 seconds, alternating short English test announcements roughly every 10 seconds. Right-click each bot to set **User Volume** or **Mute** for yourself.
- **Optional channel allowlist:** restrict monitoring to selected normal voice channels.
- **No privileged gateway intents** required; no access to voice recordings.

> **Moderator-move identification is best effort.** Discord's `MEMBER_MOVE` audit records include an executor, destination channel and a count, but **not a reliable moved-member ID**. Discord often aggregates multiple actions into one record and preserves its original creation timestamp. This version waits for delayed audit data and can recognize **a count increment by exactly one** when it observed the previous count before the voice switch. It still falls back to `Max switched to channel Gaming.` if evidence is missing or ambiguous; there is no guaranteed way to identify the person moved. The join bot is unaffected.

> **Limitations:** Discord's native bot join/leave sounds cannot be suppressed by this application. The leave bot may announce in an empty channel when the last human leaves or moves away (nobody will hear it). Each bot can connect to only one voice channel at a time **per guild**. The other bot remains free to work simultaneously.

---

## Requirements

- **Two distinct Discord bot applications** installed in the **same server**.
- Permission to add Discord bots and to run Docker on Unraid.
- **Guild Install** with `bot` and `applications.commands` scopes; **View Channels**, **Connect** and **Speak** permissions for each bot. **Use Voice Activity** may also be enabled. **The leave bot additionally needs the server-level `View Audit Log` permission** to attempt moderator identification. The join bot does not.
- Your Discord **Server ID**.
- Outbound Internet access to Discord and the online Microsoft Edge TTS service.
- A GHCR image built from this repository, or Docker for a local build.

The application does not require the privileged **Presence**, **Server Members** or **Message Content** intents. It uses the non-privileged **Voice States** intent.

## 1. Set up the Discord applications

Open the [Discord Developer Portal](https://discord.com/developers/applications).

1. **Existing app → Join bot:** Rename the existing app to **VoiceAnnouncer (join)**. Retain its original bot token and the server installation. If the bot username cannot contain spaces/parentheses, set that text as its **server nickname** instead.
2. **New app → Leave bot:** Create **VoiceAnnouncer (leave)** and obtain its **different** bot token.
3. For **both** apps, under **Installation**, enable **Guild Install** with scopes `bot` and `applications.commands`. Grant View Channels, Connect and Speak (and optionally Use Voice Activity).
   - For the **leave bot only**, additionally grant **View Audit Log** (`view_audit_log`) **on the Discord server** (Server Settings → Roles → the existing leave bot role). Do not grant Administrator. Changing the permissions listed under Developer Portal → Installation does **not** retroactively update the installed role. You do **not** need to remove/re-invite the bot when you edit its role on the server: save that role and restart the Unraid container. Without this permission, join/leave/switch speech still works, but moderator names will not be identified.
4. Install both bots in the **same Discord server**. Leave Presence, Server Members and Message Content intents disabled.
5. Enable Discord Developer Mode, right-click the server and choose **Copy Server ID**.

The command `/voiceannouncer-volume` belongs to the **join application's** global command registration. The leave application does not expose a separate command. Discord controls whether commands appear in the small bot-profile command panel; they should be accessible in channels where you can use application commands.

**Keep both tokens secret.** Store them only in Unraid's masked variables, or a local ignored `.env` file. Do not commit tokens to GitHub or paste them into chat.

## 2. Publish the repository and Docker image

This GitHub project is intended for `McHusky/discord-voice-announcer`.

1. Replace the files in the repository with the contents of this package. **Remove obsolete tracked files**, including the old `compose.paired.yaml` and `unraid-templates/discord-voice-announcer-leave.xml`. A Git commit using `git add -A` records both additions and deletions; uploading in the GitHub web UI alone does not delete old files.
2. Commit/push to the `main` branch.
3. Open the repository's **Actions** page. The included `.github/workflows/docker-publish.yml` runs tests and builds/pushes an amd64 image to GHCR.
4. Under GitHub **Packages**, make the `discord-voice-announcer` container package **Public**, or configure Unraid with GHCR credentials. Ensure the package has finished publishing before adding the container.

Published image:

```text
ghcr.io/mchusky/discord-voice-announcer:latest
```

The workflow requires GitHub Actions enabled and `GITHUB_TOKEN` package write permission (granted in the workflow); no personal access token is hard-coded in the repository.

## 3. Fresh installation on Unraid (recommended)

**Stop and remove all OLD Voice Announcer containers** (the previous join and leave deployments) first. Do **not** remove the two Discord applications from your Discord server.

1. Open an **Unraid Terminal**.
2. Install the *initial* user template **after the updated file is on GitHub**:

   ```bash
   mkdir -p /boot/config/plugins/dockerMan/templates-user
   wget -O /boot/config/plugins/dockerMan/templates-user/discord-voice-announcer-template.xml \
     https://raw.githubusercontent.com/McHusky/discord-voice-announcer/main/unraid-templates/discord-voice-announcer.xml
   ```

3. In **Unraid → Docker → Add Container**, select the **discord-voice-announcer** user template. Check that it has **both token fields**; do not select an old single-bot template. Unraid saves the installed container's configuration separately as `my-discord-voice-announcer.xml`. Avoid overwriting this `my-` file with a downloaded template: it may contain your tokens and other settings.
4. Enter **both distinct tokens** and the server ID:

   | Variable | Value |
   | --- | --- |
   | `DISCORD_TOKEN_JOIN` | **Join** bot token (masked; required) |
   | `DISCORD_TOKEN_LEAVE` | **Leave** bot token (masked; required) |
   | `GUILD_ID` | Discord server ID (required) |
   | `VOICE_CHANNEL_IDS` | Blank for all regular voice channels; optional comma-separated channel IDs |
   | `TTS_VOICE` | `en-US-JennyNeural` |
   | `TTS_RATE` | `-5%` |
   | `TTS_TIMEOUT_SECONDS` | `25` |
   | `LOG_LEVEL` | `INFO` |

5. Leave the network type as **bridge**; no port mappings or appdata paths are needed. Choose **Apply** to pull and launch the image.
6. Verify that **both** Discord bot accounts show as online. Open the Unraid container log; look for both `mode=join` and `mode=leave` startup messages. Logs are locally rotated at 10 MB × 3 files.
7. Test a join, a disconnect, a self-switch between two channels (including a **private** destination), a **single moderator drag-and-drop move** and `/voiceannouncer-volume`. For the moderator test, keep at least one other person in the **old** channel to hear the spoken result. Self-switch: leave bot says `Max switched to channel Gaming.` in the **old** channel; join bot says `Max joined the channel.` in the **new** one. For a uniquely matched moderator move, the leave bot instead says `Anna moved Max to channel Gaming.`. If Discord's audit record is absent or ambiguous, the original switch sentence is intentionally retained. The leave bot may wait several seconds for audit information, but the join bot starts connecting independently while its TTS is being generated. The join bot still serializes its **own** announcements, and Discord voice connection setup can take time.

**Important:** Each token must appear in **one running container only**. Never restart the old separate leave container while the new paired instance uses that token.

### Updating an existing Unraid installation

For code updates such as faster join connections or moderator-move announcements, **do not download or replace your Unraid XML**. Push the changed repository files to GitHub, wait for the GHCR image build, then use **Force Update** on the existing container. Your stored `DISCORD_TOKEN_JOIN`, `DISCORD_TOKEN_LEAVE` and `GUILD_ID` remain unchanged. Unraid may cache the original installation template path; this is separate from the running bot and must not be fixed by overwriting `my-discord-voice-announcer.xml`.

For additional step-by-step guidance in German, see [UNRAID_SETUP_DE.md](UNRAID_SETUP_DE.md).

## 4. Command and audio behavior

Run `/voiceannouncer-volume` in a text channel on the configured server while connected to a regular voice channel.

- Both announcers finish any already queued audio and then join **your current channel together**.
- The join bot and leave bot alternate short spoken samples for **90 seconds**.
- Right-click each bot in the voice participant list and adjust **User Volume**, or **Mute** it. The setting affects **only your own Discord client**; the bot cannot change your personal volume through the API.
- Each bot disconnects after the adjustment window. A per-user cooldown and queue limits avoid repeated abuse; stale queued announcements are dropped.

During normal events, each bot generates an MP3 in temporary storage, joins the relevant channel, speaks, disconnects, and removes the MP3. Neither bot records or listens to conversation audio (`self_deaf=True`).

## 5. Local Docker Compose (alternative)

The default `compose.yaml` also runs the two applications in **one** container:

```bash
cp .env.example .env
# Edit .env locally and set both DISCORD_TOKEN_JOIN and DISCORD_TOKEN_LEAVE
# plus GUILD_ID. Never commit .env.
docker compose up -d --build
docker compose logs -f
```

Both Docker Compose and Unraid pass `DISCORD_TOKEN_JOIN` and `DISCORD_TOKEN_LEAVE` directly to the container. Both bots start automatically; there is no mode setting. Do not run both Docker Compose and Unraid's container template at the same time.

## 6. Troubleshooting

| Problem | Check |
| --- | --- |
| Container exits at startup | Ensure both `DISCORD_TOKEN_JOIN` and `DISCORD_TOKEN_LEAVE` are present, valid and different; check logs. Missing tokens intentionally prevent startup. |
| Only one bot comes online | Check the relevant bot token, bot installation and Discord gateway connection in the container logs. |
| One bot keeps disconnecting | Ensure no old container/process is logged in with the same token. |
| Bot is online but silent | Check View Channels, Connect and Speak in the target channel; check outbound Discord/Edge TTS connectivity. |
| Join bot still connects slowly | The join bot now initiates its voice connection in parallel with TTS generation. If it is still delayed, inspect concurrent join announcements, Discord voice connection latency and connectivity to Edge TTS; its own voice queue is serialized. Enable `LOG_LEVEL=DEBUG` temporarily to see when the join connection starts after the event. |
| A moderator move is only announced as "switched" | Check **View Audit Log** on the leave bot's actual Discord server role, then restart Unraid. Check the `Move audit preflight` and `Moderator move` lines in the container logs (command below). Audit records can be late, aggregate previous moves or lack identity information; the safe fallback is intentional. A genuine move can still be unidentifiable through Discord's API. |
| Command missing | Check `applications.commands` scope and Discord **Server Settings → Integrations**; command is installed on the **join** app only. Global command updates may take time to appear. |
| Extra native join/leave sounds | Those come from the Discord clients and cannot be disabled by a bot server-side. |
| No speech after last human leaves | Nobody is in the channel to hear it, even if the leave bot temporarily joins. |
| Commands seem to be duplicated | Ensure previous bot containers are stopped and restarted on the current image. Legacy guild-scoped commands are cleared on startup. |
| No logs | In Unraid, inspect the currently running container and ensure the new XML template with rotated logs was used. |

Useful Unraid command:

```bash
docker logs --tail 200 discord-voice-announcer 2>&1 | grep -Ei 'Move audit|Moderator move|Forbidden|permission'
```

## Security and privacy

- Discord tokens are secrets. The XML masks them in Unraid's editor; they still exist in Docker container configuration, accessible to administrators. Never include tokens in logs or issues.
- User **display names** (including identifiable moderators when a move is confidently matched) and the names of **all destination voice channels (including private/restricted channels)** are sent to an external Microsoft Edge TTS service. A destination name can also be heard by listeners in the previous channel who would not otherwise be able to view the destination. This is intentional for this server; ensure members are informed. Edge TTS uses an online, unofficial endpoint that may change or become unavailable.
- No incoming network ports, database, persistent volume, recorded voice or message-content access.
- Runtime: unprivileged container user, read-only root filesystem, temporary audio in `/tmp` tmpfs, limited container logs.

## License

[MIT](LICENSE).
