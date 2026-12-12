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
        self.assertIsNone(self.matcher.match(self.move, [self.audit(created_at=self.now-timedelta(seconds=20))]))
        self.assertIsNone(self.matcher.match(self.move, [self.audit(created_at=self.now+timedelta(seconds=20))]))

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
        self.matcher.record(49, 202, self.now + timedelta(seconds=40))
        self.assertEqual(len(self.matcher.observed), 1)

    def test_aggregated_count_increment_matches_from_recent_baseline(self):
        previous = self.audit(count=2, created_at=self.now-timedelta(seconds=50))
        self.matcher.observe_audits([previous], at=self.now-timedelta(seconds=2))
        self.matcher.observed.clear()
        move = self.matcher.record(42, 202, self.now)
        self.assertEqual(move.baseline_counts, {10001: 2})
        changed = self.audit(count=3, created_at=self.now-timedelta(seconds=50))
        self.assertIsNotNone(self.matcher.match(move, [changed]))
        self.matcher.consume(10001, 3)
        self.assertIsNone(self.matcher.match(move, [changed]))
        # An updated aggregate is a different version and can be matched
        # to a subsequent independent member move after another baseline.

    def test_old_aggregate_without_baseline_is_not_attributed(self):
        old = self.audit(count=4, created_at=self.now-timedelta(seconds=50))
        self.assertIsNone(self.matcher.match(self.move, [old]))

    def test_unchanged_aggregate_is_not_attributed(self):
        old = self.audit(count=2, created_at=self.now-timedelta(seconds=50))
        self.matcher.observe_audits([old], at=self.now-timedelta(seconds=2))
        event = self.matcher.record(49, 303, self.now)
        self.assertIsNone(self.matcher.match(event, [old]))

    def test_old_baseline_is_ignored(self):
        old = self.audit(count=2, created_at=self.now-timedelta(seconds=50))
        self.matcher.observe_audits([old], at=self.now-timedelta(seconds=130))
        event = self.matcher.record(49, 303, self.now)
        self.assertEqual(event.baseline_counts, {})
        self.assertIsNone(self.matcher.match(event, [self.audit(count=3, created_at=old.created_at, destination_id=303)]))

    def test_limited_entry_cache(self):
        for entry in range(300):
            self.matcher.consume(entry)
        self.assertLessEqual(len(self.matcher.used_versions), 256)


if __name__ == "__main__":
    unittest.main()
