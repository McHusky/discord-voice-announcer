"""Discord Voice Announcer: two independent bots in one container."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import tempfile
import time
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path

import discord
import edge_tts
from discord import app_commands
from dotenv import load_dotenv

from config import Settings, load_paired_settings
from logic import plan_channel_events
from move_audit import MoveAuditMatcher, MoveAuditRecord, VoiceSwitch

LOG = logging.getLogger("voice-announcer")

# A setup session occupies the guild's only bot voice connection. Keep it brief.
VOLUME_SETUP_SECONDS = 90
VOLUME_SAMPLE_INTERVAL_SECONDS = 20
VOLUME_SETUP_COOLDOWN_SECONDS = 120
# Do not narrate old events after another user has been calibrating the bot.
MAX_ANNOUNCEMENT_AGE_SECONDS = 45
VOLUME_TEST_MESSAGE = "This is the Discord Voice Announcer. You can adjust my volume now."
JOIN_VOLUME_TEST_MESSAGE = "This is the join announcer. Adjust my volume now."
LEAVE_VOLUME_TEST_MESSAGE = "This is the leave announcer. Adjust my volume now."
PAIR_QUEUE_WAIT_SECONDS = 120
PAIR_CONNECT_WAIT_SECONDS = 25
# Allow Discord to publish audit records before we correlate voice events.
MOVE_AUDIT_FIRST_CHECK_SECONDS = 0.8
MOVE_AUDIT_RETRY_SECONDS = 1.3
MOVE_AUDIT_MAX_ATTEMPTS = 6
MOVE_AUDIT_REQUEST_TIMEOUT_SECONDS = 4.0
MOVE_AUDIT_CACHE_SECONDS = 0.5


@dataclass(frozen=True)
class Announcement:
    channel_id: int
    display_name: str
    action: str  # "joined", "left", "switched" or "moved"
    created_at: float = field(default_factory=time.monotonic)
    destination_name: str | None = None
    mover_name: str | None = None

    @property
    def message(self) -> str:
        if self.action == "moved" and self.mover_name and self.destination_name:
            return f"{self.mover_name} moved {self.display_name} to channel {self.destination_name}."
        if self.action == "switched":
            if self.destination_name:
                return f"{self.display_name} switched to channel {self.destination_name}."
            # Defensive fallback for malformed/incomplete voice-state events.
            return f"{self.display_name} switched to another channel."
        return f"{self.display_name} {self.action} the channel."


@dataclass
class PairedVolumeSession:
    """Two-stage barrier: synthesize first, then connect both voice clients.

    Each voice connection belongs to a different Discord bot account. An
    error on either side releases the other side rather than hanging it.
    """

    prepared: set[str] = field(default_factory=set)
    connected: set[str] = field(default_factory=set)
    prepared_event: asyncio.Event = field(default_factory=asyncio.Event)
    connected_event: asyncio.Event = field(default_factory=asyncio.Event)
    failed: bool = False
    start_time: float | None = None

    async def wait_for(self, stage: str, mode: str) -> bool:
        if self.failed:
            return False
        roles = self.prepared if stage == "prepared" else self.connected
        event = self.prepared_event if stage == "prepared" else self.connected_event
        roles.add(mode)
        if roles == {"join", "leave"}:
            if stage == "connected":
                self.start_time = time.monotonic()
            event.set()
        try:
            await asyncio.wait_for(
                event.wait(), timeout=PAIR_QUEUE_WAIT_SECONDS if stage == "prepared" else PAIR_CONNECT_WAIT_SECONDS
            )
        except asyncio.TimeoutError:
            self.abort()
        return not self.failed

    def abort(self) -> None:
        self.failed = True
        self.prepared_event.set()
        self.connected_event.set()


@dataclass(frozen=True)
class VolumeSetup:
    channel_id: int
    requester: discord.Member
    paired: PairedVolumeSession | None = None


def spoken_name(value: str, *, fallback: str = "Someone") -> str:
    """Prevent multiline/very long names from creating lengthy audio."""
    cleaned = re.sub(r"[\r\n\t<>]", " ", value)
    return " ".join(cleaned.split())[:64].strip(" .") or fallback


class VoiceAnnouncer(discord.Client):
    def __init__(self, settings: Settings, *, enable_volume_command: bool = True) -> None:
        intents = discord.Intents.default()
        intents.guilds = True
        intents.voice_states = True
        # No privileged members, message content or presence intent required.
        super().__init__(intents=intents)
        self.settings = settings
        # Only used by paired mode: the join application owns the one command.
        self.partner: VoiceAnnouncer | None = None
        # Discord permits one active voice connection per bot per guild.
        # A single worker serializes announcements and temporary setup sessions.
        self.pending: asyncio.Queue[Announcement | VolumeSetup] = asyncio.Queue(maxsize=100)
        self.worker_task: asyncio.Task[None] | None = None
        self.volume_setup_pending = False
        self.last_volume_setup_by_user: dict[int, float] = {}
        # Used only by the leave identity. One log entry can represent several
        # members, so we match only a singular, very recent observation.
        self.move_matcher = MoveAuditMatcher()
        self.audit_cache: list[MoveAuditRecord] = []
        self.audit_cache_time = 0.0
        self.audit_lock = asyncio.Lock()
        self.audit_permission_warning_logged = False

        self.tree = app_commands.CommandTree(self)

        # Distinct command names avoid ambiguous autocomplete when both
        # Discord applications are installed on the same server.
        command_name = (
            "voiceannouncer-leave-volume"
            if settings.announce_mode == "leave"
            else "voiceannouncer-volume"
        )
        # Global registration allows Discord to surface the command in app UI,
        # but the Discord client controls whether it appears in the bot profile.
        # Discord still restricts invocation to guilds, and handle_adjust_volume
        # checks the exact GUILD_ID before performing any action.
        if enable_volume_command:
            @self.tree.command(
                name=command_name,
                description="Temporarily join your voice channel to adjust announcer volume.",
            )
            @app_commands.guild_only()
            @app_commands.allowed_installs(guilds=True, users=False)
            async def voiceannouncer_volume(interaction: discord.Interaction) -> None:
                await self.handle_adjust_volume(interaction)

    async def setup_hook(self) -> None:
        # Called once, unlike on_ready (may run again after gateway reconnect).
        self.worker_task = asyncio.create_task(self.announcement_worker())
        try:
            synced = await self.tree.sync()
            LOG.info("Registered %d global slash command(s) for mode %s.", len(synced), self.settings.announce_mode)
        except discord.HTTPException:
            # Do not remove the previous guild command if global sync failed.
            LOG.exception("Could not register global slash command. Check app installation scopes.")
            return

        # The original join bot registered /voiceannouncer-volume on this guild.
        # This cleanup touches only THIS Discord application, not the other bot.
        # Remove that old guild-scoped command to prevent duplicates/shadowing.
        guild = discord.Object(id=self.settings.guild_id)
        try:
            self.tree.clear_commands(guild=guild)
            await self.tree.sync(guild=guild)
            LOG.info("Removed legacy guild-scoped slash commands from guild ID %s.", self.settings.guild_id)
        except discord.HTTPException:
            LOG.exception("Could not remove the old guild-scoped command; the global command is already registered.")

    async def on_ready(self) -> None:
        LOG.info("Discord client ready as %s (mode=%s, guild_id=%s)",
                 self.user, self.settings.announce_mode, self.settings.guild_id)
        if self.settings.announce_mode != "leave":
            return
        guild = self.get_guild(self.settings.guild_id)
        if guild is None:
            LOG.warning("Move audit preflight: guild not available in leave bot cache.")
            return
        if not self.can_read_move_audit(guild):
            LOG.warning("Move audit preflight: View Audit Log permission MISSING for leave bot. "
                        "Grant it to the leave bot's actual server role and restart the container.")
            return
        try:
            entries = await asyncio.wait_for(
                self.read_recent_move_audits(guild), timeout=MOVE_AUDIT_REQUEST_TIMEOUT_SECONDS
            )
            LOG.info("Move audit preflight OK: leave bot can read %d recent MEMBER_MOVE entries.", len(entries))
        except discord.Forbidden:
            LOG.error("Move audit preflight FAILED (403 Forbidden). Check the leave bot role on the Discord server.")
        except (discord.HTTPException, asyncio.TimeoutError):
            LOG.warning("Move audit preflight: Discord audit API unavailable; will retry on a voice switch.")

    async def handle_adjust_volume(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        if guild is None or guild.id != self.settings.guild_id:
            await interaction.response.send_message("This command is only available in the configured Discord server.", ephemeral=True)
            return

        member = interaction.user
        if not isinstance(member, discord.Member):
            await interaction.response.send_message("I could not verify your server membership.", ephemeral=True)
            return
        member_voice = member.voice
        channel = member_voice.channel if member_voice is not None else None
        if not isinstance(channel, discord.VoiceChannel):
            await interaction.response.send_message("Please join a regular voice channel first.", ephemeral=True)
            return
        if self.settings.channel_ids and channel.id not in self.settings.channel_ids:
            await interaction.response.send_message("This voice channel is not enabled for the announcer.", ephemeral=True)
            return
        if not self.can_speak_in(channel):
            await interaction.response.send_message("I need permission to view, join, and speak in this voice channel.", ephemeral=True)
            return

        now = time.monotonic()
        last_setup = self.last_volume_setup_by_user.get(member.id)
        if last_setup is not None and now - last_setup < VOLUME_SETUP_COOLDOWN_SECONDS:
            wait = int(VOLUME_SETUP_COOLDOWN_SECONDS - (now - last_setup)) + 1
            await interaction.response.send_message(f"You can use this command again in {wait} seconds.", ephemeral=True)
            return
        if self.volume_setup_pending:
            await interaction.response.send_message("A volume adjustment session is already running or queued. Please try again afterwards.", ephemeral=True)
            return
        if self.pending.full():
            await interaction.response.send_message("The announcer is busy right now. Please try again later.", ephemeral=True)
            return

        other = self.partner
        if other is not None:
            if not other.is_ready():
                await interaction.response.send_message(
                    "The leave announcer is not connected yet. Please try again shortly.", ephemeral=True
                )
                return
            other_channel = other.get_channel(channel.id)
            if (not isinstance(other_channel, discord.VoiceChannel)
                    or (other.settings.channel_ids and channel.id not in other.settings.channel_ids)
                    or not other.can_speak_in(other_channel)):
                await interaction.response.send_message(
                    "The leave announcer cannot access this voice channel.", ephemeral=True
                )
                return
            if other.volume_setup_pending or other.pending.full():
                await interaction.response.send_message(
                    "The leave announcer is busy with another volume session. Please try again later.",
                    ephemeral=True,
                )
                return

        # No await between checking both queues and enqueuing both sessions.
        # This preserves one session at a time and the per-user cooldown.
        paired = PairedVolumeSession() if other is not None else None
        self.volume_setup_pending = True
        self.last_volume_setup_by_user[member.id] = now
        self.pending.put_nowait(VolumeSetup(channel.id, member, paired))
        if other is not None:
            other.volume_setup_pending = True
            other.last_volume_setup_by_user[member.id] = now
            other.pending.put_nowait(VolumeSetup(channel.id, member, paired))
            await interaction.response.send_message(
                "**Both announcers** will join your voice channel together for **90 seconds** "
                "after their queued announcements. Right-click each bot and choose "
                "**User Volume** or **Mute**. They will take turns playing short English "
                "test messages about every 10 seconds. Your settings affect only you.",
                ephemeral=True,
            )
        else:
            await interaction.response.send_message(
                "I'll join your voice channel for **90 seconds** after any pending announcements have finished. "
                "Right-click my name and adjust **User Volume** or select **Mute**. "
                "I'll play a short test announcement approximately every 20 seconds so you can check the volume. "
                "Your settings only affect what you hear, not other listeners.",
                ephemeral=True,
            )

    @staticmethod
    def can_read_move_audit(guild: discord.Guild) -> bool:
        """View Audit Log is only needed by the leave bot; no admin required."""
        me = getattr(guild, "me", None)
        permissions = getattr(me, "guild_permissions", None)
        return bool(getattr(permissions, "view_audit_log", False))

    async def read_recent_move_audits(self, guild: discord.Guild) -> list[MoveAuditRecord]:
        """Fetch audit counts; cache brief concurrent reads, preserve count baselines."""
        async with self.audit_lock:
            if time.monotonic() - self.audit_cache_time < MOVE_AUDIT_CACHE_SECONDS:
                return self.audit_cache
            records: list[MoveAuditRecord] = []
            async for entry in guild.audit_logs(limit=20, action=discord.AuditLogAction.member_move):
                extra = getattr(entry, "extra", None)
                dest = getattr(getattr(extra, "channel", None), "id", None)
                actor = getattr(entry, "user", None)
                actor_id = getattr(entry, "user_id", None) or getattr(actor, "id", None)
                if not isinstance(dest, int) or not isinstance(actor_id, int):
                    LOG.debug("Skipping incomplete MEMBER_MOVE audit entry: missing channel or actor ID.")
                    continue
                # Preserve the count even if the actor is not in the local
                # cache. Fetch missing names only for the current destination.
                actor_name = await self.resolve_audit_actor_name(guild, actor_id, actor, allow_fetch=False)
                target_id = getattr(getattr(entry, "target", None), "id", None)
                try:
                    count = int(getattr(extra, "count", 0))
                except (TypeError, ValueError):
                    continue
                records.append(MoveAuditRecord(
                    entry_id=entry.id,
                    actor_id=actor_id,
                    actor_name=spoken_name(actor_name) if actor_name else "",
                    destination_id=dest,
                    count=count,
                    created_at=entry.created_at,
                    target_id=target_id,
                ))
            self.audit_cache = records
            self.audit_cache_time = time.monotonic()
            self.move_matcher.observe_audits(records, datetime.now(timezone.utc))
            LOG.debug("Read %d MEMBER_MOVE audit entries from Discord.", len(records))
            return records

    async def resolve_audit_actor_name(self, guild: discord.Guild, actor_id: int, actor: object,
                                       *, allow_fetch: bool = True) -> str | None:
        """AuditLogEntry.user may be None even when Discord provides user_id."""
        # A member's server nickname is preferable to the global username.
        get_member = getattr(guild, "get_member", None)
        member = get_member(actor_id) if callable(get_member) else None
        if member is not None:
            name = getattr(member, "display_name", None) or getattr(member, "name", None)
            if name:
                return name
        name = getattr(actor, "display_name", None) or getattr(actor, "name", None)
        if name:
            return name
        get_user = getattr(self, "get_user", None)
        user = get_user(actor_id) if callable(get_user) else None
        name = getattr(user, "display_name", None) or getattr(user, "name", None)
        if name:
            return name
        fetch_user = getattr(self, "fetch_user", None)
        if allow_fetch and callable(fetch_user):
            try:
                user = await asyncio.wait_for(fetch_user(actor_id), timeout=2.0)
                return getattr(user, "display_name", None) or getattr(user, "name", None)
            except (discord.HTTPException, asyncio.TimeoutError):
                LOG.debug("Could not resolve member move executor name via Discord REST.")
        return None

    async def identify_mover(self, guild: discord.Guild, move: VoiceSwitch) -> str | None:
        """Best effort only; when uncertain, keep 'switched to channel X'."""
        if not self.can_read_move_audit(guild):
            if not self.audit_permission_warning_logged:
                LOG.warning(
                    "Leave announcer lacks View Audit Log: moderator move attribution disabled. "
                    "Ordinary channel-switch announcements still work."
                )
                self.audit_permission_warning_logged = True
            return None

        await asyncio.sleep(MOVE_AUDIT_FIRST_CHECK_SECONDS)
        last_records: list[MoveAuditRecord] = []
        for attempt in range(MOVE_AUDIT_MAX_ATTEMPTS):
            try:
                records = await asyncio.wait_for(
                    self.read_recent_move_audits(guild), timeout=MOVE_AUDIT_REQUEST_TIMEOUT_SECONDS
                )
            except discord.Forbidden:
                LOG.warning("Move audit request denied (403). Grant View Audit Log to the leave bot on the server.")
                return None
            except (discord.HTTPException, asyncio.TimeoutError):
                LOG.warning("Could not read move audit entries; using generic switch announcement.")
                return None
            except Exception:
                LOG.exception("Unexpected audit log error; using generic switch announcement.")
                return None
            # Discord sometimes sends the executor ID but not a User object.
            # Fetch at most two relevant missing actor names per attempt, not
            # every audit-log user in the server.
            missing_actors = [r for r in records if r.destination_id == move.destination_id and not r.actor_name]
            if missing_actors:
                resolved: dict[int, str] = {}
                for candidate in missing_actors[:2]:
                    if candidate.actor_id in resolved:
                        continue
                    resolved_name = await self.resolve_audit_actor_name(
                        guild, candidate.actor_id, None, allow_fetch=True
                    )
                    if resolved_name:
                        resolved[candidate.actor_id] = spoken_name(resolved_name)
                if resolved:
                    records = [
                        replace(r, actor_name=resolved[r.actor_id])
                        if not r.actor_name and r.actor_id in resolved else r
                        for r in records
                    ]
            last_records = records
            record = self.move_matcher.match(move, records)
            if record is not None:
                self.move_matcher.consume(record.entry_id, record.count)
                LOG.info("Moderator move matched via audit entry %s (destination channel ID %s, count %s).",
                         record.entry_id, move.destination_id, record.count)
                return record.actor_name
            if attempt + 1 < MOVE_AUDIT_MAX_ATTEMPTS:
                await asyncio.sleep(MOVE_AUDIT_RETRY_SECONDS)
        destination_records = [r for r in last_records if r.destination_id == move.destination_id]
        LOG.info(
            "Moderator move not identified for destination channel ID %s: %d audit entries read, "
            "%d for this destination (counts=%s; previously seen=%s). "
            "Missing, delayed, aggregated without baseline or ambiguous; using normal switch announcement.",
            move.destination_id, len(last_records), len(destination_records),
            [r.count for r in destination_records],
            [move.baseline_counts.get(r.entry_id) for r in destination_records],
        )
        return None

    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        if member.bot or member.guild.id != self.settings.guild_id:
            return

        previous_id = before.channel.id if before.channel else None
        current_id = after.channel.id if after.channel else None
        observed_move = None
        # Record *all* voice switches to catch competing moves, even when the
        # source channel itself is excluded by VOICE_CHANNEL_IDS.
        if (self.settings.announce_mode == "leave" and previous_id is not None
                and current_id is not None and previous_id != current_id
                and isinstance(after.channel, discord.VoiceChannel)
                and isinstance(getattr(member, "id", None), int)):
            observed_move = self.move_matcher.record(
                member.id, current_id, datetime.now(timezone.utc)
            )
        events = plan_channel_events(
            previous_id,
            current_id,
            self.settings.announce_leaves,
            self.settings.announce_mode,
        )

        for channel_id, action in events:
            channel = before.channel if action in {"left", "switched"} else after.channel
            if not isinstance(channel, discord.VoiceChannel):
                # Ignore stages and any other non-voice channel type.
                continue
            if self.settings.channel_ids and channel_id not in self.settings.channel_ids:
                continue
            if self.pending.full():
                LOG.warning("Announcement queue is full; event dropped.")
                continue

            destination_name = None
            mover_name = None
            if action == "switched":
                if not isinstance(after.channel, discord.VoiceChannel):
                    # Switching to a Stage Channel isn't handled as a normal
                    # voice-channel move, so keep the old departure announcement.
                    action = "left"
                else:
                    # Intentionally include private/unmonitored destination names.
                    # Only the previous channel must be enabled for this announcement.
                    destination_name = spoken_name(after.channel.name, fallback="Unknown Channel")
                    if observed_move is not None:
                        mover_name = await self.identify_mover(member.guild, observed_move)
                        if mover_name is not None:
                            action = "moved"

            # Do not log or store names beyond the short in-memory queue.
            self.pending.put_nowait(Announcement(
                channel_id, spoken_name(member.display_name), action,
                destination_name=destination_name, mover_name=mover_name,
            ))

    async def announcement_worker(self) -> None:
        while True:
            entry = await self.pending.get()
            try:
                if isinstance(entry, VolumeSetup):
                    await self.run_volume_setup(entry)
                elif time.monotonic() - entry.created_at > MAX_ANNOUNCEMENT_AGE_SECONDS:
                    LOG.debug("Skipped outdated announcement for channel ID %s.", entry.channel_id)
                else:
                    await self.announce(entry)
            except asyncio.CancelledError:
                raise
            except Exception:
                LOG.exception("Voice action failed for channel ID %s.", entry.channel_id)
            finally:
                if isinstance(entry, VolumeSetup):
                    self.volume_setup_pending = False
                self.pending.task_done()

    @staticmethod
    def can_speak_in(channel: discord.VoiceChannel) -> bool:
        me = channel.guild.me
        if me is None:
            return False
        permissions = channel.permissions_for(me)
        return permissions.view_channel and permissions.connect and permissions.speak

    async def prepare_audio(self, message: str, path: Path) -> None:
        # Generate speech before connecting. /tmp is an in-memory tmpfs on Unraid.
        await asyncio.wait_for(
            edge_tts.Communicate(
                message,
                voice=self.settings.voice,
                rate=self.settings.rate,
            ).save(str(path)),
            timeout=self.settings.tts_timeout,
        )

    async def connect_voice(self, channel: discord.VoiceChannel) -> discord.VoiceClient:
        # Recover from a stale/disconnected session before connecting elsewhere.
        existing = channel.guild.voice_client
        if existing is not None:
            await existing.disconnect(force=True)
        connected = await channel.connect(
            timeout=25.0,
            reconnect=False,
            self_deaf=True,  # The bot does not listen to voice audio.
        )
        await asyncio.sleep(0.35)
        return connected

    @staticmethod
    async def play_audio(client: discord.VoiceClient, audio_path: Path) -> None:
        loop = asyncio.get_running_loop()
        finished: asyncio.Future[None] = loop.create_future()

        def after_playback(error: Exception | None) -> None:
            # discord.py runs the callback on the player thread.
            def finish() -> None:
                if finished.done():
                    return
                if error is None:
                    finished.set_result(None)
                else:
                    finished.set_exception(error)

            loop.call_soon_threadsafe(finish)

        client.play(discord.FFmpegPCMAudio(str(audio_path)), after=after_playback)
        await asyncio.wait_for(finished, timeout=45.0)

    @staticmethod
    async def disconnect_voice(channel: discord.VoiceChannel, client: discord.VoiceClient | None) -> None:
        current = client or channel.guild.voice_client
        if current is not None:
            try:
                if current.is_playing():
                    current.stop()
                await current.disconnect(force=True)
            except Exception:
                LOG.exception("Could not cleanly disconnect from voice channel ID %s.", channel.id)

    async def announce(self, entry: Announcement) -> None:
        channel = self.get_channel(entry.channel_id)
        if not isinstance(channel, discord.VoiceChannel):
            LOG.warning("Voice channel no longer exists; event skipped.")
            return
        if not self.can_speak_in(channel):
            LOG.warning("Missing View Channel, Connect or Speak permission in channel ID %s.", channel.id)
            return

        with tempfile.TemporaryDirectory(prefix="voice-announcer-") as temp_dir:
            audio_path = Path(temp_dir) / "announcement.mp3"
            voice_client: discord.VoiceClient | None = None
            try:
                if self.settings.announce_mode == "join":
                    # Start joining immediately. TTS may take several seconds;
                    # the join bot must not wait for synthesis before appearing
                    # in the destination voice channel. Each bot's connection
                    # and queue remain independent of the leave bot's audit work.
                    LOG.debug("Join voice connection starting %.2fs after event in channel ID %s.",
                              time.monotonic() - entry.created_at, channel.id)
                    async with asyncio.TaskGroup() as tasks:
                        connection = tasks.create_task(self.connect_voice(channel))
                        tasks.create_task(self.prepare_audio(entry.message, audio_path))
                    # The group has completed both operations or cancelled the
                    # other operation on failure. Never play incomplete audio.
                    voice_client = connection.result()
                else:
                    # Leave announcements (especially moderator moves) retain
                    # their existing sequencing and message attribution.
                    await self.prepare_audio(entry.message, audio_path)
                    voice_client = await self.connect_voice(channel)
                await self.play_audio(voice_client, audio_path)
                LOG.debug("Announcement played in channel ID %s.", channel.id)
            finally:
                # Also handles a connection that completed just before TTS
                # failed: disconnect_voice falls back to guild.voice_client.
                await self.disconnect_voice(channel, voice_client)

    async def run_volume_setup(self, request: VolumeSetup) -> None:
        paired = request.paired
        channel = self.get_channel(request.channel_id)
        if not isinstance(channel, discord.VoiceChannel) or not self.can_speak_in(channel):
            LOG.warning("Volume setup channel missing or inaccessible; request skipped.")
            if paired is not None:
                paired.abort()
            return

        member = request.requester
        # In paired mode, the member belongs to the join client's Discord cache,
        # while the leave client's channel is a DIFFERENT Python object.
        if member.voice is None or member.voice.channel is None or member.voice.channel.id != channel.id:
            LOG.info("Volume setup requester moved out of channel; request skipped.")
            if paired is not None:
                paired.abort()
            return

        if paired is None:
            message = VOLUME_TEST_MESSAGE
        elif self.settings.announce_mode == "join":
            message = JOIN_VOLUME_TEST_MESSAGE
        else:
            message = LEAVE_VOLUME_TEST_MESSAGE

        with tempfile.TemporaryDirectory(prefix="voice-volume-setup-") as temp_dir:
            audio_path = Path(temp_dir) / "test.mp3"
            voice_client: discord.VoiceClient | None = None
            try:
                await self.prepare_audio(message, audio_path)
                # Wait until both clients have prepared audio, so queued messages
                # on one bot do not shorten the other bot's adjustment window.
                if paired is not None and not await paired.wait_for("prepared", self.settings.announce_mode):
                    return
                if member.voice is None or member.voice.channel is None or member.voice.channel.id != channel.id:
                    if paired is not None:
                        paired.abort()
                    return

                voice_client = await self.connect_voice(channel)
                # Both bot accounts must be connected before the tests begin.
                if paired is not None:
                    if not await paired.wait_for("connected", self.settings.announce_mode):
                        return
                    await self.play_paired_samples(paired, member, channel, voice_client, audio_path)
                else:
                    end_time = time.monotonic() + VOLUME_SETUP_SECONDS
                    while time.monotonic() < end_time:
                        if member.voice is None or member.voice.channel is None or member.voice.channel.id != channel.id:
                            break
                        await self.play_audio(voice_client, audio_path)
                        remaining = end_time - time.monotonic()
                        if remaining > 0:
                            await asyncio.sleep(min(VOLUME_SAMPLE_INTERVAL_SECONDS, remaining))
            except BaseException:
                if paired is not None:
                    paired.abort()
                raise
            finally:
                await self.disconnect_voice(channel, voice_client)

    async def play_paired_samples(
        self,
        paired: PairedVolumeSession,
        member: discord.Member,
        channel: discord.VoiceChannel,
        voice_client: discord.VoiceClient,
        audio_path: Path,
    ) -> None:
        """Keep both bots present for 90s; alternate distinct samples every 10s."""
        assert paired.start_time is not None
        end_time = paired.start_time + VOLUME_SETUP_SECONDS
        sample_offset = 0 if self.settings.announce_mode == "join" else VOLUME_SAMPLE_INTERVAL_SECONDS / 2
        sample_at = paired.start_time + sample_offset
        while sample_at < end_time and not paired.failed:
            if member.voice is None or member.voice.channel is None or member.voice.channel.id != channel.id:
                paired.abort()
                break
            await asyncio.sleep(max(0, sample_at - time.monotonic()))
            if paired.failed or member.voice is None or member.voice.channel is None or member.voice.channel.id != channel.id:
                paired.abort()
                break
            await self.play_audio(voice_client, audio_path)
            sample_at += VOLUME_SAMPLE_INTERVAL_SECONDS
        if not paired.failed:
            await asyncio.sleep(max(0, end_time - time.monotonic()))

    async def close(self) -> None:
        if self.worker_task is not None:
            self.worker_task.cancel()
            await asyncio.gather(self.worker_task, return_exceptions=True)
        await super().close()


def main() -> None:
    load_dotenv()
    try:
        settings, paired_leave_settings = load_paired_settings(os.environ)
    except ValueError as exc:
        raise SystemExit(f"Configuration error: {exc}") from exc

    logging.basicConfig(
        level=getattr(logging, settings.log_level),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    # Each Discord application has its own gateway, voice state and worker.
    # Running them on one event loop lets the join app coordinate the shared
    # volume command while announcements in different channels stay parallel.
    async def run_pair() -> None:
        join = VoiceAnnouncer(settings)
        leave = VoiceAnnouncer(paired_leave_settings, enable_volume_command=False)
        join.partner = leave
        async with join, leave:
            await asyncio.gather(
                join.start(settings.token, reconnect=True),
                leave.start(paired_leave_settings.token, reconnect=True),
            )

    asyncio.run(run_pair())


if __name__ == "__main__":
    main()
