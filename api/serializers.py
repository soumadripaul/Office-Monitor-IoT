"""Serializers for aggregate / cross-app API endpoints.

These wrap the dataclasses returned by :mod:`power.services` so callers get
fully-typed, validated JSON payloads. The validators below intentionally live
in their own module so they can be reused by both views and any future
management commands.
"""

from __future__ import annotations

from datetime import date as _date

from rest_framework import serializers

from power.services import HistoricalUsage, PowerSnapshot


# ---------------------------------------------------------------------------
# Input (query-string / request-body) serializers
# ---------------------------------------------------------------------------


class PowerQuerySerializer(serializers.Serializer):
    """Validate query params for the live-power endpoint.

    Currently empty (the snapshot is computed with full office data), but
    kept as an extension point so future filters can be added without
    touching the view layer.
    """

    pass


class UsageQuerySerializer(serializers.Serializer):
    """Validate query params for the historical-usage endpoint."""

    days = serializers.IntegerField(required=False, default=7, min_value=1, max_value=365)
    end = serializers.DateField(required=False)

    def validate_end(self, value: _date):
        if value > _date.today():
            raise serializers.ValidationError("end cannot be in the future.")
        return value


class StatusQuerySerializer(serializers.Serializer):
    """Validate query params for the office status endpoint."""

    include_alerts = serializers.BooleanField(required=False, default=True)


# ---------------------------------------------------------------------------
# Output (response-body) serializers
# ---------------------------------------------------------------------------


class RoomPowerSerializer(serializers.Serializer):
    """Per-room power breakdown row."""

    room = serializers.CharField()
    total_watts = serializers.FloatField()
    devices_on = serializers.IntegerField()
    devices_off = serializers.IntegerField()
    total_devices = serializers.IntegerField()


class DeviceCountSerializer(serializers.Serializer):
    devices_on = serializers.IntegerField()
    devices_off = serializers.IntegerField()
    total_devices = serializers.IntegerField()


class PowerSnapshotSerializer(serializers.Serializer):
    """Snapshot of the office's instantaneous power profile."""

    generated_at = serializers.DateTimeField()
    total_watts = serializers.FloatField()
    device_counts = DeviceCountSerializer()
    room_breakdown = RoomPowerSerializer(many=True)
    today_kwh = serializers.FloatField()
    today_date = serializers.DateField()

    @classmethod
    def from_snapshot(cls, snap: PowerSnapshot) -> dict:
        return cls(snap.to_dict()).data


class HistoricalPointSerializer(serializers.Serializer):
    date = serializers.DateField()
    energy_kwh = serializers.FloatField()


class HistoricalUsageSerializer(serializers.Serializer):
    points = HistoricalPointSerializer(many=True)
    total_kwh = serializers.FloatField()
    average_kwh = serializers.FloatField()
    window_start = serializers.DateField(allow_null=True)
    window_end = serializers.DateField(allow_null=True)

    @classmethod
    def from_history(cls, history: HistoricalUsage) -> dict:
        return cls(history.to_dict()).data


class OfficeStatusSerializer(serializers.Serializer):
    """Top-level status payload combining power + alerts."""

    generated_at = serializers.DateTimeField()
    office_hours = serializers.BooleanField()
    total_watts = serializers.FloatField()
    devices_on = serializers.IntegerField()
    devices_off = serializers.IntegerField()
    total_devices = serializers.IntegerField()
    today_kwh = serializers.FloatField()
    active_alerts = serializers.IntegerField()
    alerts = serializers.ListField(child=serializers.DictField(), allow_empty=True)
