"""Tiny REST helpers powered by :class:`PowerService`.

These views wrap the service so external clients (curl, frontend SPA,
monitoring scripts) can also consume the same numbers without needing to
import Django models directly.
"""

from __future__ import annotations

from datetime import date

from django.http import HttpResponse, JsonResponse
from django.views.decorators.http import require_GET

from .services import PowerService


@require_GET
def snapshot(request):
    """Return the full live snapshot (current watts, per-room, counts, today)."""
    return JsonResponse(PowerService().snapshot().to_dict())


@require_GET
def today(request):
    """Return today's kWh value."""
    snap = PowerService().snapshot()
    return JsonResponse({"date": snap.today_date.isoformat(), "kwh": float(snap.today_kwh)})


@require_GET
def history(request):
    """Return historical usage for the requested window.

    Query params:
        days (int): window size, default 7, must be >= 1.
        end (str|YYYY-MM-DD): inclusive end-date, default = today.
    """
    try:
        days = int(request.GET.get("days", 7))
    except (TypeError, ValueError):
        return JsonResponse({"error": "days must be an integer"}, status=400)
    if days < 1:
        return JsonResponse({"error": "days must be >= 1"}, status=400)

    end_str = request.GET.get("end")
    end_date = None
    if end_str:
        try:
            end_date = date.fromisoformat(end_str)
        except ValueError:
            return JsonResponse({"error": "end must be YYYY-MM-DD"}, status=400)

    usage = PowerService().historical_usage(days=days, end_date=end_date)
    return JsonResponse(usage.to_dict())


@require_GET
def summary(request):
    """Return a plain-text summary suitable for messaging clients."""
    return HttpResponse(PowerService().render_text(), content_type="text/plain")