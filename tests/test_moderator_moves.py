"""Integration-style unit tests for moderator-move messages without Discord I/O."""

import asyncio
import types
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from config import load_settings
from test_volume_setup import FakeGuild, FakeVoiceChannel, load_bot_with_fakes


class MoveAnnouncementsTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.module = load_bot_with_fakes()

    def bot(self, mode="leave"):
        return self.module.VoiceAnnouncer(load_settings({
            "DISCORD_TOKEN_JOIN": f"fake-{mode}", "GUILD_ID": "9876",
        }, announce_mode=mode))

    def prepare(self, records, *, permission=True):
        guild = FakeGuild(9876)
        guild.me = types.SimpleNamespace(guild_permissions=types.SimpleNamespace(view_audit_log=permission))
        old = FakeVoiceChannel(101, guild, "General")
        new = FakeVoiceChannel(202, guild, "Gaming", public=False)
        actor = types.SimpleNamespace(id=77, display_name="Anna", name="Anna")
        audit_entries = []
        for i, record in enumerate(records):
            audit_entries.append(types.SimpleNamespace(
                id=10001+i,
                created_at=record.get("created_at", datetime.now(timezone.utc)),
                user=record.get("user", actor),
                user_id=record.get("user_id", 77),
                extra=types.SimpleNamespace(
                    channel=types.SimpleNamespace(id=record.get("channel_id", 202)),
                    count=record.get("count", 1),
                ),
                target=None,
            ))
        async def audits(*, limit, action):
            for entry in audit_entries:
                yield entry
        guild.audit_logs = audits
        member = types.SimpleNamespace(id=42, bot=False, guild=guild, display_name="Max")
        return guild, old, new, member

    async def switched(self, bot, old, new, member):
        with patch.object(self.module, "MOVE_AUDIT_FIRST_CHECK_SECONDS", 0), \
             patch.object(self.module, "MOVE_AUDIT_RETRY_SECONDS", 0):
            await bot.on_voice_state_update(
                member, types.SimpleNamespace(channel=old), types.SimpleNamespace(channel=new)
            )
        return bot.pending.get_nowait()

    async def test_moderator_move_announced_with_actor_and_private_destination(self):
        bot = self.bot()
        _, old, new, member = self.prepare([{}])
        item = await self.switched(bot, old, new, member)
        self.assertEqual(item.action, "moved")
        self.assertEqual(item.message, "Anna moved Max to channel Gaming.")

    async def test_regular_self_switch_without_matching_audit_keeps_old_text(self):
        bot = self.bot()
        _, old, new, member = self.prepare([])
        item = await self.switched(bot, old, new, member)
        self.assertEqual(item.message, "Max switched to channel Gaming.")

    async def test_no_audit_permission_falls_back_without_http_request(self):
        bot = self.bot()
        guild, old, new, member = self.prepare([{}], permission=False)
        def forbidden(**kwargs):
            raise AssertionError("Audit log must not be accessed without permission")
        guild.audit_logs = forbidden
        item = await self.switched(bot, old, new, member)
        self.assertEqual(item.message, "Max switched to channel Gaming.")

    async def test_aggregated_audit_entry_does_not_name_moderator(self):
        bot = self.bot()
        _, old, new, member = self.prepare([{"count": 2}])
        item = await self.switched(bot, old, new, member)
        self.assertEqual(item.action, "switched")

    async def test_destination_mismatch_does_not_name_moderator(self):
        bot = self.bot()
        _, old, new, member = self.prepare([{"channel_id": 303}])
        item = await self.switched(bot, old, new, member)
        self.assertEqual(item.action, "switched")

    async def test_actor_is_moved_member_does_not_name_them(self):
        bot = self.bot()
        actor = types.SimpleNamespace(id=42, display_name="Max", name="Max")
        _, old, new, member = self.prepare([{"user": actor, "user_id": 42}])
        item = await self.switched(bot, old, new, member)
        self.assertEqual(item.action, "switched")

    async def test_competing_voice_changes_avoid_wrong_attribution(self):
        bot = self.bot()
        guild, old, new, member = self.prepare([{}])
        other = types.SimpleNamespace(id=43, bot=False, guild=guild, display_name="Jules")
        with patch.object(self.module, "MOVE_AUDIT_FIRST_CHECK_SECONDS", 0.01), \
             patch.object(self.module, "MOVE_AUDIT_RETRY_SECONDS", 0):
            results = await asyncio.gather(
                bot.on_voice_state_update(member, types.SimpleNamespace(channel=old), types.SimpleNamespace(channel=new)),
                bot.on_voice_state_update(other, types.SimpleNamespace(channel=old), types.SimpleNamespace(channel=new)),
            )
        self.assertEqual(len(results), 2)
        self.assertEqual(bot.pending.get_nowait().action, "switched")
        self.assertEqual(bot.pending.get_nowait().action, "switched")

    async def test_audit_error_falls_back(self):
        bot = self.bot()
        guild, old, new, member = self.prepare([{}])
        async def broken(*, limit, action):
            raise self.module.discord.HTTPException("fake permission problem")
            yield  # noqa: creates async generator
        guild.audit_logs = broken
        item = await self.switched(bot, old, new, member)
        self.assertEqual(item.action, "switched")

    async def test_join_bot_never_queries_audit_log(self):
        bot = self.bot("join")
        guild, old, new, member = self.prepare([{}])
        def forbidden(**kwargs):
            raise AssertionError("Join bot must not read audit log")
        guild.audit_logs = forbidden
        item = await self.switched(bot, old, new, member)
        self.assertEqual(item.action, "joined")
        self.assertEqual(item.message, "Max joined the channel.")

    async def test_disconnect_is_unchanged(self):
        bot = self.bot()
        _, old, _, member = self.prepare([{}])
        item = await self.switched(bot, old, None, member)
        self.assertEqual(item.message, "Max left the channel.")


if __name__ == "__main__":
    unittest.main()
