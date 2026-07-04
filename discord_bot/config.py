"""Runtime configuration for the Discord bot.

All values are loaded from environment variables (or a local ``.env`` file
via ``python-dotenv`` if installed). The bot **never** talks to the database
directly — it only needs to know where the Django REST API is reachable.
"""

from __future__ import annotations

import os
import logging
from typing import Optional


def _get_bool(name: str, default: bool = False) -> bool:
    """Parse a boolean-ish environment variable."""
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _get_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw.strip())
    except ValueError as exc:
        raise ValueError(
            f"Environment variable {name!r} must be an integer, got {raw!r}"
        ) from exc


# Load .env if present (best-effort; missing module is fine).
try:
    from dotenv import load_dotenv  # type: ignore

    load_dotenv()
except Exception:  # pragma: no cover - dotenv is optional
    pass


# --- Required ----------------------------------------------------------------

DISCORD_TOKEN: Optional[str] = os.environ.get("DISCORD_TOKEN") or None
API_BASE_URL: str = (
    os.environ.get("API_BASE_URL")
    or os.environ.get("OFFICE_API_BASE_URL")
    or "http://127.0.0.1:8000"
).rstrip("/")


def _require(value: Optional[str], name: str) -> str:
    if not value:
        raise RuntimeError(
            f"Missing required environment variable: {name}. "
            f"Set it in your environment or in a .env file."
        )
    return value


# --- Optional tunables --------------------------------------------------------

COMMAND_PREFIX: str = os.environ.get("COMMAND_PREFIX", "!").strip() or "!"

# Default history window for the ``!usage`` command (days).
USAGE_DEFAULT_DAYS: int = _get_int("USAGE_DEFAULT_DAYS", 7)

# HTTP timeouts for the API client (seconds).
API_TIMEOUT_SECONDS: float = float(os.environ.get("API_TIMEOUT_SECONDS", "10"))

# Verbose mode: when true, every API response is logged.
LOG_API_RESPONSES: bool = _get_bool("LOG_API_RESPONSES", False)

# Name used in the startup banner.
BOT_NAME: str = os.environ.get("BOT_NAME", "Office Monitor Bot")

# --- Alert watcher -----------------------------------------------------------
#
# The bot can subscribe to backend alerts by polling
# ``GET /api/alerts/?resolved=false`` every ``ALERT_POLL_SECONDS`` seconds and
# posting any *new* alerts to a single configured Discord channel.
#
# Deduplication is two-layered:
#
# 1. ``ALERT_SINCE_ID_FILE`` stores the highest ``Alert.id`` we've already
#    posted, so a restart never re-posts old alerts.
# 2. An in-memory per-slug cooldown (``ALERT_DEDUPE_MINUTES``) ensures that
#    even if the same situation keeps re-firing the engine, we don't spam
#    Discord with identical copies within the cooldown window.

# Master switch — set to ``false`` to disable the watcher entirely (the bot
# keeps serving ``!status`` / ``!room`` etc.).
ALERT_WATCHER_ENABLED: bool = _get_bool("ALERT_WATCHER_ENABLED", True)

# Master switch for actually *posting* to Discord. When false, the watcher
# still runs and logs new alerts but never sends messages.
ALERT_AUTO_POST: bool = _get_bool("ALERT_AUTO_POST", True)

# Required: channel snowflake the bot should post alerts into.
ALERT_CHANNEL_ID: Optional[int] = None
_raw_channel = os.environ.get("ALERT_CHANNEL_ID")
if _raw_channel:
    try:
        ALERT_CHANNEL_ID = int(_raw_channel.strip())
    except ValueError as exc:
        raise ValueError(
            f"Environment variable 'ALERT_CHANNEL_ID' must be an integer, "
            f"got {_raw_channel!r}"
        ) from exc

# Polling cadence (seconds). The alert engine itself ticks every 60s so
# 15s gives a couple of chances to pick up each new alert without thrashing.
ALERT_POLL_SECONDS: int = _get_int("ALERT_POLL_SECONDS", 15)

# How long to ignore repeated fires of the same alert slug for the same room.
ALERT_DEDUPE_MINUTES: int = _get_int("ALERT_DEDUPE_MINUTES", 30)

# Optional severity gate — alerts strictly below this are logged but not posted.
# Valid values match :class:`Alert.Severity` (info < warning < critical).
ALERT_MIN_SEVERITY: str = (
    os.environ.get("ALERT_MIN_SEVERITY", "warning").strip().lower() or "warning"
)

# File that stores the highest ``Alert.id`` we've already posted.
ALERT_SINCE_ID_FILE: str = (
    os.environ.get("ALERT_SINCE_ID_FILE", ".alert_watermark")
).strip() or ".alert_watermark"

# Friendly aliases users can type after ``!room``. The bot normalises these
# (case- and whitespace-insensitive) before sending them to the REST API,
# which only accepts the canonical RoomChoices values.
ROOM_ALIASES: dict[str, str] = {
    "drawing": "Drawing Room",
    "drawing room": "Drawing Room",
    "drawingroom": "Drawing Room",
    "dr": "Drawing Room",
    "work1": "Work Room 1",
    "work 1": "Work Room 1",
    "workroom1": "Work Room 1",
    "work room 1": "Work Room 1",
    "wr1": "Work Room 1",
    "work2": "Work Room 2",
    "work 2": "Work Room 2",
    "workroom2": "Work Room 2",
    "work room 2": "Work Room 2",
    "wr2": "Work Room 2",
}


def resolve_room(user_input: str) -> Optional[str]:
    """Map a user-typed room alias to its canonical RoomChoices label.

    Returns ``None`` when the input is not a recognised alias.
    """
    if not user_input:
        return None
    key = user_input.strip().lower()
    return ROOM_ALIASES.get(key)


# --- Logging ------------------------------------------------------------------

LOG_LEVEL: str = os.environ.get("LOG_LEVEL", "INFO").upper()
LOG_FORMAT: str = os.environ.get(
    "LOG_FORMAT",
    "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)


def configure_logging() -> None:
    """Initialise root logging exactly once."""
    root = logging.getLogger()
    if getattr(root, "_office_monitor_bot_configured", False):
        return
    logging.basicConfig(level=LOG_LEVEL, format=LOG_FORMAT)
    root._office_monitor_bot_configured = True  # type: ignore[attr-defined]
    # Quiet down very chatty libraries unless the user explicitly opted in.
    if LOG_LEVEL not in {"DEBUG"}:
        for noisy in ("discord.http", "discord.gateway", "discord.client"):
            logging.getLogger(noisy).setLevel(logging.WARNING)


# --- Validation at import time ----------------------------------------------

if not DISCORD_TOKEN:
    # We don't *raise* here so the module can still be imported for tests and
    # so ``python -m discord_bot.bot --check`` style commands can run. The bot
    # itself will fail-fast at startup.
    pass

configure_logging()
logger = logging.getLogger("office_monitor.bot.config")


def assert_runtime_configured() -> None:
    """Fail fast when the bot is about to connect but config is incomplete."""
    _require(DISCORD_TOKEN, "DISCORD_TOKEN")
    if not API_BASE_URL:
        raise RuntimeError("API_BASE_URL resolved to an empty string.")
