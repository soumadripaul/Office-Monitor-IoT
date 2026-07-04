"""REST API for the Office Monitor project.

Endpoint layout (mounted under ``/api/`` by :mod:`office_monitor.urls`):

* ``/api/devices/``        - CRUD over :class:`devices.models.Device`
* ``/api/rooms/``          - read-only room summary (devices per room, watts)
* ``/api/power/``          - live office power snapshot
* ``/api/usage/``          - historical kWh per day (query: ``days``, ``end``)
* ``/api/status/``         - combined office status (power + active alerts)
* ``/api/alerts/``         - CRUD over :class:`alerts.models.Alert`

The CRUD endpoints are DRF ``ModelViewSet`` instances; the aggregate
endpoints (``rooms``, ``power``, ``usage``, ``status``) are explicit
``APIView`` subclasses so the response payloads are fully typed by
dedicated serializers in :mod:`api.serializers`.
"""

from __future__ import annotations

from rest_framework import status, viewsets
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from alerts.models import Alert
from alerts.serializers import AlertSerializer
from devices.choices import RoomChoices
from devices.models import Device, EnergyUsage
from devices.serializers import DeviceSerializer, EnergyUsageSerializer
from power.services import PowerService
from simulator.services import is_office_hours

from .serializers import (
    HistoricalUsageSerializer,
    OfficeStatusSerializer,
    PowerQuerySerializer,
    PowerSnapshotSerializer,
    StatusQuerySerializer,
    UsageQuerySerializer,
)


# ---------------------------------------------------------------------------
# CRUD ViewSets (devices / alerts / energy-usage)
# ---------------------------------------------------------------------------


class DeviceViewSet(viewsets.ModelViewSet):
    """CRUD over :class:`devices.models.Device`.

    Filtering:
        * ``?room=<room name>``      - restrict to a single room
        * ``?status=ON|OFF``         - restrict to a single state
    """

    queryset = Device.objects.all().order_by("room", "name")
    serializer_class = DeviceSerializer
    permission_classes = [AllowAny]

    def get_queryset(self):
        qs = super().get_queryset()
        room = self.request.query_params.get("room")
        if room:
            qs = qs.filter(room=room)
        state = self.request.query_params.get("status")
        if state:
            qs = qs.filter(status=state)
        return qs


class AlertViewSet(viewsets.ModelViewSet):
    """CRUD over :class:`alerts.models.Alert`.

    Filtering:
        * ``?resolved=true|false`` - filter by resolution state
        * ``?room=<room name>``    - restrict to a single room
    """

    queryset = Alert.objects.all().order_by("-timestamp")
    serializer_class = AlertSerializer
    permission_classes = [AllowAny]

    def get_queryset(self):
        qs = super().get_queryset()
        resolved = self.request.query_params.get("resolved")
        if resolved is not None:
            qs = qs.filter(resolved=resolved.lower() == "true")
        room = self.request.query_params.get("room")
        if room:
            qs = qs.filter(room=room)
        return qs


class EnergyUsageViewSet(viewsets.ModelViewSet):
    """CRUD over :class:`devices.models.EnergyUsage`."""

    queryset = EnergyUsage.objects.all().order_by("-date")
    serializer_class = EnergyUsageSerializer
    permission_classes = [AllowAny]


# ---------------------------------------------------------------------------
# Aggregate APIViews
# ---------------------------------------------------------------------------


