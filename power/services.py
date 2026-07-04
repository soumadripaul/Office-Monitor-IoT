"""Reusable service layer for power & energy aggregation.

Every public method is safe to call from:

* Django views (sync, request/response cycle)
* Management commands
* External integrations (e.g. a Discord bot)
* Asynchronous consumers (call from a sync wrapper)

The service never mutates state — it only reads. All numbers are returned
as plain Python ``Decimal`` / ``float`` / ``int`` types so callers do not
need ORM knowledge to render them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Dict, Iterable, List, Optional

from django.db.models import Count, Sum
from django.utils import timezone

from devices.choices import DeviceStatus
from devices.models import Device, EnergyUsage


# ---------------------------------------------------------------------------
# Result containers (plain dataclasses — no Django dependency)
# ---------------------------------------------------------------------------


@dataclass
class RoomPower:
    """Power summary for a single room."""

    room: str
    total_watts: Decimal = Decimal("0.00")
    devices_on: int = 0
    devices_off: int = 0

    @property
    def total_devices(self) -> int:
        return self.devices_on + self.devices_off

    def to_dict(self) -> Dict[str, object]:
        return {
            "room": self.room,
            "total_watts": float(self.total_watts),
            "devices_on": self.devices_on,
            "devices_off": self.devices_off,
            "total_devices": self.total_devices,
        }


@dataclass
class DeviceStateCount:
    """Aggregate ON/OFF counts across the office."""

    devices_on: int = 0
    devices_off: int = 0

    @property
    def total_devices(self) -> int:
        return self.devices_on + self.devices_off

    def to_dict(self) -> Dict[str, int]:
        return {
            "devices_on": self.devices_on,
            "devices_off": self.devices_off,
            "total_devices": self.total_devices,
        }


@dataclass
class PowerSnapshot:
    """Point-in-time view of the entire office power profile."""

    generated_at: datetime
    total_watts: Decimal
    device_counts: DeviceStateCount
    room_breakdown: List[RoomPower]
    today_kwh: Decimal
    today_date: date

    # -- Convenience aggregates ------------------------------------------------

    @property
    def rooms(self) -> List[str]:
        return [r.room for r in self.room_breakdown]

    @property
    def per_room_watts(self) -> Dict[str, float]:
        return {r.room: float(r.total_watts) for r in self.room_breakdown}

    def to_dict(self) -> Dict[str, object]:
        return {
            "generated_at": self.generated_at.isoformat(),
            "total_watts": float(self.total_watts),
            "device_counts": self.device_counts.to_dict(),
            "room_breakdown": [r.to_dict() for r in self.room_breakdown],
            "today_kwh": float(self.today_kwh),
            "today_date": self.today_date.isoformat(),
        }


@dataclass
class HistoricalPoint:
    """One day's worth of historical energy usage."""

    date: date
    energy_kwh: Decimal

    def to_dict(self) -> Dict[str, object]:
        return {
            "date": self.date.isoformat(),
            "energy_kwh": float(self.energy_kwh),
        }


@dataclass
class HistoricalUsage:
    """Bundle of historical usage records plus handy aggregates."""

    points: List[HistoricalPoint] = field(default_factory=list)
    total_kwh: Decimal = Decimal("0.00")
    average_kwh: Decimal = Decimal("0.00")
    window_start: Optional[date] = None
    window_end: Optional[date] = None

    def to_dict(self) -> Dict[str, object]:
        return {
            "points": [p.to_dict() for p in self.points],
            "total_kwh": float(self.total_kwh),
            "average_kwh": float(self.average_kwh),
            "window_start": self.window_start.isoformat() if self.window_start else None,
            "window_end": self.window_end.isoformat() if self.window_end else None,
        }


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------


