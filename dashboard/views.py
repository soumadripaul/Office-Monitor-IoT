"""Views for the dashboard SPA.

The dashboard is a single page that opens a ``/ws/dashboard/`` Channels
socket and renders the bootstrap payload returned by the consumer. The
view here prepares the *server-side* bootstrap used to render the
initial HTML and seeds it with the data needed before the WebSocket
connect round-trip completes.
"""

from __future__ import annotations

from django.shortcuts import render

from alerts.models import Alert
from devices.models import Device
from power.services import PowerService


def dashboard_index(request):
    """Render the live dashboard using the shared services.

    The template receives the *bootstrap* snapshot + history plus the
    WebSocket URL so the client can open a single ``/ws/dashboard/``
    socket and receive subsequent updates without polling.
    """
    power = PowerService()
    snapshot = power.snapshot()
    history = power.historical_usage(days=7)

    devices = list(
        Device.objects.all().order_by("room", "name").values(
            "id", "name", "room", "type", "status", "power", "last_changed"
        )
    )

    # Active + recent alerts (most recent 50, newest first)
    alerts = list(
        Alert.objects.all().order_by("-timestamp")[:50].values(
            "id", "room", "message", "timestamp", "resolved", "severity"
        )
    )

    context = {
        "snapshot": snapshot,
        "history": history,
        "snapshot_dict": snapshot.to_dict(),
        "history_dict": history.to_dict(),
        "devices": devices,
        "alerts": alerts,
        # Schema-less ws:// (or wss:// on HTTPS) host works for both
        # localhost dev and reverse-prod deployments.
        "ws_scheme": "wss" if request.is_secure() else "ws",
        "ws_host": request.get_host(),
    }
    return render(request, "dashboard/index.html", context)
