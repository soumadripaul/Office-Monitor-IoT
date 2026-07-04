"""Office Monitor Discord bot.

A small discord.py bot that wraps the project's REST API in conversational
commands. The bot itself never opens the Django database — every read goes
through :class:`discord_bot.api_client.OfficeAPIClient`.
"""

from __future__ import annotations

from . import alert_watcher, api_client, config, formatting  # noqa: F401 — re-exports

__all__ = ["config", "api_client", "formatting", "alert_watcher"]
