"""Django signals that turn ORM mutations into WebSocket broadcasts.

This module is imported once from :class:`api.apps.ApiConfig.ready`. The
handlers below run inside the same transaction as the original ``save()``
so consumers only see *committed* state — the broadcaster helpers do their
own best-effort ``group_send`` after the save returns, so a missing channel
layer never rolls back user input.

Events covered
--------------

* :class:`devices.models.Device`  ``post_save``        → ``device_update`` + ``power_update``
* :class:`devices.models.Device`  ``post_delete``      → ``device_update`` + ``power_update``
* :class:`devices.models.EnergyUsage` ``post_save``    → ``energy_usage_update`` + ``power_update``
* :class:`alerts.models.Alert`    ``post_save``        → ``alert`` / ``alert_resolved``
"""

from __future__ import annotations

import logging

from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from alerts.models import Alert
from devices.models import Device, EnergyUsage

from . import broadcasters

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Device
# ---------------------------------------------------------------------------


@receiver(post_save, sender=Device)
def on_device_saved(sender, instance: Device, created: bool, **kwargs) -> None:
    """Broadcast a device mutation, then refresh the office power snapshot.

    Both the discrete ``devices`` group and the compound ``power`` /
    ``dashboard`` group receive an event so any client subscribed to the
    narrower channel sees it without needing the dashboard socket.
    """
    try:
        broadcasters.broadcast_device_update(instance)
        broadcasters.broadcast_power_snapshot()
    except Exception:  # pragma: no cover - defensive
        logger.exception("device broadcast failed for pk=%s", instance.pk)


@receiver(post_delete, sender=Device)
def on_device_deleted(sender, instance: Device, **kwargs) -> None:
    """Broadcast a synthetic deletion + refresh the office snapshot."""
    try:
        # Re-use the device-update payload with a tombstone flag.
        from devices.serializers import DeviceSerializer

        data = DeviceSerializer(instance).data
        data["deleted"] = True
        from asgiref.sync import async_to_sync
        from channels.layers import get_channel_layer

        layer = get_channel_layer()
        if layer is not None:
            async_to_sync(layer.group_send)(
                broadcasters.DEVICE_GROUP,
                {"type": broadcasters.DEVICE_EVENT_TYPE, "device": data},
            )
            async_to_sync(layer.group_send)(
                broadcasters.DASHBOARD_GROUP,
                {
                    "type": broadcasters.DASHBOARD_EVENT_TYPE,
                    "event": {"kind": "device_deleted", "device": data},
                },
            )
        broadcasters.broadcast_power_snapshot()
    except Exception:  # pragma: no cover - defensive
        logger.exception("device delete broadcast failed for pk=%s", instance.pk)


# ---------------------------------------------------------------------------
# EnergyUsage
# ---------------------------------------------------------------------------


@receiver(post_save, sender=EnergyUsage)
def on_energy_usage_saved(sender, instance: EnergyUsage, **kwargs) -> None:
    """Energy totals only change inside the energy-usage table; refresh power."""
    try:
        broadcasters.broadcast_energy_usage_update(instance)
        broadcasters.broadcast_power_snapshot()
    except Exception:  # pragma: no cover - defensive
        logger.exception("energy usage broadcast failed for pk=%s", instance.pk)


# ---------------------------------------------------------------------------
# Alert
# ---------------------------------------------------------------------------


@receiver(post_save, sender=Alert)
def on_alert_saved(sender, instance: Alert, created: bool, **kwargs) -> None:
    """Broadcast new alerts on create; ``resolved`` toggles on subsequent saves."""
    try:
        if created:
            broadcasters.broadcast_alert(instance)
        elif instance.resolved:
            broadcasters.broadcast_alert_resolved(instance)
        # Always refresh power — office totals are unaffected, but the dashboard
        # bumps its "active alerts" badge when an item is resolved.
        broadcasters.broadcast_power_snapshot()
    except Exception:  # pragma: no cover - defensive
        logger.exception("alert broadcast failed for pk=%s", instance.pk)
