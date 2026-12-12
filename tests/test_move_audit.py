"""Offline safety tests for Discord's targetless MEMBER_MOVE audit entries."""

import unittest
from datetime import datetime, timedelta, timezone

from move_audit import MoveAuditMatcher, MoveAuditRecord


class MoveAuditMatcherTests(unittest.TestCase):
    def setUp(self):
        self.matcher = MoveAuditMatcher()
        self.now = datetime.now(timezone.utc)
        self.move = self.matcher.record(42, 202, self.now)

    def audit(self, **overrides):
        defaults = dict(
            entry_id=10001, actor_id=77, actor_name="Anna",
            destination_id=202, count=1, created_at=self.now,
        )
        defaults.update(overrides)
        return MoveAuditRecord(**defaults)

    def test_single_fresh_event_may_match_one_audit_entry(self):
        self.assertEqual(self.matcher.match(self.move, [self.audit()]).actor_name, "Anna")

    def test_wrong_channel_never_matches(self):
        self.assertIsNone(self.matcher.match(self.move, [self.audit(destination_id=303)]))

    def test_stale_audit_never_matches(self):
        self.assertIsNone(self.matcher.match(self.move, [self.audit(created_at=self.now-timedelta(seconds=5))]))
        self.assertIsNone(self.matcher.match(self.move, [self.audit(created_at=self.now+timedelta(seconds=5))]))

    def test_aggregated_count_never_matches(self):
        self.assertIsNone(self.matcher.match(self.move, [self.audit(count=2)]))

    def test_member_moving_themselves_is_not_attributed_to_someone_else(self):
        self.assertIsNone(self.matcher.match(self.move, [self.audit(actor_id=42)]))

    def test_multiple_candidates_are_ambiguous(self):
        self.assertIsNone(self.matcher.match(self.move, [self.audit(), self.audit(entry_id=10002, actor_id=88)]))

    def test_second_voice_move_to_same_channel_is_ambiguous(self):
        self.matcher.record(49, 202, self.now + timedelta(milliseconds=200))
        self.assertIsNone(self.matcher.match(self.move, [self.audit()]))

    def test_prior_move_to_same_channel_is_ambiguous(self):
        self.matcher.record(49, 202, self.now - timedelta(seconds=2))
        self.assertIsNone(self.matcher.match(self.move, [self.audit()]))

    def test_different_destination_does_not_make_it_ambiguous(self):
        self.matcher.record(49, 404, self.now)
        self.assertIsNotNone(self.matcher.match(self.move, [self.audit()]))

    def test_known_audit_target_must_match_moved_member(self):
        self.assertIsNone(self.matcher.match(self.move, [self.audit(target_id=99)]))
        self.assertIsNotNone(self.matcher.match(self.move, [self.audit(target_id=42)]))

    def test_cannot_reuse_same_targetless_entry_for_another_member(self):
        self.matcher.consume(10001)
        self.assertIsNone(self.matcher.match(self.move, [self.audit()]))

    def test_missing_actor_name_is_not_attributed(self):
        self.assertIsNone(self.matcher.match(self.move, [self.audit(actor_name="")]))

    def test_history_expires(self):
        self.matcher.record(49, 202, self.now + timedelta(seconds=15))
        self.assertEqual(len(self.matcher.observed), 1)

    def test_limited_entry_cache(self):
        for entry in range(300):
            self.matcher.consume(entry)
        self.assertLessEqual(len(self.matcher.used_entries), 256)


if __name__ == "__main__":
    unittest.main()
