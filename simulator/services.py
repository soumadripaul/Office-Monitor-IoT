"""Service layer for the device simulator.

Encapsulates office-hours probability logic, device state transitions,
power calculation, persistence, energy accumulation, and Channels broadcast.
Reusable from management commands, REST endpoints, tests, or other apps.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable, List, Optional

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from devices.choices import DeviceStatus, DeviceType
from devices.models import Device, EnergyUsage
from devices.serializers import DeviceSerializer

logger = logging.getLogger(__name__)


# Power consumption constants (watts)
FAN_POWER_W = Decimal("60.00")
LIGHT_POWER_W = Decimal("15.00")
OFF_POWER_W = Decimal("0.00")

# Office-hours window (24h clock, inclusive lower, exclusive upper)
OFFICE_HOUR_START = 9
OFFICE_HOUR_END = 17

# Transition probabilities per tick (5 seconds)
P_OFF_TO_ON_OFFICE = 0.20   # office hours: more likely to turn ON
P_ON_TO_OFF_OFFICE = 0.05   # office hours: occasionally turned OFF

P_ON_TO_OFF_AFTER = 0.30    # after hours: more likely OFF
P_OFF_TO_ON_AFTER = 0.02    # after hours: occasionally left ON

# Tick interval in seconds — must match the management command loop
TICK_SECONDS = 5

# Minimum flush threshold for EnergyUsage rows (kWh)
ENERGY_FLUSH_THRESHOLD_KWH = Decimal("0.01")

# Channels group name — must match api/consumers.py DeviceConsumer.group_name
CHANNEL_GROUP = "devices"
CHANNEL_EVENT_TYPE = "device_update"


@dataclass
class TickReport:
    """Summary of one simulator tick. Useful for logs/tests."""

    mode: str
    total_devices: int
    active_devices: int
    state_changes: int
    total_power_watts: float
    interval_kwh: float


def is_office_hours(now=None) -> bool:
    """Return True if `now` falls inside the office-hours window."""
    now = now or timezone.localtime(timezone.now())
    return OFFICE_HOUR_START <= now.hour < OFFICE_HOUR_END


def compute_power(device_type: str, status: str) -> Decimal:
    """Return power in watts for the given device type and status."""
    if status == DeviceStatus.OFF:
        return OFF_POWER_W
    if device_type == DeviceType.FAN:
        return FAN_POWER_W
    return LIGHT_POWER_W


class SimulatorService:
    """Stateless service that performs one simulation tick.

    A new instance is created per tick to keep state isolation simple.
    The only stateful piece (energy accumulator) is held by the caller.
    """

    def __init__(self, channel_layer=None):
        self.channel_layer = channel_layer

    def tick(self, accumulated_kwh: float = 0.0) -> tuple[TickReport, float]:
        """Run one simulation tick.

        Args:
            accumulated_kwh: kWh carried over from previous ticks. Updated
                value is returned as `interval_kwh` contribution handled
                inside this method (writes to DB when threshold reached).

            Returns:
                (TickReport, accumulated_kwh remainder) describing what happened this tick.
        """
        now = timezone.localtime(timezone.now())
        today = now.date()
        office = is_office_hours(now)
        mode = "Office Hours" if office else "After Hours"

        devices: List[Device] = list(Device.objects.all())
        if not devices:
            logger.info("Simulator tick skipped: no devices registered.")
            return TickReport(
                mode=mode, total_devices=0, active_devices=0,
                state_changes=0, total_power_watts=0.0, interval_kwh=0.0,
            )

        state_changes = 0
        total_power_watts = 0.0

        for device in devices:
            new_status = self._next_status(device.status, office)
            if new_status != device.status:
                device.status = new_status
                device.power = compute_power(device.type, new_status)
                device.last_changed = timezone.now()
                device.save(update_fields=["status", "power", "last_changed"])
                state_changes += 1
                logger.info(
                    "Device %s (%s) in %s -> %s (%.2f W)",
                    device.name, device.type, device.room,
                    device.status, float(device.power),
                )
                self._broadcast(device)

            if device.status == DeviceStatus.OFF:
                # Defensive: ensure OFF devices report 0 even if data drifted
                total_power_watts += 0.0
            else:
                total_power_watts += float(device.power)

        active_count = sum(1 for d in devices if d.status == DeviceStatus.ON)
        interval_kwh = (total_power_watts * TICK_SECONDS) / 3_600_000.0
        new_accumulated = self._record_energy(today, interval_kwh, accumulated_kwh)

        return TickReport(
            mode=mode,
            total_devices=len(devices),
            active_devices=active_count,
            state_changes=state_changes,
            total_power_watts=total_power_watts,
            interval_kwh=interval_kwh,
        ), new_accumulated

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _next_status(current: str, office: bool) -> str:
        """Decide the next ON/OFF state for one device using prob. table."""
        import random  # local import keeps service import-cheap

        if office:
            if current == DeviceStatus.OFF:
                return DeviceStatus.ON if random.random() < P_OFF_TO_ON_OFFICE else DeviceStatus.OFF
            return DeviceStatus.OFF if random.random() < P_ON_TO_OFF_OFFICE else DeviceStatus.ON
        # after hours
        if current == DeviceStatus.ON:
            return DeviceStatus.OFF if random.random() < P_ON_TO_OFF_AFTER else DeviceStatus.ON
        return DeviceStatus.ON if random.random() < P_OFF_TO_ON_AFTER else DeviceStatus.OFF

    def _broadcast(self, device: Device) -> None:
        """Send a device_update message to the Channels group, if available."""
        if not self.channel_layer:
            return
        try:
            from asgiref.sync import async_to_sync  # local import; channels optional

            payload = DeviceSerializer(device).data
            async_to_sync(self.channel_layer.group_send)(
                CHANNEL_GROUP,
                {"type": CHANNEL_EVENT_TYPE, "device": payload},
            )
        except Exception:  # pragma: no cover - broadcast is best-effort
            logger.exception("Failed to broadcast update for device %s", device.pk)

    @staticmethod
    def _record_energy(today, interval_kwh: float, accumulated: float) -> float:
        """Flush accumulated kWh into the EnergyUsage row when threshold met."""
        new_total = accumulated + interval_kwh
        if new_total < float(ENERGY_FLUSH_THRESHOLD_KWH):
            return new_total

        flush = (new_total // float(ENERGY_FLUSH_THRESHOLD_KWH)) * float(ENERGY_FLUSH_THRESHOLD_KWH)
        increment = Decimal(f"{flush:.2f}")
        try:
            with transaction.atomic():
                record, _ = EnergyUsage.objects.get_or_create(
                    date=today,
                    defaults={"energy_kwh": Decimal("0.00")},
                )
                EnergyUsage.objects.filter(pk=record.pk).update(
                    energy_kwh=F("energy_kwh") + increment,
                )
        except Exception:
            logger.exception("Failed to persist energy usage increment %s", increment)
            return new_total

        return new_total - flush


def broadcast_snapshot(devices: Iterable[Device], channel_layer=None) -> None:
    """Optional helper: broadcast the full device list snapshot."""
    if not channel_layer:
        return
    from asgiref.sync import async_to_sync

    payload = DeviceSerializer(devices, many=True).data
    async_to_sync(channel_layer.group_send)(
        CHANNEL_GROUP,
        {"type": "device_snapshot", "devices": payload},
    )