class PowerService:
    """Stateless, reusable power & energy aggregation service.

    The class is intentionally lightweight — instantiation is cheap so callers
    can either keep a long-lived instance or build one per call::

        service = PowerService()
        snap = service.snapshot()
        snap.to_dict()  # JSON-ready dict

    All public methods are read-only and side-effect free.
    """

    # -- Current power --------------------------------------------------------

    def total_watts(self) -> Decimal:
        """Return the office-wide instantaneous draw in watts.

        Uses the persisted ``Device.power`` column (the simulator keeps this
        in sync with device type + status), so the answer reflects whatever
        the last tick of the simulator stored.
        """
        total = (
            Device.objects.filter(status=DeviceStatus.ON)
            .aggregate(total=Sum("power"))
            .get("total")
        )
        return self._as_watts(total)

    def per_room_watts(self) -> Dict[str, float]:
        """Return ``{room_name: watts}`` for every room that has devices."""
        rows = (
            Device.objects.filter(status=DeviceStatus.ON)
            .values("room")
            .annotate(total=Sum("power"))
            .order_by("room")
        )
        return {row["room"]: float(self._as_watts(row["total"])) for row in rows}

    def room_breakdown(self, rooms: Optional[Iterable[str]] = None) -> List[RoomPower]:
        """Return one :class:`RoomPower` per room.

        Args:
            rooms: Optional explicit room ordering. If omitted, the result
                follows ``RoomChoices`` order, falling back to any rooms that
                exist in the DB but are not in the enum.
        """
        devices = Device.objects.all()
        by_room: Dict[str, RoomPower] = {}

        for room in self._ordered_rooms(rooms):
            by_room[room] = RoomPower(room=room)

        for device in devices:
            bucket = by_room.setdefault(device.room, RoomPower(room=device.room))
            if device.status == DeviceStatus.ON:
                bucket.total_watts += Decimal(device.power)
                bucket.devices_on += 1
            else:
                bucket.devices_off += 1

        return list(by_room.values())

    def devices_on(self) -> int:
        """Number of devices currently in the ON state."""
        return Device.objects.filter(status=DeviceStatus.ON).count()

    def devices_off(self) -> int:
        """Number of devices currently in the OFF state."""
        return Device.objects.filter(status=DeviceStatus.OFF).count()

    def device_counts(self) -> DeviceStateCount:
        """Return ON/OFF/total counts aggregated in a single query."""
        rows = (
            Device.objects.values("status")
            .annotate(n=Count("id"))
        )
        on = off = 0
        for row in rows:
            if row["status"] == DeviceStatus.ON:
                on = row["n"]
            elif row["status"] == DeviceStatus.OFF:
                off = row["n"]
        return DeviceStateCount(devices_on=on, devices_off=off)

    # -- Energy ---------------------------------------------------------------

    def today_kwh(self, on_date: Optional[date] = None) -> Decimal:
        """Return kWh logged for the given day (defaults to today, local tz)."""
        target = on_date or timezone.localdate()
        record = EnergyUsage.objects.filter(date=target).first()
        return Decimal(record.energy_kwh) if record else Decimal("0.00")

    def historical_usage(
        self,
        days: int = 7,
        end_date: Optional[date] = None,
    ) -> HistoricalUsage:
        """Return the last ``days`` days of energy usage (inclusive end).

        Args:
            days: Window size, must be >= 1. Defaults to 7.
            end_date: Last day to include. Defaults to today.
        """
        if days < 1:
            raise ValueError("days must be >= 1")

        end = end_date or timezone.localdate()
        start = end - timedelta(days=days - 1)

        records = EnergyUsage.objects.filter(
            date__gte=start, date__lte=end
        ).order_by("date")

        by_date: Dict[date, Decimal] = {r.date: Decimal(r.energy_kwh) for r in records}

        points: List[HistoricalPoint] = []
        for offset in range(days):
            day = start + timedelta(days=offset)
            points.append(HistoricalPoint(date=day, energy_kwh=by_date.get(day, Decimal("0.00"))))

        total = sum((p.energy_kwh for p in points), Decimal("0.00"))
        average = (total / Decimal(days)) if points else Decimal("0.00")

        return HistoricalUsage(
            points=points,
            total_kwh=total,
            average_kwh=average,
            window_start=start,
            window_end=end,
        )

    # -- Composite helpers ----------------------------------------------------

    def snapshot(self, rooms: Optional[Iterable[str]] = None) -> PowerSnapshot:
        """Return a complete point-in-time :class:`PowerSnapshot`.

        This is the primary entry point for any UI (dashboard or Discord bot)
        that needs *all* of the live numbers in a single call.
        """
        breakdown = self.room_breakdown(rooms)
        total = sum((r.total_watts for r in breakdown), Decimal("0.00"))
        on_count = sum(r.devices_on for r in breakdown)
        off_count = sum(r.devices_off for r in breakdown)
        today = timezone.localdate()

        return PowerSnapshot(
            generated_at=timezone.now(),
            total_watts=total,
            device_counts=DeviceStateCount(devices_on=on_count, devices_off=off_count),
            room_breakdown=breakdown,
            today_kwh=self.today_kwh(today),
            today_date=today,
        )

    def render_text(self, snapshot: Optional[PowerSnapshot] = None) -> str:
        """Render a human-friendly multiline summary.

        Useful for the Discord bot (or anywhere else that needs a quick
        plain-text version of the live numbers).
        """
        snap = snapshot or self.snapshot()
        lines = [
            "Office Power Summary",
            f"Generated: {snap.generated_at:%Y-%m-%d %H:%M:%S %Z}",
            f"Total draw: {snap.total_watts:.2f} W",
            f"Devices ON: {snap.device_counts.devices_on} | "
            f"OFF: {snap.device_counts.devices_off} | "
            f"Total: {snap.device_counts.total_devices}",
            f"Today's energy: {snap.today_kwh:.2f} kWh",
            "Per-room:",
        ]
        for room in snap.room_breakdown:
            lines.append(
                f"  • {room.room}: {room.total_watts:.2f} W "
                f"({room.devices_on} ON / {room.devices_off} OFF)"
            )
        return "\n".join(lines)

    # -- Internal helpers -----------------------------------------------------

    @staticmethod
    def _as_watts(value) -> Decimal:
        """Coerce ORM aggregate results to ``Decimal`` with 2 dp."""
        if value is None:
            return Decimal("0.00")
        return Decimal(value).quantize(Decimal("0.01"))

    @staticmethod
    def _ordered_rooms(rooms: Optional[Iterable[str]]) -> List[str]:
        """Return room names in the canonical enum order, plus extras."""
        from devices.choices import RoomChoices

        ordered = list(RoomChoices.values)
        if rooms:
            for room in rooms:
                if room not in ordered:
                    ordered.append(room)
        return ordered