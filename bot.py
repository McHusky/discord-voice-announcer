"""Discord Voice Announcer: temporarily connect, speak, disconnect."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

import discord
import edge_tts
from dotenv import load_dotenv

from config import Settings, load_settings
from logic import plan_channel_events

LOG = logging.getLogger("voice-announcer")


@dataclass(frozen=True)
class Announcement:
    channel_id: int
    display_name: str
    action: str  # "joined" or "left"

    @property
    def message(self) -> str:
        return f"{self.display_name} {self.action} the channel."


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
        self.pending: asyncio.Queue[Announcement] = asyncio.Queue(maxsize=100)
        self.worker_task: asyncio.Task[None] | None = None

    async def setup_hook(self) -> None:
        # Called once, unlike on_ready (may run again after gateway reconnect).
        self.worker_task = asyncio.create_task(self.announcement_worker())

    async def on_ready(self) -> None:
        LOG.info("Connected to Discord; configured guild ID: %s", self.settings.guild_id)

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
                await self.announce(entry)
            except asyncio.CancelledError:
                raise
            except Exception:
                LOG.exception("Announcement failed for channel ID %s.", entry.channel_id)
            finally:
                self.pending.task_done()

    async def announce(self, entry: Announcement) -> None:
        channel = self.get_channel(entry.channel_id)
        if not isinstance(channel, discord.VoiceChannel):
            LOG.warning("Voice channel no longer exists; event skipped.")
            return

        me = channel.guild.me
        if me is not None:
            permissions = channel.permissions_for(me)
            if not (permissions.view_channel and permissions.connect and permissions.speak):
                LOG.warning("Missing View Channel, Connect or Speak permission in channel ID %s.", channel.id)
                return

        # Generate speech before joining. /tmp is an in-memory tmpfs on Unraid.
        with tempfile.TemporaryDirectory(prefix="voice-announcer-") as temp_dir:
            audio_path = Path(temp_dir) / "announcement.mp3"
            await asyncio.wait_for(
                edge_tts.Communicate(
                    entry.message,
                    voice=self.settings.voice,
                    rate=self.settings.rate,
                ).save(str(audio_path)),
                timeout=self.settings.tts_timeout,
            )

            voice_client: discord.VoiceClient | None = None
            try:
                # Recover from a stale/disconnected voice session.
                existing = channel.guild.voice_client
                if existing is not None:
                    await existing.disconnect(force=True)

                voice_client = await channel.connect(
                    timeout=25.0,
                    reconnect=False,
                    self_deaf=True,  # The bot does not listen to voice audio.
                )
                await asyncio.sleep(0.35)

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

                voice_client.play(
                    discord.FFmpegPCMAudio(str(audio_path)),
                    after=after_playback,
                )
                await asyncio.wait_for(finished, timeout=45.0)
                LOG.debug("Announcement played in channel ID %s.", channel.id)
            finally:
                # Even if connect/playback fails, leave the voice channel.
                client = voice_client or channel.guild.voice_client
                if client is not None:
                    try:
                        if client.is_playing():
                            client.stop()
                        await client.disconnect(force=True)
                    except Exception:
                        LOG.exception("Could not cleanly disconnect from voice channel ID %s.", channel.id)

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
