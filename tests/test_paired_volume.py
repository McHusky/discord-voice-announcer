"""Offline paired-mode tests: one slash command, two independent voice clients."""

import asyncio
import time
import types
import unittest
from unittest.mock import AsyncMock, patch

from config import load_paired_settings
from test_volume_setup import (
    FakeGuild,
    FakeMember,
    FakeVoiceChannel,
    load_bot_with_fakes,
)


class PairedSettingsTests(unittest.TestCase):
    def test_paired_tokens_create_two_distinct_roles(self):
        first, second = load_paired_settings({
            'DISCORD_TOKEN_JOIN': 'join-token', 'DISCORD_TOKEN_LEAVE': 'leave-token',
            'GUILD_ID': '12345',
        })
        self.assertEqual((first.announce_mode, second.announce_mode), ('join', 'leave'))
        self.assertEqual((first.token, second.token), ('join-token', 'leave-token'))
        self.assertEqual(first.guild_id, second.guild_id)
        self.assertEqual(first.voice, second.voice)

    def test_missing_second_bot_fails_fast(self):
        with self.assertRaisesRegex(ValueError, 'DISCORD_TOKEN_LEAVE is missing'):
            load_paired_settings({
                'DISCORD_TOKEN_JOIN': 'join-token', 'GUILD_ID': '12345',
            })

    def test_require_distinct_tokens(self):
        base = {'DISCORD_TOKEN_JOIN': 'join-token', 'GUILD_ID': '12345'}
        for extra in (
            {'DISCORD_TOKEN_LEAVE': 'join-token'},
            {'DISCORD_TOKEN_LEAVE': 'YOUR_LEAVE_BOT_TOKEN'},
        ):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                load_paired_settings({**base, **extra})

    def test_legacy_mode_cannot_change_paired_roles(self):
        for stale_mode in ('join', 'leave', 'both', 'invalid'):
            with self.subTest(stale_mode=stale_mode):
                join, leave = load_paired_settings({
                    'DISCORD_TOKEN_JOIN': 'join-token',
                    'DISCORD_TOKEN_LEAVE': 'leave-token',
                    'GUILD_ID': '12345',
                    'ANNOUNCE_MODE': stale_mode,
                })
                self.assertEqual((join.announce_mode, leave.announce_mode), ('join', 'leave'))


class PairedVolumeTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_bot_with_fakes()

    def make_pair(self):
        join_settings, leave_settings = load_paired_settings({
            'DISCORD_TOKEN_JOIN': 'join-token', 'DISCORD_TOKEN_LEAVE': 'leave-token',
            'GUILD_ID': '12345',
        })
        join = self.mod.VoiceAnnouncer(join_settings)
        leave = self.mod.VoiceAnnouncer(leave_settings, enable_volume_command=False)
        join.partner = leave
        join_guild = FakeGuild(12345)
        leave_guild = FakeGuild(12345)
        join_channel = FakeVoiceChannel(444, join_guild)
        leave_channel = FakeVoiceChannel(444, leave_guild)
        join.get_channel = lambda cid: join_channel if cid == 444 else None
        leave.get_channel = lambda cid: leave_channel if cid == 444 else None
        leave.is_ready = lambda: True
        member = FakeMember(77, join_channel)
        replies = []

        async def send_message(message, *, ephemeral):
            replies.append((message, ephemeral))

        interaction = types.SimpleNamespace(
            guild=join_guild,
            user=member,
            response=types.SimpleNamespace(send_message=send_message),
        )
        return join, leave, join_channel, leave_channel, member, interaction, replies

    async def test_one_command_two_queued_sessions(self):
        join, leave, _, _, member, interaction, replies = self.make_pair()
        self.assertEqual(set(join.tree.commands), {'voiceannouncer-volume'})
        self.assertEqual(set(leave.tree.commands), set())
        await join.handle_adjust_volume(interaction)
        self.assertEqual((join.pending.qsize(), leave.pending.qsize()), (1, 1))
        self.assertTrue(join.volume_setup_pending)
        self.assertTrue(leave.volume_setup_pending)
        jentry = join.pending.get_nowait()
        lentry = leave.pending.get_nowait()
        self.assertIs(jentry.paired, lentry.paired)
        self.assertIs(jentry.requester, member)
        self.assertTrue(replies[0][1])
        self.assertIn('Both announcers', replies[0][0])
        self.assertIn('90 seconds', replies[0][0])
        self.assertIn('User Volume', replies[0][0])
        self.assertIn('Mute', replies[0][0])

    async def test_partner_must_be_ready_and_permitted(self):
        join, leave, _, _, _, interaction, replies = self.make_pair()
        leave.is_ready = lambda: False
        await join.handle_adjust_volume(interaction)
        self.assertIn('not connected yet', replies[-1][0])
        self.assertEqual((join.pending.qsize(), leave.pending.qsize()), (0, 0))
        leave.is_ready = lambda: True
        leave.get_channel = lambda cid: None
        await join.handle_adjust_volume(interaction)
        self.assertIn('cannot access', replies[-1][0])
        self.assertEqual((join.pending.qsize(), leave.pending.qsize()), (0, 0))

    async def test_queues_are_independently_busy(self):
        join, leave, _, _, _, interaction, replies = self.make_pair()
        leave.volume_setup_pending = True
        await join.handle_adjust_volume(interaction)
        self.assertIn('busy', replies[-1][0])
        self.assertEqual(join.pending.qsize(), 0)

    async def test_both_join_together_and_play_alternating_samples(self):
        join, leave, _, _, _, interaction, _ = self.make_pair()
        await join.handle_adjust_volume(interaction)
        jentry, lentry = join.pending.get_nowait(), leave.pending.get_nowait()
        with patch.object(self.mod, 'VOLUME_SETUP_SECONDS', 0.09), \
                patch.object(self.mod, 'VOLUME_SAMPLE_INTERVAL_SECONDS', 0.02), \
                patch.object(join, 'prepare_audio', new_callable=AsyncMock) as prep_join, \
                patch.object(leave, 'prepare_audio', new_callable=AsyncMock) as prep_leave, \
                patch.object(join, 'connect_voice', new_callable=AsyncMock) as connect_join, \
                patch.object(leave, 'connect_voice', new_callable=AsyncMock) as connect_leave, \
                patch.object(join, 'play_audio', new_callable=AsyncMock) as play_join, \
                patch.object(leave, 'play_audio', new_callable=AsyncMock) as play_leave, \
                patch.object(join, 'disconnect_voice', new_callable=AsyncMock) as disconnect_join, \
                patch.object(leave, 'disconnect_voice', new_callable=AsyncMock) as disconnect_leave:
            await asyncio.wait_for(asyncio.gather(
                join.run_volume_setup(jentry), leave.run_volume_setup(lentry)), timeout=1)
        self.assertEqual(jentry.paired.connected, {'join', 'leave'})
        self.assertIsNotNone(jentry.paired.start_time)
        self.assertEqual(connect_join.await_count, 1)
        self.assertEqual(connect_leave.await_count, 1)
        self.assertEqual(disconnect_join.await_count, 1)
        self.assertEqual(disconnect_leave.await_count, 1)
        self.assertGreaterEqual(play_join.await_count, 2)
        self.assertGreaterEqual(play_leave.await_count, 2)
        self.assertIn('join announcer', prep_join.call_args.args[0])
        self.assertIn('leave announcer', prep_leave.call_args.args[0])

    async def test_peer_failure_releases_other_without_connecting(self):
        join, leave, _, _, _, interaction, _ = self.make_pair()
        await join.handle_adjust_volume(interaction)
        jentry, lentry = join.pending.get_nowait(), leave.pending.get_nowait()
        with patch.object(join, 'prepare_audio', new_callable=AsyncMock) as prepare_join, \
                patch.object(leave, 'prepare_audio', new_callable=AsyncMock) as prepare_leave, \
                patch.object(join, 'connect_voice', new_callable=AsyncMock) as connect_join, \
                patch.object(leave, 'connect_voice', new_callable=AsyncMock) as connect_leave, \
                patch.object(join, 'disconnect_voice', new_callable=AsyncMock), \
                patch.object(leave, 'disconnect_voice', new_callable=AsyncMock):
            prepare_leave.side_effect = RuntimeError('tts unavailable')
            responses = await asyncio.wait_for(asyncio.gather(
                join.run_volume_setup(jentry), leave.run_volume_setup(lentry),
                return_exceptions=True), timeout=1)
        self.assertTrue(any(isinstance(x, RuntimeError) for x in responses))
        self.assertTrue(jentry.paired.failed)
        connect_join.assert_not_awaited()
        connect_leave.assert_not_awaited()

    async def test_join_and_leave_workers_can_announce_in_parallel(self):
        """One busy voice client must not block the other bot's queue."""
        join, leave, _, _, _, _, _ = self.make_pair()
        both_started = asyncio.Event()
        finish = asyncio.Event()
        actions = []

        async def held_announcement(entry):
            actions.append((entry.action, entry.channel_id))
            if len(actions) == 2:
                both_started.set()
            await finish.wait()

        with patch.object(join, 'announce', side_effect=held_announcement), \
                patch.object(leave, 'announce', side_effect=held_announcement):
            first = asyncio.create_task(join.announcement_worker())
            second = asyncio.create_task(leave.announcement_worker())
            try:
                join.pending.put_nowait(self.mod.Announcement(444, 'Max', 'joined'))
                leave.pending.put_nowait(self.mod.Announcement(555, 'Max', 'left'))
                # If the queues were accidentally shared or globally serialized,
                # both_started would time out while finish remains unset.
                await asyncio.wait_for(both_started.wait(), timeout=1)
                self.assertCountEqual(actions, [('joined', 444), ('left', 555)])
                finish.set()
                await asyncio.wait_for(asyncio.gather(join.pending.join(), leave.pending.join()), timeout=1)
            finally:
                finish.set()
                first.cancel()
                second.cancel()
                await asyncio.gather(first, second, return_exceptions=True)

    async def test_leave_old_command_removed_in_paired_mode(self):
        _, leave, _, _, _, _, _ = self.make_pair()
        with patch.object(leave, 'announcement_worker', new_callable=AsyncMock):
            await leave.setup_hook()
            self.assertEqual(leave.tree.sync_calls[:1], [('global', None)])
            self.assertEqual(leave.tree.remote_guild_commands, set())
            await leave.close()


if __name__ == '__main__':
    unittest.main()
