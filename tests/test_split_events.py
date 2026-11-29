"""Verify two independent bots queue only their own users' voice events."""
import asyncio
import types
import unittest

from config import load_settings
from test_volume_setup import load_bot_with_fakes, FakeGuild, FakeVoiceChannel


class SplitEventsTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.module = load_bot_with_fakes()

    def bot(self, mode):
        return self.module.VoiceAnnouncer(load_settings({
            "DISCORD_TOKEN_JOIN": f"fake-{mode}",
            "GUILD_ID": "9876",
        }, announce_mode=mode))

    async def test_join_and_leave_are_disjoint(self):
        join, leave = self.bot("join"), self.bot("leave")
        guild = FakeGuild(9876)
        old, new = FakeVoiceChannel(101, guild, "General"), FakeVoiceChannel(202, guild, "Gaming")
        user = types.SimpleNamespace(bot=False, guild=guild, display_name="Max")
        before, after = types.SimpleNamespace(channel=old), types.SimpleNamespace(channel=new)
        await asyncio.gather(
            join.on_voice_state_update(user, before, after),
            leave.on_voice_state_update(user, before, after),
        )
        join_item = join.pending.get_nowait()
        leave_item = leave.pending.get_nowait()
        self.assertEqual((join_item.channel_id, join_item.action, join_item.message),
                         (202, "joined", "Max joined the channel."))
        self.assertEqual((leave_item.channel_id, leave_item.action, leave_item.message),
                         (101, "switched", "Max switched to channel Gaming."))
        self.assertTrue(join.pending.empty())
        self.assertTrue(leave.pending.empty())

    async def test_disconnecting_still_says_left_the_channel(self):
        leave = self.bot("leave")
        guild = FakeGuild(9876)
        old = FakeVoiceChannel(101, guild, "Gaming")
        user = types.SimpleNamespace(bot=False, guild=guild, display_name="Max")
        await leave.on_voice_state_update(
            user, types.SimpleNamespace(channel=old), types.SimpleNamespace(channel=None)
        )
        announcement = leave.pending.get_nowait()
        self.assertEqual((announcement.channel_id, announcement.action, announcement.message),
                         (101, "left", "Max left the channel."))
        self.assertTrue(leave.pending.empty())

    async def test_switch_uses_cleaned_channel_name(self):
        leave = self.bot("leave")
        guild = FakeGuild(9876)
        old = FakeVoiceChannel(101, guild, "General")
        dest = FakeVoiceChannel(202, guild, "Chill\n<Room>")
        user = types.SimpleNamespace(bot=False, guild=guild, display_name="Max")
        await leave.on_voice_state_update(
            user, types.SimpleNamespace(channel=old), types.SimpleNamespace(channel=dest)
        )
        announcement = leave.pending.get_nowait()
        self.assertEqual(announcement.message, "Max switched to channel Chill Room.")
        self.assertTrue(leave.pending.empty())

    async def test_private_destination_name_is_announced(self):
        leave = self.bot("leave")
        guild = FakeGuild(9876)
        old = FakeVoiceChannel(101, guild, "General")
        user = types.SimpleNamespace(bot=False, guild=guild, display_name="Max")
        for dest in (
            FakeVoiceChannel(202, guild, "Secret", public=False),
            FakeVoiceChannel(203, guild, "Secret", has_view_deny=True),
        ):
            await leave.on_voice_state_update(
                user, types.SimpleNamespace(channel=old), types.SimpleNamespace(channel=dest)
            )
            announcement = leave.pending.get_nowait()
            self.assertEqual(announcement.message, "Max switched to channel Secret.")

    async def test_unmonitored_destination_is_still_named(self):
        leave = self.bot("leave")
        leave.settings = load_settings({
            "DISCORD_TOKEN_JOIN": "fake-leave", "GUILD_ID": "9876",
            "VOICE_CHANNEL_IDS": "101",
        }, announce_mode="leave")
        guild = FakeGuild(9876)
        old = FakeVoiceChannel(101, guild, "General")
        dest = FakeVoiceChannel(202, guild, "Unmonitored")
        user = types.SimpleNamespace(bot=False, guild=guild, display_name="Max")
        await leave.on_voice_state_update(
            user, types.SimpleNamespace(channel=old), types.SimpleNamespace(channel=dest)
        )
        self.assertEqual(leave.pending.get_nowait().message, "Max switched to channel Unmonitored.")

    async def test_move_to_stage_channel_still_announces_a_leave(self):
        leave = self.bot("leave")
        guild = FakeGuild(9876)
        old = FakeVoiceChannel(101, guild, "General")
        stage = types.SimpleNamespace(id=202, guild=guild, name="Stage")
        user = types.SimpleNamespace(bot=False, guild=guild, display_name="Max")
        await leave.on_voice_state_update(
            user, types.SimpleNamespace(channel=old), types.SimpleNamespace(channel=stage)
        )
        announcement = leave.pending.get_nowait()
        self.assertEqual(announcement.message, "Max left the channel.")

    async def test_bot_voice_events_are_ignored_by_both(self):
        join, leave = self.bot("join"), self.bot("leave")
        guild = FakeGuild(9876)
        voice = FakeVoiceChannel(101, guild)
        bot_user = types.SimpleNamespace(bot=True, guild=guild, display_name="Other bot")
        empty, in_voice = types.SimpleNamespace(channel=None), types.SimpleNamespace(channel=voice)
        await asyncio.gather(join.on_voice_state_update(bot_user, empty, in_voice),
                             leave.on_voice_state_update(bot_user, in_voice, empty))
        self.assertTrue(join.pending.empty())
        self.assertTrue(leave.pending.empty())

    async def test_mute_and_other_guild_ignored(self):
        join, leave = self.bot("join"), self.bot("leave")
        guild = FakeGuild(9876)
        channel = FakeVoiceChannel(101, guild)
        user = types.SimpleNamespace(bot=False, guild=guild, display_name="Max")
        state = types.SimpleNamespace(channel=channel)
        await join.on_voice_state_update(user, state, state)
        await leave.on_voice_state_update(user, state, state)
        user.guild = FakeGuild(1234)
        await join.on_voice_state_update(user, types.SimpleNamespace(channel=None), state)
        await leave.on_voice_state_update(user, state, types.SimpleNamespace(channel=None))
        self.assertTrue(join.pending.empty())
        self.assertTrue(leave.pending.empty())
