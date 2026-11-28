"""Configuration parsing kept independent of Discord for fast unit tests."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Mapping


@dataclass(frozen=True)
class Settings:
    token: str
    guild_id: int
    channel_ids: frozenset[int]
    announce_leaves: bool
    announce_mode: str
    voice: str
    rate: str
    tts_timeout: float
    log_level: str


def parse_discord_id(value: str, variable: str) -> int:
    try:
        number = int(value.strip())
        if number <= 0:
            raise ValueError("not positive")
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{variable} must be a positive Discord ID.") from exc
    return number


def parse_channel_ids(value: str) -> frozenset[int]:
    if not value.strip():
        return frozenset()
    parts = [p.strip() for p in value.split(",")]
    if any(not p for p in parts):
        raise ValueError("VOICE_CHANNEL_IDS must be comma-separated Discord IDs without empty entries.")
    return frozenset(parse_discord_id(item, "VOICE_CHANNEL_IDS") for item in parts)


def parse_bool(value: str, variable: str) -> bool:
    lowered = value.strip().lower()
    if lowered in ("true", "1", "yes", "on"):
        return True
    if lowered in ("false", "0", "no", "off"):
        return False
    raise ValueError(f"{variable} must be true or false.")


def load_settings(env: Mapping[str, str], *, announce_mode: str = "join") -> Settings:
    token = env.get("DISCORD_TOKEN_JOIN", "").strip()
    if not token or token in {"YOUR_BOT_TOKEN", "YOUR_JOIN_BOT_TOKEN", "PASTE_BOT_TOKEN_HERE"}:
        raise ValueError("DISCORD_TOKEN_JOIN is missing. Set it in Unraid or in your local .env file.")

    # Prefer the same name as McHusky/discord-voice-tracker; retain the old
    # example project's variable as a backwards-compatible alternative.
    guild_raw = env.get("GUILD_ID", "").strip() or env.get("DISCORD_GUILD_ID", "").strip()
    guild_id = parse_discord_id(guild_raw, "GUILD_ID")
    channel_ids = parse_channel_ids(env.get("VOICE_CHANNEL_IDS", ""))
    # Role selection is internal, NOT an Unraid/environment variable.
    # load_paired_settings() always creates one join role and one leave role.
    if announce_mode not in {"join", "leave", "both"}:
        raise ValueError("Internal announce_mode must be join, leave or both.")
    # Legacy switch: only relevant in backwards-compatible 'both' mode.
    announce_leaves = parse_bool(env.get("ANNOUNCE_LEAVES", "true"), "ANNOUNCE_LEAVES")

    voice = env.get("TTS_VOICE", "en-US-JennyNeural").strip()
    if not voice:
        raise ValueError("TTS_VOICE cannot be empty.")

    rate = env.get("TTS_RATE", "-5%").strip()
    if not (len(rate) >= 3 and rate[0] in "+-" and rate[-1] == "%" and rate[1:-1].isdigit()):
        raise ValueError("TTS_RATE must look like -5%, +0% or +10%.")
    if int(rate[:-1]) < -100 or int(rate[:-1]) > 100:
        raise ValueError("TTS_RATE must be between -100% and +100%.")

    try:
        timeout = float(env.get("TTS_TIMEOUT_SECONDS", "25"))
        if not 5 <= timeout <= 120:
            raise ValueError("out of range")
    except (ValueError, TypeError) as exc:
        raise ValueError("TTS_TIMEOUT_SECONDS must be between 5 and 120.") from exc

    level = env.get("LOG_LEVEL", "INFO").strip().upper()
    if level not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
        raise ValueError("LOG_LEVEL must be DEBUG, INFO, WARNING or ERROR.")

    return Settings(
        token=token,
        guild_id=guild_id,
        channel_ids=channel_ids,
        announce_leaves=announce_leaves,
        announce_mode=announce_mode,
        voice=voice,
        rate=rate,
        tts_timeout=timeout,
        log_level=level,
    )


def load_paired_settings(env: Mapping[str, str]) -> tuple[Settings, Settings]:
    """Build independent join and leave clients for one shared Docker container.

    Fail fast when either token is missing: a partial installation would otherwise
    silently announce only joins and make diagnosing Unraid setup difficult.
    """
    primary = load_settings(env, announce_mode="join")
    second_token = env.get("DISCORD_TOKEN_LEAVE", "").strip()
    if not second_token or second_token in {
        "YOUR_LEAVE_BOT_TOKEN", "PASTE_BOT_TOKEN_HERE", "YOUR_BOT_TOKEN"
    }:
        raise ValueError("DISCORD_TOKEN_LEAVE is missing. Configure the second bot token in Unraid.")
    if second_token == primary.token:
        raise ValueError("Join and leave bot tokens must be different Discord tokens.")
    return primary, replace(primary, token=second_token, announce_mode="leave")
