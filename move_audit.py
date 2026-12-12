"""Conservative best-effort correlation for Discord MEMBER_MOVE audit entries.

Discord often aggregates MEMBER_MOVE records by executor and destination. The
record's ID and creation time stay the same while its count increases. Therefore
matching on created_at and count == 1 alone misses many legitimate moves.

The API does NOT provide the moved member's ID. Attribute an executor only when
one recent channel switch can be matched to a new single entry or an observed
count increase by exactly one. Unknown / ambiguous cases use ordinary speech.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

# Audit records are sometimes visible seconds after VOICE_STATE_UPDATE. Allow
# both directions without blindly trusting long-lived old audit records.
ENTRY_BEFORE_EVENT_SECONDS = 4.0
ENTRY_AFTER_EVENT_SECONDS = 11.0
COMPETING_SWITCH_WINDOW_SECONDS = 7.0
HISTORY_RETENTION_SECONDS = 24.0
# Aggregated records can be attributed only if their previous count was
# observed before this event, reasonably recently.
MAX_BASELINE_AGE_SECONDS = 120.0
MAX_REMEMBERED_ENTRIES = 256


@dataclass(frozen=True)
class VoiceSwitch:
    member_id: int
    destination_id: int
    occurred_at: datetime
    baseline_counts: dict[int, int] = field(default_factory=dict)


@dataclass(frozen=True)
class MoveAuditRecord:
    entry_id: int
    actor_id: int
    actor_name: str
    destination_id: int
    count: int
    created_at: datetime
    target_id: int | None = None


class MoveAuditMatcher:
    def __init__(self) -> None:
        self.observed: list[VoiceSwitch] = []
        # Last fetched audit count and timestamp for each record, used to
        # distinguish a fresh increment from an old aggregated record.
        self.last_seen: dict[int, tuple[int, datetime]] = {}
        # Repeated increases on an aggregate entry are separate actions.
        self.used_versions: set[tuple[int, int]] = set()
        self.used_order: list[tuple[int, int]] = []

    def observe_audits(self, records: list[MoveAuditRecord], at: datetime) -> None:
        """Store the count baseline from an actual REST audit-log fetch."""
        if at.tzinfo is None:
            return
        self.last_seen = {
            entry_id: (count, when)
            for entry_id, (count, when) in self.last_seen.items()
            if when.tzinfo is not None
            and 0 <= (at - when).total_seconds() <= MAX_BASELINE_AGE_SECONDS
        }
        for entry in records:
            if entry.count > 0:
                self.last_seen[entry.entry_id] = (entry.count, at)
        if len(self.last_seen) > MAX_REMEMBERED_ENTRIES:
            by_time = sorted(self.last_seen, key=lambda key: self.last_seen[key][1])
            for key in by_time[:-MAX_REMEMBERED_ENTRIES]:
                del self.last_seen[key]

    def record(self, member_id: int, destination_id: int, at: datetime) -> VoiceSwitch:
        self.observed = [
            event for event in self.observed
            if abs((at - event.occurred_at).total_seconds()) <= HISTORY_RETENTION_SECONDS
        ]
        baselines = {
            entry_id: count
            for entry_id, (count, seen_at) in self.last_seen.items()
            if seen_at.tzinfo is not None
            and at.tzinfo is not None
            and 0 <= (at - seen_at).total_seconds() <= MAX_BASELINE_AGE_SECONDS
        }
        event = VoiceSwitch(member_id, destination_id, at, baselines)
        self.observed.append(event)
        return event

    def match(self, move: VoiceSwitch, entries: list[MoveAuditRecord]) -> MoveAuditRecord | None:
        competitors = [
            other for other in self.observed
            if other.destination_id == move.destination_id
            and abs((other.occurred_at - move.occurred_at).total_seconds()) <= COMPETING_SWITCH_WINDOW_SECONDS
        ]
        if len(competitors) != 1 or competitors[0] is not move:
            return None

        candidates: list[MoveAuditRecord] = []
        for entry in entries:
            if (entry.entry_id, entry.count) in self.used_versions:
                continue
            if entry.destination_id != move.destination_id or entry.count < 1:
                continue
            if entry.actor_id == move.member_id or not entry.actor_name:
                continue
            if entry.target_id is not None and entry.target_id != move.member_id:
                continue
            if entry.created_at.tzinfo is None or move.occurred_at.tzinfo is None:
                continue

            previous_count = move.baseline_counts.get(entry.entry_id)
            if previous_count is not None:
                # The record existed before this channel switch. Only an
                # exactly-one count increment may safely be correlated.
                if entry.count == previous_count + 1:
                    candidates.append(entry)
                continue

            # New record: accept only a singular entry that was created near
            # the voice change. An unseen aggregate has no safe baseline.
            if entry.count != 1:
                continue
            offset = (entry.created_at - move.occurred_at).total_seconds()
            if -ENTRY_BEFORE_EVENT_SECONDS <= offset <= ENTRY_AFTER_EVENT_SECONDS:
                candidates.append(entry)

        return candidates[0] if len(candidates) == 1 else None

    def consume(self, entry_id: int, count: int = 1) -> None:
        """Mark one record version, not its ID forever (aggregates can grow)."""
        version = (entry_id, count)
        if version in self.used_versions:
            return
        self.used_versions.add(version)
        self.used_order.append(version)
        if len(self.used_order) > MAX_REMEMBERED_ENTRIES:
            self.used_versions.discard(self.used_order.pop(0))
