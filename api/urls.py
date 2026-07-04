"""URL routing for the ``/api/`` mount.

Routes:

* ``/api/devices/``        - :class:`DeviceViewSet` (ModelViewSet)
* ``/api/alerts/``         - :class:`AlertViewSet` (ModelViewSet)
* ``/api/energy-usage/``   - :class:`EnergyUsageViewSet` (ModelViewSet)
* ``/api/rooms/``          - :class:`RoomsAPIView` (APIView)
* ``/api/power/``          - :class:`PowerAPIView` (APIView)
* ``/api/usage/``          - :class:`UsageAPIView` (APIView)
* ``/api/status/``         - :class:`StatusAPIView` (APIView)
"""

from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    AlertViewSet,
    DeviceViewSet,
    EnergyUsageViewSet,
    PowerAPIView,
    RoomsAPIView,
    StatusAPIView,
    UsageAPIView,
)


app_name = "api"

router = DefaultRouter()
router.register(r"devices", DeviceViewSet, basename="device")
router.register(r"alerts", AlertViewSet, basename="alert")
router.register(r"energy-usage", EnergyUsageViewSet, basename="energy-usage")

urlpatterns = [
    # Aggregate read-only endpoints (declared first so they win over the
    # router in case of any future overlap).
    path("rooms/", RoomsAPIView.as_view(), name="rooms"),
    path("power/", PowerAPIView.as_view(), name="power"),
    path("usage/", UsageAPIView.as_view(), name="usage"),
    path("status/", StatusAPIView.as_view(), name="status"),

    # CRUD endpoints from the router.
    path("", include(router.urls)),
]
