"""Centralized Channels broadcasters for the API layer.

Every consumer in :mod:`api.consumers` listens on a named Channels group;
the helpers below are the single place to push messages onto those groups.
Both signal handlers and service-layer code (``simulator.services``,
``alerts.services``) go through these functions so the wire format stays
in sync.

Group / event names are exposed as module-level constants so consumers can
import them directly without typos.

The functions are all *best-effort*: they swallow errors raised when the
channel layer is not available (e.g. during a one-off test that bypasses
ASGI) and fall back to ``logger.exception``. The HTTP request that triggered
the broadcast must never fail because the WebSocket layer hiccupped.
"""

from __future__ import annotations

import logging
from typing import Any, Iterable

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db.models import Model

from alerts.models import Alert
from alerts.serializers import AlertSerializer
from devices.models import Device, EnergyUsage
from devices.serializers import DeviceSerializer, EnergyUsageSerializer
from power.services import PowerService

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Channels group + event names (consumers MUST use the same names)
# ---------------------------------------------------------------------------

# Discrete channels ------------------------------------------------------------
DEVICE_GROUP = "devices"            # individual device update events
DEVICE_EVENT_TYPE = "device_update"
DEVICE_SNAPSHOT_EVENT_TYPE = "device_snapshot"

ALERT_GROUP = "alerts"              # new / resolved alert events
ALERT_EVENT_TYPE = "alert_update"
ALERT_RESOLVED_EVENT_TYPE = "alert_resolved"

# Compound channel ------------------------------------------------------------
POWER_GROUP = "power"               # full live power snapshot
POWER_EVENT_TYPE = "power_update"

DASHBOARD_GROUP = "dashboard"       # every event type, single-socket UX
DASHBOARD_EVENT_TYPE = "dashboard_update"


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _send(group: str, type_: str, payload: dict) -> None:
    """Best-effort group_send; never raises."""
    try:
        layer = get_channel_layer()
    except Exception:  # pragma: no cover - channels optional
        logger.exception("Channel layer unavailable; skipping broadcast.")
        return
    if layer is None:  # channels not configured
        return
    try:
        async_to_sync(layer.group_send)(group, {"type": type_, **payload})
    except Exception:
        logger.exception("Broadcast to %s failed.", group)


def _fan_out(target_groups: Iterable[str], event_type: str, body: dict) -> None:
    """Push ``body`` (wrapped in the ``event`` field) to several groups."""
    for group in target_groups:
        _send(group, event_type, {"event": body})


# ---------------------------------------------------------------------------
# Public broadcast helpers
# ---------------------------------------------------------------------------


def broadcast_device_update(device: Device) -> None:
    """Push a single :class:`Device` payload to device + dashboard listeners."""
    payload = DeviceSerializer(device).data
    _send(DEVICE_GROUP, DEVICE_EVENT_TYPE, {"device": payload})
    _fan_out(
        (DASHBOARD_GROUP,),
        DASHBOARD_EVENT_TYPE,
        {"kind": "device", "device": payload},
    )


def broadcast_device_snapshot(devices: Iterable[Device]) -> None:
    """Push the full device list — used at connect time."""
    payload = DeviceSerializer(devices, many=True).data
    _send(DEVICE_GROUP, DEVICE_SNAPSHOT_EVENT_TYPE, {"devices": payload})
    _fan_out(
        (DASHBOARD_GROUP,),
        DASHBOARD_EVENT_TYPE,
        {"kind": "device_snapshot", "devices": payload},
    )


def broadcast_alert(alert) -> None:
    """Push a newly-created :class:`alerts.models.Alert` to listeners."""
    payload = AlertSerializer(alert).data
    _send(ALERT_GROUP, ALERT_EVENT_TYPE, {"alert": payload})
    _fan_out(
        (DASHBOARD_GROUP,),
        DASHBOARD_EVENT_TYPE,
        {"kind": "alert", "alert": payload},
    )


def broadcast_alert_resolved(alert) -> None:
    """Push a 'resolved' update for an :class:`alerts.models.Alert`."""
    payload = AlertSerializer(alert).data
    _send(ALERT_GROUP, ALERT_RESOLVED_EVENT_TYPE, {"alert": payload})
    _fan_out(
        (DASHBOARD_GROUP,),
        DASHBOARD_EVENT_TYPE,
        {"kind": "alert_resolved", "alert": payload},
    )


def broadcast_power_snapshot() -> None:
    """Compute the current power snapshot and broadcast it."""
    snap = PowerService().snapshot()
    payload = snap.to_dict()
    _send(POWER_GROUP, POWER_EVENT_TYPE, {"snapshot": payload})
    _fan_out(
        (DASHBOARD_GROUP,),
        DASHBOARD_EVENT_TYPE,
        {"kind": "power", "snapshot": payload},
    )


def broadcast_energy_usage_update(usage: EnergyUsage) -> None:
    """Push a per-day :class:`EnergyUsage` mutation (increment/reset)."""
    payload = EnergyUsageSerializer(usage).data
    _send(POWER_GROUP, POWER_EVENT_TYPE, {"energy_usage": payload})
    _fan_out(
        (DASHBOARD_GROUP,),
        DASHBOARD_EVENT_TYPE,
        {"kind": "energy_usage", "energy_usage": payload},
    )


def broadcast_initial_dashboard_state() -> dict:
    """Return (without sending) the bootstrap state pushed on dashboard connect."""
    snap = PowerService().snapshot().to_dict()
    devices = DeviceSerializer(Device.objects.all().order_by("room", "name"), many=True).data
    # Include the most-recent alerts (newest first) so the dashboard panel
    # can render its rows immediately on connect without a REST round-trip.
    alerts = AlertSerializer(
        Alert.objects.all().order_by("-timestamp")[:50], many=True
    ).data
    return {
        "kind": "bootstrap",
        "snapshot": snap,
        "devices": devices,
        "alerts": alerts,
    }
