from django.db import models
from devices.choices import RoomChoices


class Alert(models.Model):
    """A live alert raised by the engine when a rule fires."""

    class Severity(models.TextChoices):
        """Severity buckets surfaced to the dashboard.

        Ordering goes from least to most urgent and is used as the default
        sort key inside the live alerts panel.
        """

        INFO = "info", "Info"
        WARNING = "warning", "Warning"
        CRITICAL = "critical", "Critical"

    room = models.CharField(
        max_length=50,
        choices=RoomChoices.choices
    )
    message = models.TextField()
    timestamp = models.DateTimeField(auto_now_add=True)
    resolved = models.BooleanField(default=False)
    severity = models.CharField(
        max_length=16,
        choices=Severity.choices,
        default=Severity.WARNING,
    )

    class Meta:
        ordering = ["-timestamp"]

    def __str__(self):
        status_str = "Resolved" if self.resolved else "Active"
        return f"[{status_str}] {self.room}: {self.message[:30]}"

    # ------------------------------------------------------------------
    # Severity helpers
    # ------------------------------------------------------------------
    @staticmethod
    def severity_from_message(message: str) -> str:
        """Map a raw alert message slug to a :class:`Severity` value.

        The alert engine prefixes messages with a stable slug in square
        brackets (see ``alerts.services.MSG_AFTER_HOURS`` /
        ``MSG_ROOM_ALL_ON``). New rules should register their slug here so
        the dashboard can colour the row without each call site having to
        pass an explicit severity.
        """
        if not message:
            return Alert.Severity.WARNING
        slug = message.strip().lower()
        if slug.startswith("[after_hours]"):
            # After-hours reminders are advisory but time-sensitive.
            return Alert.Severity.WARNING
        if slug.startswith("[room_all_on]"):
            # A room left ON for > 2h is a real energy waste issue.
            return Alert.Severity.CRITICAL
        if slug.startswith("[info]"):
            return Alert.Severity.INFO
        return Alert.Severity.WARNING
