"""Join voice connection must start without waiting for TTS or leave audit."""

import asyncio
import types
import unittest
from unittest.mock import AsyncMock, patch

from config import load_settings
from test_volume_setup import FakeGuild, FakeVoiceChannel, load_bot_with_fakes


class FastJoinTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.module = load_bot_with_fakes()

    def client(self, mode="join"):
        bot = self.module.VoiceAnnouncer(load_settings({
            "DISCORD_TOKEN_JOIN": f"test-{mode}", "GUILD_ID": "9876",
        }, announce_mode=mode))
        guild = FakeGuild(9876)
        channel = FakeVoiceChannel(202, guild, "Gaming")
        bot.get_channel = lambda channel_id: channel if channel_id == 202 else None
        return bot, channel

    async def test_join_connects_while_tts_is_still_running(self):
        bot, channel = self.client()
        audio_started = asyncio.Event()
        audio_allowed_to_finish = asyncio.Event()
        connected = asyncio.Event()
        fake_voice_client = object()
        steps = []

        async def slow_tts(message, audio_path):
            steps.append("tts-start")
            audio_started.set()
            await audio_allowed_to_finish.wait()
            steps.append("tts-finished")

        async def quick_connect(destination):
            self.assertIs(destination, channel)
            steps.append("connected")
            connected.set()
            return fake_voice_client

        async def fake_play(client, path):
            self.assertIs(client, fake_voice_client)
            self.assertTrue(audio_allowed_to_finish.is_set())
            steps.append("played")

        with patch.object(bot, "prepare_audio", side_effect=slow_tts), \
             patch.object(bot, "connect_voice", side_effect=quick_connect), \
             patch.object(bot, "play_audio", side_effect=fake_play), \
             patch.object(bot, "disconnect_voice", new_callable=AsyncMock) as disconnect:
            task = asyncio.create_task(bot.announce(self.module.Announcement(202, "Max", "joined")))
            try:
                await asyncio.wait_for(asyncio.gather(connected.wait(), audio_started.wait()), timeout=1)
                self.assertFalse(task.done(), "TTS should still be pending after the bot joined")
                self.assertNotIn("played", steps)
                audio_allowed_to_finish.set()
                await asyncio.wait_for(task, timeout=1)
            finally:
                audio_allowed_to_finish.set()
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
        self.assertLess(steps.index("connected"), steps.index("tts-finished"))
        self.assertLess(steps.index("tts-finished"), steps.index("played"))
        disconnect.assert_awaited_once_with(channel, fake_voice_client)

    async def test_join_tts_failure_still_disconnects(self):
        bot, channel = self.client()
        connected = asyncio.Event()

        async def failing_tts(message, audio_path):
            await connected.wait()
            raise RuntimeError("TTS temporarily unavailable")

        async def connect(destination):
            connected.set()
            return object()

        with patch.object(bot, "prepare_audio", side_effect=failing_tts), \
             patch.object(bot, "connect_voice", side_effect=connect), \
             patch.object(bot, "play_audio", new_callable=AsyncMock) as play, \
             patch.object(bot, "disconnect_voice", new_callable=AsyncMock) as disconnect:
            with self.assertRaises(ExceptionGroup) as raised:
                await asyncio.wait_for(
                    bot.announce(self.module.Announcement(202, "Max", "joined")), timeout=1
                )
        self.assertTrue(any(isinstance(error, RuntimeError) for error in raised.exception.exceptions))
        play.assert_not_awaited()
        disconnect.assert_awaited_once_with(channel, None)

    async def test_join_event_does_not_wait_for_leave_audit(self):
        join, _ = self.client("join")
        leave, _ = self.client("leave")
        guild = FakeGuild(9876)
        old = FakeVoiceChannel(101, guild, "Lounge")
        new = FakeVoiceChannel(202, guild, "Gaming")
        member = types.SimpleNamespace(id=42, bot=False, guild=guild, display_name="Max")
        before, after = types.SimpleNamespace(channel=old), types.SimpleNamespace(channel=new)
        audit_started = asyncio.Event()
        audit_release = asyncio.Event()

        async def held_audit(*args):
            audit_started.set()
            await audit_release.wait()
            return "Anna"

        with patch.object(leave, "identify_mover", side_effect=held_audit):
            leave_event = asyncio.create_task(leave.on_voice_state_update(member, before, after))
            try:
                await asyncio.wait_for(audit_started.wait(), timeout=1)
                await asyncio.wait_for(join.on_voice_state_update(member, before, after), timeout=1)
                join_item = join.pending.get_nowait()
                self.assertEqual(join_item.message, "Max joined the channel.")
                self.assertTrue(leave.pending.empty())
                self.assertFalse(leave_event.done())
                audit_release.set()
                await asyncio.wait_for(leave_event, timeout=1)
                leave_item = leave.pending.get_nowait()
                self.assertEqual(leave_item.message, "Anna moved Max to channel Gaming.")
            finally:
                audit_release.set()
                if not leave_event.done():
                    leave_event.cancel()
                    await asyncio.gather(leave_event, return_exceptions=True)

    async def test_leave_announcement_still_prepares_audio_before_connecting(self):
        leave, channel = self.client("leave")
        steps = []

        async def prepare(message, path):
            steps.append("tts")

        async def connect(destination):
            steps.append("connected")
            return object()

        with patch.object(leave, "prepare_audio", side_effect=prepare), \
             patch.object(leave, "connect_voice", side_effect=connect), \
             patch.object(leave, "play_audio", new_callable=AsyncMock) as play, \
             patch.object(leave, "disconnect_voice", new_callable=AsyncMock) as disconnect:
            await leave.announce(self.module.Announcement(202, "Max", "left"))
        self.assertEqual(steps, ["tts", "connected"])
        play.assert_awaited_once()
        disconnect.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
