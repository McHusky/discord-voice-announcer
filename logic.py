"""Pure helpers for deciding which channel changes should be announced."""

from __future__ import annotations


def plan_channel_events(
    previous_channel_id: int | None,
    current_channel_id: int | None,
    announce_leaves: bool = True,
    announce_mode: str = "both",
) -> tuple[tuple[int, str], ...]:
    """Return (channel ID, verb) pairs in the order they should be announced.

    Mute/deafen/video changes do not change the channel and should not trigger audio.
    Moves produce a switch event in the old channel and a join event in the new one.
    Modes join/leave isolate separate bot tokens. Mode both is for compatibility.
    """
    if announce_mode not in {"join", "leave", "both"}:
        raise ValueError("announce_mode must be join, leave or both")
    if previous_channel_id == current_channel_id:
        return ()

    events: list[tuple[int, str]] = []
    if previous_channel_id is not None and announce_mode in {"leave", "both"}:
        # ANNOUNCE_LEAVES is a legacy option only for mode=both.
        if announce_mode == "leave" or announce_leaves:
            action = "switched" if current_channel_id is not None else "left"
            events.append((previous_channel_id, action))
    if current_channel_id is not None and announce_mode in {"join", "both"}:
        events.append((current_channel_id, "joined"))
    return tuple(events)
