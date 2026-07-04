from rest_framework import serializers

from devices.choices import RoomChoices

from .models import Alert


class AlertSerializer(serializers.ModelSerializer):
    """Serializer for :class:`Alert` with explicit field-level validation."""

    room = serializers.ChoiceField(choices=RoomChoices.choices)
    message = serializers.CharField(
        min_length=3, max_length=2000, allow_blank=False, trim_whitespace=True
    )
    severity = serializers.ChoiceField(
        choices=Alert.Severity.choices,
        required=False,
    )

    class Meta:
        model = Alert
        fields = ['id', 'room', 'message', 'timestamp', 'resolved', 'severity']
        read_only_fields = ['id', 'timestamp']

    def validate_message(self, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("Alert message cannot be empty.")
        return cleaned

    def validate(self, attrs):
        """Auto-derive severity from the message slug when not supplied.

        Lets callers (e.g. the alert engine or a REST POST) omit
        ``severity`` and still get a sensible default based on the message
        prefix (see :meth:`Alert.severity_from_message`).
        """
        if not attrs.get('severity'):
            attrs['severity'] = Alert.severity_from_message(attrs.get('message', ''))
        return attrs
