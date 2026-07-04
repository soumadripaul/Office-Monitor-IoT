"""Discord bot bridge for the power service.

This module is a thin adapter — it does **not** import or instantiate the
Discord library. Instead it exposes a small set of pure functions that any
bot framework (discord.py, interactions.py, a webhook handler, etc.) can call
to produce JSON-ready or text-ready summaries.

Keeping the bridge separate from :mod:`power.services` means the bot can be
written, tested, or even replaced without touching the dashboard code path.
"""

from __future__ import annotations

from datetime import date
from typing import Dict, Optional

from .services import HistoricalUsage, PowerService, PowerSnapshot


def get_snapshot() -> Dict[str, object]:
    """Return the current office power snapshot as a JSON-ready dict."""
    return PowerService().snapshot().to_dict()


def get_summary_text() -> str:
    """Return the current snapshot rendered as a multi-line plain-text summary."""
    return PowerService().render_text()


def get_history(days: int = 7, end_date: Optional[date] = None) -> Dict[str, object]:
    """Return the last ``days`` days of energy usage as a JSON-ready dict.

    Args:
        days: Window size (must be >= 1).
        end_date: Optional inclusive end-date. Defaults to today.
    """
    usage: HistoricalUsage = PowerService().historical_usage(days=days, end_date=end_date)
    return usage.to_dict()


def get_today_kwh() -> float:
    """Return today's kWh as a ``float`` — convenience for bot quick-replies."""
    return float(PowerService().today_kwh())


def answer_status_question() -> str:
    """One-line reply for ``"what's the current status?"`` queries."""
    snap: PowerSnapshot = PowerService().snapshot()
    return (
        f"⚡ {snap.total_watts:.2f} W draw — "
        f"{snap.device_counts.devices_on} ON / {snap.device_counts.devices_off} OFF — "
        f"today: {snap.today_kwh:.2f} kWh"
    )