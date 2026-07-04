"""Channels consumers for the Office Monitor real-time layer.

Four WebSocket endpoints are exposed (see :mod:`api.routing`):

* ``/ws/devices/``   - one event per :class:`Device` mutation
* ``/ws/alerts/``    - one event per :class:`Alert` create / resolve
* ``/ws/power/``     - one event per office power snapshot refresh
* ``/ws/dashboard/`` - a unified stream that fans-out **every** event so a
  single socket can drive the whole dashboard with zero polling

Wire protocol
-------------

All payloads are JSON. The ``type`` field mirrors the Channels event
handler name (e.g. ``device_update``, ``power_update``, ``alert_update``,
``dashboard_update``). Each consumer method is registered with the
``type`` keyword so the channel layer can dispatch by name.
"""

from __future__ import annotations

import json
import logging

from channels.generic.websocket import AsyncJsonWebsocketConsumer

from .broadcasters import (
    ALERT_GROUP,
    DEVICE_GROUP,
    DASHBOARD_GROUP,
    POWER_GROUP,
    broadcast_initial_dashboard_state,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Generic per-group consumer (re-used for devices / alerts / power)
# ---------------------------------------------------------------------------


class _GroupConsumer(AsyncJsonWebsocketConsumer):
    """Adds the socket to a single named Channels group on connect."""

    group_name: str = ""  # subclasses override

    async def connect(self):
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()
        logger.info("WebSocket connected to %s (channel=%s)",
                    self.group_name, self.channel_name)

    async def disconnect(self, close_code):
        await self.channel_layer.group_discard(
            self.group_name, self.channel_name
        )
        logger.info("WebSocket disconnected from %s (code=%s)",
                    self.group_name, close_code)


# ---------------------------------------------------------------------------
# /ws/devices/
# ---------------------------------------------------------------------------


class DeviceConsumer(_GroupConsumer):
    """Push channel for device mutations."""

    group_name = DEVICE_GROUP

    async def device_update(self, event):
        await self.send_json({"type": "device_update", "device": event["device"]})

    async def device_snapshot(self, event):
        await self.send_json(
            {"type": "device_snapshot", "devices": event["devices"]}
        )


# ---------------------------------------------------------------------------
# /ws/alerts/
# ---------------------------------------------------------------------------


class AlertConsumer(_GroupConsumer):
    """Push channel for new and resolved alerts."""

    group_name = ALERT_GROUP

    async def alert_update(self, event):
        await self.send_json({"type": "alert_update", "alert": event["alert"]})

    async def alert_resolved(self, event):
        await self.send_json(
            {"type": "alert_resolved", "alert": event["alert"]}
        )


# ---------------------------------------------------------------------------
# /ws/power/
# ---------------------------------------------------------------------------


class PowerConsumer(_GroupConsumer):
    """Push channel for the full live power snapshot."""

    group_name = POWER_GROUP

    async def power_update(self, event):
        await self.send_json(
            {"type": "power_update", "snapshot": event.get("snapshot", {})}
        )
        if "energy_usage" in event:
            await self.send_json(
                {"type": "energy_usage_update",
                 "energy_usage": event["energy_usage"]}
            )


# ---------------------------------------------------------------------------
# /ws/dashboard/  (single-socket UX — every event flows through here)
# ---------------------------------------------------------------------------


class DashboardConsumer(_GroupConsumer):
    """All-in-one consumer used by the dashboard SPA.

    Subscribes to the ``dashboard`` Channels group, which receives one
    ``dashboard_update`` event per source change. On connect we push a
    ``bootstrap`` payload with the current snapshot + device list so the
    page renders immediately without polling the REST API.
    """

    group_name = DASHBOARD_GROUP

    async def connect(self):
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

        # Send bootstrap synchronously — we are in an async context, and
        # ORM access here is safe because the ASGI worker already loaded
        # Django via ``asgi.py``.
        from channels.db import database_sync_to_async

        bootstrap = await database_sync_to_async(
            broadcast_initial_dashboard_state
        )()
        await self.send_json({"type": "bootstrap", **bootstrap})

    async def disconnect(self, close_code):
        await self.channel_layer.group_discard(
            self.group_name, self.channel_name
        )

    async def dashboard_update(self, event):
        """Forward any dashboard event verbatim to the client."""
        payload = event.get("event", {})
        kind = payload.get("kind", "unknown")
        await self.send_json({"type": kind, **payload})
