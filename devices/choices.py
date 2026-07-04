import re

from django.db import models

class RoomChoices(models.TextChoices):
    DRAWING_ROOM = 'Drawing Room', 'Drawing Room'
    WORK_ROOM_1 = 'Work Room 1', 'Work Room 1'
    WORK_ROOM_2 = 'Work Room 2', 'Work Room 2'

class DeviceType(models.TextChoices):
    FAN = 'Fan', 'Fan'
    LIGHT = 'Light', 'Light'

class DeviceStatus(models.TextChoices):
    ON = 'ON', 'ON'
    OFF = 'OFF', 'OFF'


_FLOORPLAN_POSITIONS = {
    DeviceType.FAN: {1: "center-left", 2: "center-right"},
    DeviceType.LIGHT: {1: "back-left", 2: "back-center", 3: "back-right"},
}


def floorplan_position_for_device(room: str, device_type: str, name: str) -> str | None:
    """Return the canonical floor-plan slot for a seeded device.

    The dashboard SVG expects a stable room/type/index contract. We infer the
    slot from the seeded device naming pattern (e.g. ``Drawing Room Fan 1``).
    Unknown names return ``None`` so ad-hoc devices still render via the
    fallback room/type ordering in the frontend.
    """
    if not room or not device_type or not name:
        return None

    pattern = rf"^{re.escape(room)}\s+{re.escape(device_type)}\s+(\d+)$"
    match = re.match(pattern, name.strip())
    if not match:
        return None

    index = int(match.group(1))
    return _FLOORPLAN_POSITIONS.get(device_type, {}).get(index)
