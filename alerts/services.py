"""Service layer for the alert engine.

Encapsulates the two business rules that govern when an :class:`Alert` is
created, persists them, and broadcasts them to any subscribed WebSocket
clients. The service is intentionally stateless (one instance per tick) so
it can be reused from management commands, REST endpoints, tests, or any
other entrypoint.

Rules implemented
-----------------

1. After-hours reminder
    If the current local time is past ``AFTER_HOUR_START`` (17:00) and at
    least one device is still ``ON`` anywhere in the office, emit one
    "after-hours" alert per unresolved occurrence (deduplicated).

2. Room left ON
    If every device in a room has been ``ON`` continuously for longer
    than ``ROOM_ALL_ON_HOURS`` (2 hours), emit one "room-still-on" alert
    per room per unresolved occurrence (deduplicated).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import List, Optional

from django.db import transaction
from django.utils import timezone

from alerts.models import Alert
from alerts.serializers import AlertSerializer
from devices.choices import DeviceStatus, RoomChoices
from devices.models import Device

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Tunable constants
# ---------------------------------------------------------------------------

# Channels group + event type (must match api/consumers.py)
ALERT_CHANNEL_GROUP = "alerts"
ALERT_CHANNEL_EVENT_TYPE = "alert_update"

# Rule 1: after-hours threshold (24h clock). Alert only fires when hour >= this.
AFTER_HOUR_START = 17

# Rule 2: window for "room has been ON for too long"
ROOM_ALL_ON_HOURS = 2
ROOM_ALL_ON_WINDOW = timedelta(hours=ROOM_ALL_ON_HOURS)

# Tick cadence (seconds) used by the run_alerts management command.
ALERT_TICK_SECONDS = 60

# Stable identifiers used to deduplicate recurring alerts for the same
# trigger. Storing the slug on the alert message makes it trivial to check
# whether a still-active alert already exists for a given situation.
MSG_AFTER_HOURS = "after_hours"
MSG_ROOM_ALL_ON = "room_all_on"


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------


@dataclass
class AlertTickReport:
    """Summary of one alert-engine tick. Useful for logs/tests."""

    mode: str  # "Office Hours" | "After Hours"
    total_devices: int
    active_devices: int
    new_alerts: int
    alerts: List[Alert]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _is_after_hours(now=None) -> bool:
    """Return ``True`` if ``now`` (or local-now) is past 17:00."""
    now = now or timezone.localtime(timezone.now())
    return now.hour >= AFTER_HOUR_START


def _room_all_on_duration_hours(room: str, now=None) -> float:
    """Return how long *all* devices in ``room`` have been continuously ON.

    Walks each device's ``last_changed`` (auto-updated on save). If any
    device is currently OFF, returns 0.0 because the all-ON streak is broken.
    """
    now = now or timezone.localtime(timezone.now())
    devices = Device.objects.filter(room=room)
    if not devices.exists():
        return 0.0

    oldest_change = None
    for d in devices:
        if d.status != DeviceStatus.ON:
            return 0.0
        if oldest_change is None or d.last_changed < oldest_change:
            oldest_change = d.last_changed

    if oldest_change is None:
        return 0.0
    return (now - oldest_change).total_seconds() / 3600.0


def _has_open_alert(room: str, slug: str) -> bool:
    """Return True if an unresolved alert for ``room`` already carries ``slug``."""
    return Alert.objects.filter(
        room=room,
        resolved=False,
        message__startswith=f"[{slug}]",
    ).exists()


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------


class AlertService:
    """Stateless service that evaluates alert rules on each ``tick()``.

    A new instance is created per tick to keep things simple — there's
    no internal mutable state, just DB lookups.
    """

    def __init__(self, channel_layer=None):
        self.channel_layer = channel_layer

    # ------------------------------------------------------------------ public

    def tick(self) -> AlertTickReport:
        """Evaluate both alert rules and persist / broadcast any new alerts."""
        now = timezone.localtime(timezone.now())
        after_hours = _is_after_hours(now)
        mode = "After Hours" if after_hours else "Office Hours"

        devices = list(Device.objects.all())
        active_count = sum(1 for d in devices if d.status == DeviceStatus.ON)

        new_alerts: List[Alert] = []

        # Rule 1 — after-hours device-still-on
        if after_hours and active_count > 0:
            active_rooms = sorted({d.room for d in devices if d.status == DeviceStatus.ON})
            for room in active_rooms:
                alert = self._maybe_create_after_hours_alert(room, devices, now)
                if alert:
                    new_alerts.append(alert)

        # Rule 2 — entire room left ON for > 2 hours
        for room_value, _label in RoomChoices.choices:
            alert = self._maybe_create_room_all_on_alert(room_value, now)
            if alert:
                new_alerts.append(alert)

        for alert in new_alerts:
            self._broadcast(alert)

        return AlertTickReport(
            mode=mode,
            total_devices=len(devices),
            active_devices=active_count,
            new_alerts=len(new_alerts),
            alerts=new_alerts,
        )

    # ------------------------------------------------------------------ rules

    @staticmethod
    def _maybe_create_after_hours_alert(
        room: str, devices: List[Device], now,
    ) -> Optional[Alert]:
        """Rule 1: after 17:00 with any device ON → create one room alert."""
        active_count = sum(1 for d in devices if d.status == DeviceStatus.ON and d.room == room)
        if active_count <= 0:
            return None
        if _has_open_alert(room, MSG_AFTER_HOURS):
            return None

        msg = (
            f"[{MSG_AFTER_HOURS}] {active_count} device(s) still ON after "
            f"{AFTER_HOUR_START}:00 in {room}"
        )
        alert = Alert.objects.create(
            room=room,
            message=msg,
            resolved=False,
            severity=Alert.Severity.WARNING,
        )
        logger.info("Alert created: %s", msg)
        return alert

    @staticmethod
    def _maybe_create_room_all_on_alert(room: str, now) -> Optional[Alert]:
        """Rule 2: all devices in `room` ON continuously for > 2 hours."""
        hours_on = _room_all_on_duration_hours(room, now)
        if hours_on < ROOM_ALL_ON_HOURS:
            return None

        if _has_open_alert(room, MSG_ROOM_ALL_ON):
            return None

        device_count = Device.objects.filter(room=room).count()
        msg = (
            f"[{MSG_ROOM_ALL_ON}] All {device_count} device(s) in {room} "
            f"have been ON for {hours_on:.1f}h (limit {ROOM_ALL_ON_HOURS}h)"
        )
        alert = Alert.objects.create(
            room=room,
            message=msg,
            resolved=False,
            severity=Alert.Severity.CRITICAL,
        )
        logger.info("Alert created: %s", msg)
        return alert

    # ------------------------------------------------------------------ broadcast

    def _broadcast(self, alert: Alert) -> None:
        """Push the new alert to the Channels ``alerts`` group, if available."""
        if not self.channel_layer:
            return
        try:
            from asgiref.sync import async_to_sync  # channels is optional
            payload = AlertSerializer(alert).data
            async_to_sync(self.channel_layer.group_send)(
                ALERT_CHANNEL_GROUP,
                {"type": ALERT_CHANNEL_EVENT_TYPE, "alert": payload},
            )
        except Exception:  # pragma: no cover - broadcast is best-effort
            logger.exception("Failed to broadcast alert %s", alert.pk)


# ---------------------------------------------------------------------------
# Convenience helpers (mirrors simulator.services.broadcast_snapshot)
# ---------------------------------------------------------------------------


def resolve_alert(alert_id: int) -> Optional[Alert]:
    """Mark an alert resolved and broadcast the update."""
    with transaction.atomic():
        try:
            alert = Alert.objects.get(pk=alert_id)
        except Alert.DoesNotExist:
            return None
        if not alert.resolved:
            alert.resolved = True
            alert.save(update_fields=["resolved"])
    return alert