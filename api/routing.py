"""WebSocket route table for the ``/ws/`` URL space.

Endpoints:

* ``ws/devices/``    - per-device mutations              (DeviceConsumer)
* ``ws/alerts/``     - alert create / resolve            (AlertConsumer)
* ``ws/power/``      - office-wide power snapshot        (PowerConsumer)
* ``ws/dashboard/``  - unified stream powering the UI    (DashboardConsumer)

Mounted by :mod:`office_monitor.asgi`.
"""

from django.urls import re_path

from . import consumers

websocket_urlpatterns = [
    re_path(r"^ws/devices/$",    consumers.DeviceConsumer.as_asgi()),
    re_path(r"^ws/alerts/$",     consumers.AlertConsumer.as_asgi()),
    re_path(r"^ws/power/$",      consumers.PowerConsumer.as_asgi()),
    re_path(r"^ws/dashboard/$",  consumers.DashboardConsumer.as_asgi()),
]
