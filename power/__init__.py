"""Reusable power-monitoring service.

Provides :class:`PowerService`, a stateless facade that aggregates current
draw, per-room totals, on/off counts, today's kWh, and historical usage from
the ``devices`` and ``alerts`` apps. Both the web dashboard and any external
client (e.g. a Discord bot) should consume this single source of truth.
"""

default_app_config = "power.apps.PowerConfig"