"""Discord Voice Announcer: announce join/leave and offer temporary volume setup."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

import discord
import edge_tts
from discord import app_commands
from dotenv import load_dotenv

from config import Settings, load_settings
from logic import plan_channel_events

LOG = logging.getLogger("voice-announcer")

# A setup session occupies the guild's only bot voice connection. Keep it brief.
VOLUME_SETUP_SECONDS = 90
VOLUME_SAMPLE_INTERVAL_SECONDS = 20
VOLUME_SETUP_COOLDOWN_SECONDS = 120
# Do not narrate old events after another user has been calibrating the bot.
MAX_ANNOUNCEMENT_AGE_SECONDS = 45
VOLUME_TEST_MESSAGE = "This is the Discord Voice Announcer. You can adjust my volume now."


@dataclass(frozen=True)
class Announcement:
    channel_id: int
    display_name: str
    action: str  # "joined" or "left"
    created_at: float = field(default_factory=time.monotonic)

    @property
    def message(self) -> str:
        return f"{self.display_name} {self.action} the channel."


@dataclass(frozen=True)
class VolumeSetup:
    channel_id: int
    requester: discord.Member


def spoken_name(value: str) -> str:
    """Prevent multiline/very long nicknames from creating lengthy audio."""
    cleaned = re.sub(r"[\r\n\t<>]", " ", value)
    return " ".join(cleaned.split())[:64].strip(" .") or "Someone"


class VoiceAnnouncer(discord.Client):
    def __init__(self, settings: Settings) -> None:
        intents = discord.Intents.default()
        intents.guilds = True
        intents.voice_states = True
        # No privileged members, message content or presence intent required.
        super().__init__(intents=intents)
        self.settings = settings
        # Discord permits one active voice connection per bot per guild.
        # A single worker serializes announcements and temporary setup sessions.
        self.pending: asyncio.Queue[Announcement | VolumeSetup] = asyncio.Queue(maxsize=100)
        self.worker_task: asyncio.Task[None] | None = None
        self.volume_setup_pending = False
        self.last_volume_setup_by_user: dict[int, float] = {}

        self.tree = app_commands.CommandTree(self)

        # Global registration makes this command discoverable on the bot profile.
        # Discord still restricts invocation to guilds, and handle_adjust_volume
        # checks the exact GUILD_ID before performing any action.
        @self.tree.command(
            name="voiceannouncer-volume",
            description="Keep the announcer in your voice channel briefly to adjust its volume.",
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
            LOG.info("Registered %d global slash command(s).", len(synced))
        except discord.HTTPException:
            # Do not remove the previous guild command if global sync failed.
            LOG.exception("Could not register the global /voiceannouncer-volume command. Check app installation scopes.")
            return

        # Older releases registered /voiceannouncer-volume directly in GUILD_ID.
        # Remove that old guild-scoped command to prevent duplicates/shadowing.
        guild = discord.Object(id=self.settings.guild_id)
        try:
            self.tree.clear_commands(guild=guild)
            await self.tree.sync(guild=guild)
            LOG.info("Removed legacy guild-scoped slash commands from guild ID %s.", self.settings.guild_id)
        except discord.HTTPException:
            LOG.exception("Could not remove the old guild-scoped command; the global command is already registered.")

    async def on_ready(self) -> None:
        LOG.info("Connected to Discord; configured guild ID: %s", self.settings.guild_id)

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

        # No await between checking and setting this flag, so two commands cannot
        # enqueue overlapping voice setup sessions on this event loop.
        self.volume_setup_pending = True
        self.last_volume_setup_by_user[member.id] = now
        self.pending.put_nowait(VolumeSetup(channel.id, member))
        await interaction.response.send_message(
            "I'll join your voice channel for **90 seconds** after any pending announcements have finished. "
            "Right-click my name and adjust **User Volume** or select **Mute**. "
            "I'll play a short test announcement approximately every 20 seconds so you can check the volume. "
            "Your settings only affect what you hear, not other listeners.",
            ephemeral=True,
        )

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
        events = plan_channel_events(previous_id, current_id, self.settings.announce_leaves)

        for channel_id, action in events:
            channel = before.channel if action == "left" else after.channel
            if not isinstance(channel, discord.VoiceChannel):
                # Ignore stages and any other non-voice channel type.
                continue
            if self.settings.channel_ids and channel_id not in self.settings.channel_ids:
                continue
            if self.pending.full():
                LOG.warning("Announcement queue is full; event dropped.")
                continue
            # Do not log or store names beyond the short in-memory queue.
            self.pending.put_nowait(Announcement(channel_id, spoken_name(member.display_name), action))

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
            await self.prepare_audio(entry.message, audio_path)
            voice_client: discord.VoiceClient | None = None
            try:
                voice_client = await self.connect_voice(channel)
                await self.play_audio(voice_client, audio_path)
                LOG.debug("Announcement played in channel ID %s.", channel.id)
            finally:
                await self.disconnect_voice(channel, voice_client)

    async def run_volume_setup(self, request: VolumeSetup) -> None:
        channel = self.get_channel(request.channel_id)
        if not isinstance(channel, discord.VoiceChannel) or not self.can_speak_in(channel):
            LOG.warning("Volume setup channel missing or inaccessible; request skipped.")
            return

        # Don't jump into an unrelated or now-empty channel if the requester moved.
        member = request.requester
        if member.voice is None or member.voice.channel != channel:
            LOG.info("Volume setup requester moved out of channel; request skipped.")
            return

        with tempfile.TemporaryDirectory(prefix="voice-volume-setup-") as temp_dir:
            audio_path = Path(temp_dir) / "test.mp3"
            await self.prepare_audio(VOLUME_TEST_MESSAGE, audio_path)
            voice_client: discord.VoiceClient | None = None
            try:
                voice_client = await self.connect_voice(channel)
                end_time = time.monotonic() + VOLUME_SETUP_SECONDS
                while time.monotonic() < end_time:
                    # The user can right-click the bot between these samples.
                    if member.voice is None or member.voice.channel != channel:
                        break
                    await self.play_audio(voice_client, audio_path)
                    remaining = end_time - time.monotonic()
                    if remaining > 0:
                        await asyncio.sleep(min(VOLUME_SAMPLE_INTERVAL_SECONDS, remaining))
            finally:
                await self.disconnect_voice(channel, voice_client)

    async def close(self) -> None:
        if self.worker_task is not None:
            self.worker_task.cancel()
            await asyncio.gather(self.worker_task, return_exceptions=True)
        await super().close()


def main() -> None:
    load_dotenv()
    try:
        settings = load_settings(os.environ)
    except ValueError as exc:
        raise SystemExit(f"Configuration error: {exc}") from exc

    logging.basicConfig(
        level=getattr(logging, settings.log_level),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    VoiceAnnouncer(settings).run(settings.token, log_handler=None)


if __name__ == "__main__":
    main()
