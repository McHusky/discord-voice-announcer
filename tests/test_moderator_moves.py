"""Integration-style unit tests for moderator-move messages without Discord I/O."""

import asyncio
import types
import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import patch, AsyncMock

from config import load_settings
from move_audit import MoveAuditRecord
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

    async def test_aggregate_count_increment_detects_second_moderator_move(self):
        bot = self.bot()
        guild, old, new, member = self.prepare([{
            "count": 3,
            "created_at": datetime.now(timezone.utc)-timedelta(seconds=45),
        }])
        # The leave identity has already read count=2 before this switch.
        previous = MoveAuditRecord(
            entry_id=10001, actor_id=77, actor_name="Anna",
            destination_id=new.id, count=2,
            created_at=datetime.now(timezone.utc)-timedelta(seconds=45),
        )
        bot.move_matcher.observe_audits([previous], datetime.now(timezone.utc)-timedelta(seconds=2))
        item = await self.switched(bot, old, new, member)
        self.assertEqual(item.message, "Anna moved Max to channel Gaming.")

    async def test_moderator_name_resolves_from_member_cache_when_user_missing(self):
        bot = self.bot()
        guild, old, new, member = self.prepare([{"user": None, "user_id": 77}])
        guild.get_member = lambda actor_id: types.SimpleNamespace(display_name="Anna") if actor_id == 77 else None
        item = await self.switched(bot, old, new, member)
        self.assertEqual(item.message, "Anna moved Max to channel Gaming.")

    async def test_moderator_name_resolves_from_discord_rest_when_uncached(self):
        bot = self.bot()
        guild, old, new, member = self.prepare([{"user": None, "user_id": 77}])
        bot.fetch_user = AsyncMock(return_value=types.SimpleNamespace(name="Anna"))
        item = await self.switched(bot, old, new, member)
        self.assertEqual(item.message, "Anna moved Max to channel Gaming.")
        bot.fetch_user.assert_awaited()

    async def test_audit_entries_arrive_after_first_poll(self):
        bot = self.bot()
        guild, old, new, member = self.prepare([])
        calls = 0
        async def audits(*, limit, action):
            nonlocal calls
            calls += 1
            if calls >= 2:
                yield types.SimpleNamespace(
                    id=10001, created_at=datetime.now(timezone.utc),
                    user=types.SimpleNamespace(id=77, display_name="Anna"), user_id=77,
                    target=None,
                    extra=types.SimpleNamespace(channel=types.SimpleNamespace(id=new.id), count=1),
                )
        guild.audit_logs = audits
        # Normally retries are 1.3s apart and exceed the 0.5s cache TTL.
        # Tests run retries instantly, so disable the short cache here.
        with patch.object(self.module, "MOVE_AUDIT_CACHE_SECONDS", 0):
            item = await self.switched(bot, old, new, member)
        self.assertEqual(item.message, "Anna moved Max to channel Gaming.")
        self.assertGreaterEqual(calls, 2)

    async def test_on_ready_checks_permission_and_loads_audit_baseline(self):
        bot = self.bot()
        guild, _, _, _ = self.prepare([])
        bot.get_guild = lambda _guild_id: guild
        bot.user = "LeaveTest"
        await bot.on_ready()
        self.assertEqual(bot.audit_cache, [])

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
