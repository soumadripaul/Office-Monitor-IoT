from django.db import models
from .choices import RoomChoices, DeviceType, DeviceStatus
from .validators import validate_non_negative

class Device(models.Model):
    name = models.CharField(max_length=100)
    room = models.CharField(
        max_length=50,
        choices=RoomChoices.choices,
        default=RoomChoices.DRAWING_ROOM
    )
    type = models.CharField(
        max_length=20,
        choices=DeviceType.choices,
        default=DeviceType.LIGHT
    )
    status = models.CharField(
        max_length=10,
        choices=DeviceStatus.choices,
        default=DeviceStatus.OFF
    )
    power = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        validators=[validate_non_negative],
        default=0.00
    )
    last_changed = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['room', 'name']

    def __str__(self):
        return f"{self.name} ({self.room})"

class EnergyUsage(models.Model):
    date = models.DateField(unique=True)
    energy_kwh = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        validators=[validate_non_negative],
        default=0.00
    )

    class Meta:
        ordering = ['-date']

    def __str__(self):
        return f"{self.date}: {self.energy_kwh} kWh"
