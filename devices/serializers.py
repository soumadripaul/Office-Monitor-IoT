from decimal import Decimal

from rest_framework import serializers

from .choices import DeviceStatus, DeviceType, RoomChoices, floorplan_position_for_device
from .models import Device, EnergyUsage


class DeviceSerializer(serializers.ModelSerializer):
    """Serializer for :class:`Device` with explicit field-level validation."""

    name = serializers.CharField(max_length=100, allow_blank=False, trim_whitespace=True)
    room = serializers.ChoiceField(choices=RoomChoices.choices)
    type = serializers.ChoiceField(choices=DeviceType.choices)
    status = serializers.ChoiceField(choices=DeviceStatus.choices)
    power = serializers.DecimalField(
        max_digits=6, decimal_places=2, min_value=Decimal("0.00"),
    )
    position = serializers.SerializerMethodField()

    class Meta:
        model = Device
        fields = ['id', 'name', 'room', 'type', 'status', 'power', 'position', 'last_changed']
        read_only_fields = ['id', 'position', 'last_changed']

    def get_position(self, obj) -> str | None:
        return floorplan_position_for_device(obj.room, obj.type, obj.name)

    def validate_name(self, value: str) -> str:
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Device name cannot be empty.")
        return value

    def validate(self, attrs):
        # Business rule: ON devices must declare a positive power draw,
        # OFF devices must always report 0 W.
        status = attrs.get("status", getattr(self.instance, "status", None))
        power = attrs.get("power", getattr(self.instance, "power", None))
        if power is not None and status == DeviceStatus.OFF and Decimal(power) != Decimal("0.00"):
            raise serializers.ValidationError(
                {"power": "Power must be 0.00 when the device is OFF."}
            )
        if power is not None and status == DeviceStatus.ON and Decimal(power) <= Decimal("0.00"):
            raise serializers.ValidationError(
                {"power": "Power must be greater than 0.00 when the device is ON."}
            )
        return attrs


class EnergyUsageSerializer(serializers.ModelSerializer):
    """Serializer for :class:`EnergyUsage` daily aggregate rows."""

    energy_kwh = serializers.DecimalField(
        max_digits=8, decimal_places=2, min_value=Decimal("0.00"),
    )

    class Meta:
        model = EnergyUsage
        fields = ['id', 'date', 'energy_kwh']
        read_only_fields = ['id']

    def validate_date(self, value):
        from datetime import date as _date
        if value > _date.today():
            raise serializers.ValidationError("date cannot be in the future.")
        return value
