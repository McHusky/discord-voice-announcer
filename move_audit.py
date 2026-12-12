"""Conservative, best-effort correlation of Discord voice changes and audit log moves.

Discord's MEMBER_MOVE audit entries usually have no target member ID and may
aggregate multiple moves.  This helper NEVER treats such a record as proof:
when the evidence is not singular, the caller keeps the ordinary switch text.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

# Clock skew/network delivery allowance for an audit entry versus voice event.
ENTRY_BEFORE_EVENT_SECONDS = 1.25
ENTRY_AFTER_EVENT_SECONDS = 1.50
# If two members arrive in the same channel close together, we cannot
# confidently attribute an audit entry without a target member ID.
COMPETING_SWITCH_WINDOW_SECONDS = 4.0
HISTORY_RETENTION_SECONDS = 12.0
MAX_REMEMBERED_ENTRIES = 256


@dataclass(frozen=True)
class VoiceSwitch:
    member_id: int
    destination_id: int
    occurred_at: datetime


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
        self.used_entries: set[int] = set()
        self.used_order: list[int] = []

    def record(self, member_id: int, destination_id: int, at: datetime) -> VoiceSwitch:
        self.observed = [
            move for move in self.observed
            if abs((at - move.occurred_at).total_seconds()) <= HISTORY_RETENTION_SECONDS
        ]
        observed = VoiceSwitch(member_id, destination_id, at)
        self.observed.append(observed)
        return observed

    def match(self, move: VoiceSwitch, entries: list[MoveAuditRecord]) -> MoveAuditRecord | None:
        # The audit API does not include the moved member's ID. Multiple
        # arrivals into one channel within this window are ambiguous.
        competing = [
            other for other in self.observed
            if other.destination_id == move.destination_id
            and abs((other.occurred_at - move.occurred_at).total_seconds()) <= COMPETING_SWITCH_WINDOW_SECONDS
        ]
        if len(competing) != 1 or competing[0] is not move:
            return None

        candidates: list[MoveAuditRecord] = []
        for entry in entries:
            if entry.entry_id in self.used_entries:
                continue
            if entry.destination_id != move.destination_id or entry.count != 1:
                # Discord may combine moves by the same executor/target channel.
                continue
            if entry.actor_id == move.member_id or not entry.actor_name:
                # Someone with MOVE_MEMBERS may also move themselves.
                continue
            if entry.target_id is not None and entry.target_id != move.member_id:
                continue
            if entry.created_at.tzinfo is None or move.occurred_at.tzinfo is None:
                continue
            offset = (entry.created_at - move.occurred_at).total_seconds()
            if -ENTRY_BEFORE_EVENT_SECONDS <= offset <= ENTRY_AFTER_EVENT_SECONDS:
                candidates.append(entry)

        return candidates[0] if len(candidates) == 1 else None

    def consume(self, entry_id: int) -> None:
        """Prevent a single (usually targetless) audit entry being reused."""
        if entry_id in self.used_entries:
            return
        self.used_entries.add(entry_id)
        self.used_order.append(entry_id)
        if len(self.used_order) > MAX_REMEMBERED_ENTRIES:
            old = self.used_order.pop(0)
            self.used_entries.discard(old)
