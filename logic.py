"""Pure helpers for deciding which channel changes should be announced."""

from __future__ import annotations


def plan_channel_events(
    previous_channel_id: int | None,
    current_channel_id: int | None,
    announce_leaves: bool = True,
) -> tuple[tuple[int, str], ...]:
    """Return (channel ID, verb) pairs in the order they should be announced.

    Mute/deafen/video changes do not change the channel and should not trigger audio.
    Moves produce a leave event in the old channel and a join event in the new one.
    """
    if previous_channel_id == current_channel_id:
        return ()

    events: list[tuple[int, str]] = []
    if previous_channel_id is not None and announce_leaves:
        events.append((previous_channel_id, "left"))
    if current_channel_id is not None:
        events.append((current_channel_id, "joined"))
    return tuple(events)