class RoomsAPIView(APIView):
    """``GET /api/rooms/`` - aggregated per-room summary.

    Returns one row per known room with:

    * total/ON/OFF device counts
    * total live draw (watts)
    * the canonical list of device names in that room
    * the underlying :class:`RoomChoices` value
    """

    permission_classes = [AllowAny]

    def get(self, request, *args, **kwargs):
        service = PowerService()
        breakdown = {r.room: r for r in service.room_breakdown()}

        # Build a stable row per known room, then add any extra rooms that
        # exist in the DB but are not part of the enum.
        rows = []
        for room_value, _label in RoomChoices.choices:
            bucket = breakdown.get(room_value)
            device_names = list(
                Device.objects.filter(room=room_value)
                .order_by("name")
                .values_list("name", flat=True)
            )
            rows.append(
                {
                    "room": room_value,
                    "total_devices": len(device_names),
                    "devices_on": bucket.devices_on if bucket else 0,
                    "devices_off": bucket.devices_off if bucket else len(device_names),
                    "total_watts": float(bucket.total_watts) if bucket else 0.0,
                    "devices": device_names,
                }
            )

        # Rooms that exist in DB but aren't in RoomChoices.
        known = {value for value, _ in RoomChoices.choices}
        extra_rooms = (
            Device.objects.exclude(room__in=known)
            .values_list("room", flat=True)
            .distinct()
        )
        for room in extra_rooms:
            bucket = breakdown.get(room)
            device_names = list(
                Device.objects.filter(room=room)
                .order_by("name")
                .values_list("name", flat=True)
            )
            rows.append(
                {
                    "room": room,
                    "total_devices": len(device_names),
                    "devices_on": bucket.devices_on if bucket else 0,
                    "devices_off": bucket.devices_off if bucket else len(device_names),
                    "total_watts": float(bucket.total_watts) if bucket else 0.0,
                    "devices": device_names,
                }
            )

        return Response({"count": len(rows), "rooms": rows}, status=status.HTTP_200_OK)


class PowerAPIView(APIView):
    """``GET /api/power/`` - live office power snapshot.

    Backed by :class:`power.services.PowerService`. The serializer validates
    the query string (currently empty) so future filters can be added
    without breaking the public contract.
    """

    permission_classes = [AllowAny]

    def get(self, request, *args, **kwargs):
        # Validate query params; raise 400 on bad input.
        PowerQuerySerializer(data=request.query_params).is_valid(raise_exception=True)

        snap = PowerService().snapshot()
        return Response(PowerSnapshotSerializer.from_snapshot(snap), status=status.HTTP_200_OK)


class UsageAPIView(APIView):
    """``GET /api/usage/`` - historical energy usage.

    Query parameters:
        * ``days`` (int, default ``7``, range ``1..365``)
        * ``end``  (date ``YYYY-MM-DD``, default = today, not in the future)
    """

    permission_classes = [AllowAny]

    def get(self, request, *args, **kwargs):
        params = UsageQuerySerializer(data=request.query_params)
        params.is_valid(raise_exception=True)
        cleaned = params.validated_data

        history = PowerService().historical_usage(
            days=cleaned["days"], end_date=cleaned.get("end")
        )
        return Response(
            HistoricalUsageSerializer.from_history(history), status=status.HTTP_200_OK
        )


class StatusAPIView(APIView):
    """``GET /api/status/`` - combined office status (power + alerts).

    Query parameters:
        * ``include_alerts`` (bool, default ``true``)

    Always includes:
        * generated_at (server-local timestamp)
        * office_hours (bool - inside the 09:00-17:00 window)
        * live power totals
        * today's kWh
        * active-alert count

    When ``include_alerts=true``, the full list of unresolved
    :class:`AlertSerializer` payloads is also included.
    """

    permission_classes = [AllowAny]

    def get(self, request, *args, **kwargs):
        params = StatusQuerySerializer(data=request.query_params)
        params.is_valid(raise_exception=True)
        include_alerts = params.validated_data["include_alerts"]

        snap = PowerService().snapshot()
        active_qs = Alert.objects.filter(resolved=False).order_by("-timestamp")
        active_alerts = list(active_qs)

        payload = {
            "generated_at": snap.generated_at,
            "office_hours": is_office_hours(),
            "total_watts": float(snap.total_watts),
            "devices_on": snap.device_counts.devices_on,
            "devices_off": snap.device_counts.devices_off,
            "total_devices": snap.device_counts.total_devices,
            "today_kwh": float(snap.today_kwh),
            "active_alerts": len(active_alerts),
            "alerts": (
                AlertSerializer(active_alerts, many=True).data
                if include_alerts
                else []
            ),
        }

        # Validate the assembled payload before returning it so schema drift
        # surfaces as a request-time error instead of leaking bad JSON.
        validated = OfficeStatusSerializer(data=payload)
        validated.is_valid(raise_exception=True)
        return Response(validated.data, status=status.HTTP_200_OK)
