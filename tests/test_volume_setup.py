"""Offline tests of slash command and worker using minimal Discord stand-ins.

The CI's unit-test job deliberately does not access a real Discord token or TTS.
"""

import asyncio
import importlib.util
import sys
import time
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from config import load_settings

ROOT = Path(__file__).resolve().parent.parent


class FakeVoiceChannel:
    def __init__(self, channel_id, guild, name=None, *, public=True, has_view_deny=False):
        self.id = channel_id
        self.guild = guild
        self.name = name or f"Voice {channel_id}"
        self.public = public
        self.overwrites = {"restricted-role": types.SimpleNamespace(view_channel=False)} if has_view_deny else {}

    def permissions_for(self, member):
        view = self.public if member is self.guild.default_role else True
        return types.SimpleNamespace(view_channel=view, connect=True, speak=True)


class FakeMember:
    def __init__(self, user_id, channel=None):
        self.id = user_id
        self.voice = types.SimpleNamespace(channel=channel) if channel else None


class FakeGuild:
    def __init__(self, guild_id):
        self.id = guild_id
        self.me = object()
        self.default_role = object()


class FakeCommandTree:
    def __init__(self, client):
        self.commands = {}
        self.guild_commands = {}
        self.sync_calls = []
        # Simulate the previously published guild command on Discord.
        self.remote_guild_commands = {'voiceannouncer-volume'}

    def command(self, *, name, description, guild=None):
        def decorate(func):
            target = self.commands if guild is None else self.guild_commands
            target[name] = (func, guild.id if guild is not None else None)
            return func
        return decorate

    def clear_commands(self, *, guild):
        self.guild_commands.clear()
        self.sync_calls.append(('clear', guild.id))

    async def sync(self, *, guild=None):
        if guild is None:
            self.sync_calls.append(('global', None))
            return list(self.commands)
        self.sync_calls.append(('guild', guild.id))
        self.remote_guild_commands = set(self.guild_commands)
        return list(self.guild_commands)


def load_bot_with_fakes():
    fake_discord = types.ModuleType('discord')
    fake_discord.Client = type('Client', (), {
        '__init__': lambda self, *, intents: None,
        'close': AsyncMock(),
    })
    fake_discord.Intents = types.SimpleNamespace(default=lambda: types.SimpleNamespace(guilds=False, voice_states=False))
    fake_discord.Object = lambda *, id: types.SimpleNamespace(id=id)
    fake_discord.VoiceChannel = FakeVoiceChannel
    fake_discord.Member = FakeMember
    fake_discord.AuditLogAction = types.SimpleNamespace(member_move=26)
    fake_discord.HTTPException = type('HTTPException', (Exception,), {})
    fake_discord.Forbidden = type('Forbidden', (fake_discord.HTTPException,), {})
    app_commands = types.ModuleType('discord.app_commands')
    app_commands.CommandTree = FakeCommandTree

    def guild_only():
        def decorate(func):
            func.__guild_only__ = True
            return func
        return decorate

    def allowed_installs(*, guilds, users):
        def decorate(func):
            func.__allowed_installs__ = (guilds, users)
            return func
        return decorate

    app_commands.guild_only = guild_only
    app_commands.allowed_installs = allowed_installs
    fake_discord.app_commands = app_commands
    fake_edge_tts = types.ModuleType('edge_tts')
    fake_dotenv = types.ModuleType('dotenv')
    fake_dotenv.load_dotenv = lambda: None

    spec = importlib.util.spec_from_file_location('bot_offline_tests', ROOT / 'bot.py')
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {
        'discord': fake_discord,
        'discord.app_commands': app_commands,
        'edge_tts': fake_edge_tts,
        'dotenv': fake_dotenv,
        spec.name: module,
    }):
        spec.loader.exec_module(module)
    return module


class VolumeCommandTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.bot_module = load_bot_with_fakes()

    def make_client(self, mode="both"):
        settings = load_settings({'DISCORD_TOKEN_JOIN': 'dummy', 'GUILD_ID': '1234'}, announce_mode=mode)
        client = self.bot_module.VoiceAnnouncer(settings)
        guild = FakeGuild(1234)
        channel = FakeVoiceChannel(321, guild)
        member = FakeMember(42, channel)
        replies = []

        async def send_message(message, *, ephemeral):
            replies.append((message, ephemeral))

        interaction = types.SimpleNamespace(
            guild=guild, user=member,
            response=types.SimpleNamespace(send_message=send_message),
        )
        return client, channel, member, interaction, replies

    async def test_global_command_visible_in_profile_and_old_guild_command_removed(self):
        client, _, _, _, _ = self.make_client()
        self.assertIn('voiceannouncer-volume', client.tree.commands)
        func, scope = client.tree.commands['voiceannouncer-volume']
        self.assertIsNone(scope)  # No guild argument: registered globally.
        self.assertTrue(func.__guild_only__)
        self.assertEqual(func.__allowed_installs__, (True, False))
        # The old server-scoped command is still on Discord before sync.
        self.assertEqual(client.tree.remote_guild_commands, {'voiceannouncer-volume'})
        with patch.object(client, 'announcement_worker', new_callable=AsyncMock):
            await client.setup_hook()
            await asyncio.sleep(0)
            self.assertEqual(client.tree.sync_calls, [
                ('global', None), ('clear', 1234), ('guild', 1234),
            ])
            self.assertEqual(client.tree.remote_guild_commands, set())
            await client.close()

    async def test_distinct_volume_commands_for_two_applications(self):
        join_client, _, _, _, _ = self.make_client("join")
        leave_client, _, _, _, _ = self.make_client("leave")
        self.assertEqual(set(join_client.tree.commands), {"voiceannouncer-volume"})
        self.assertEqual(set(leave_client.tree.commands), {"voiceannouncer-leave-volume"})
        # Each process has a separate interaction handler and queue.
        self.assertIsNot(join_client.pending, leave_client.pending)

    async def test_failed_global_sync_preserves_existing_guild_command(self):
        client, _, _, _, _ = self.make_client()
        error = self.bot_module.discord.HTTPException('test failure')
        client.tree.sync = AsyncMock(side_effect=error)
        with patch.object(client, 'announcement_worker', new_callable=AsyncMock):
            await client.setup_hook()
            await asyncio.sleep(0)
            await client.close()
        self.assertEqual(client.tree.remote_guild_commands, {'voiceannouncer-volume'})
        self.assertEqual(client.tree.sync.await_count, 1)

    async def test_queues_setup_for_requesters_channel(self):
        client, channel, member, interaction, replies = self.make_client()
        await client.handle_adjust_volume(interaction)
        self.assertTrue(client.volume_setup_pending)
        item = client.pending.get_nowait()
        self.assertEqual(item.channel_id, channel.id)
        self.assertIs(item.requester, member)
        self.assertTrue(replies[0][1])
        self.assertIn('90 seconds', replies[0][0])
        self.assertIn('**User Volume**', replies[0][0])
        self.assertIn('**Mute**', replies[0][0])
        self.assertIn('only affect what you hear', replies[0][0])

    async def test_user_must_be_in_voice_channel(self):
        client, _, member, interaction, replies = self.make_client()
        member.voice = None
        await client.handle_adjust_volume(interaction)
        self.assertTrue(client.pending.empty())
        self.assertFalse(client.volume_setup_pending)
        self.assertTrue(replies[0][1])

    async def test_setup_cannot_be_queued_twice(self):
        client, _, _, interaction, replies = self.make_client()
        await client.handle_adjust_volume(interaction)
        await client.handle_adjust_volume(interaction)
        self.assertEqual(client.pending.qsize(), 1)
        self.assertEqual(len(replies), 2)

    async def test_error_messages_are_in_english(self):
        client, channel, member, interaction, replies = self.make_client()
        interaction.guild = FakeGuild(9999)
        await client.handle_adjust_volume(interaction)
        self.assertIn('configured Discord server', replies[-1][0])
        self.assertTrue(replies[-1][1])

        interaction.guild = channel.guild
        member.voice = None
        await client.handle_adjust_volume(interaction)
        self.assertIn('Please join a regular voice channel', replies[-1][0])

        member.voice = types.SimpleNamespace(channel=channel)
        client.settings = load_settings({
            'DISCORD_TOKEN_JOIN': 'dummy', 'GUILD_ID': '1234',
            'VOICE_CHANNEL_IDS': '444',
        })
        await client.handle_adjust_volume(interaction)
        self.assertIn('not enabled for the announcer', replies[-1][0])

    async def test_cooldown_and_busy_messages_are_in_english(self):
        client, _, member, interaction, replies = self.make_client()
        await client.handle_adjust_volume(interaction)
        await client.handle_adjust_volume(interaction)
        self.assertIn('seconds', replies[-1][0])

        client.last_volume_setup_by_user.clear()
        await client.handle_adjust_volume(interaction)
        self.assertIn('already running or queued', replies[-1][0])

    async def test_setup_plays_repeatedly_and_disconnects(self):
        client, channel, member, _, _ = self.make_client()
        request = self.bot_module.VolumeSetup(channel.id, member)
        client.get_channel = lambda ident: channel
        with patch.object(self.bot_module, 'VOLUME_SETUP_SECONDS', 0.035), \
                patch.object(self.bot_module, 'VOLUME_SAMPLE_INTERVAL_SECONDS', 0.01), \
                patch.object(client, 'prepare_audio', new_callable=AsyncMock) as synth, \
                patch.object(client, 'connect_voice', new_callable=AsyncMock) as join, \
                patch.object(client, 'play_audio', new_callable=AsyncMock) as play, \
                patch.object(client, 'disconnect_voice', new_callable=AsyncMock) as leave:
            await client.run_volume_setup(request)
            synth.assert_awaited_once()
            join.assert_awaited_once_with(channel)
            self.assertGreaterEqual(play.await_count, 2)
            leave.assert_awaited_once()

    async def test_setup_does_not_join_after_requester_moves(self):
        client, channel, member, _, _ = self.make_client()
        member.voice = None
        client.get_channel = lambda ident: channel
        with patch.object(client, 'connect_voice', new_callable=AsyncMock) as join:
            await client.run_volume_setup(self.bot_module.VolumeSetup(channel.id, member))
            join.assert_not_awaited()

    async def test_worker_skips_stale_announcements_and_resets_flag(self):
        client, channel, member, _, _ = self.make_client()
        client.volume_setup_pending = True
        old = self.bot_module.Announcement(channel.id, 'Old Event', 'joined', time.monotonic() - 200)
        client.pending.put_nowait(old)
        client.pending.put_nowait(self.bot_module.VolumeSetup(channel.id, member))
        with patch.object(client, 'announce', new_callable=AsyncMock) as announce, \
                patch.object(client, 'run_volume_setup', new_callable=AsyncMock) as setup:
            worker = asyncio.create_task(client.announcement_worker())
            try:
                await asyncio.wait_for(client.pending.join(), timeout=1)
            finally:
                worker.cancel()
                await asyncio.gather(worker, return_exceptions=True)
            announce.assert_not_awaited()
            setup.assert_awaited_once()
            self.assertFalse(client.volume_setup_pending)


if __name__ == '__main__':
    unittest.main()
