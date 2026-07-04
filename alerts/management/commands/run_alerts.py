"""Management command: ``python manage.py run_alerts``.

Continuously runs :class:`alerts.services.AlertService` every
:data:`alerts.services.ALERT_TICK_SECONDS` seconds. Mirrors the pattern
used by ``simulate.py`` so the alert engine is a standalone, killable
foreground process.

Usage
-----

::

    python manage.py run_alerts
"""

from __future__ import annotations

import signal
import time

from channels.layers import get_channel_layer
from django.core.management.base import BaseCommand
from django.utils import timezone

from alerts.services import AlertService, ALERT_TICK_SECONDS


class Command(BaseCommand):
    """Run the Office Monitor alert engine as a foreground process."""

    help = "Continuously evaluates alert rules and broadcasts new alerts."

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._running = True

    # ------------------------------------------------------------------ entrypoint

    def handle(self, *args, **options):
        signal.signal(signal.SIGINT, self._shutdown)
        try:
            signal.signal(signal.SIGTERM, self._shutdown)
        except (AttributeError, ValueError):
            # SIGTERM not available on some platforms (e.g. native Windows)
            pass

        self.stdout.write(self.style.SUCCESS("Starting Office Monitor Alert Engine..."))
        self.stdout.write(f"Interval: {ALERT_TICK_SECONDS} seconds. Press Ctrl+C to stop.")

        service = AlertService(channel_layer=get_channel_layer())

        while self._running:
            try:
                report = service.tick()
                self._log_report(report)
            except Exception as exc:  # pragma: no cover - defensive
                self.stderr.write(self.style.ERROR(f"Tick failed (continuing): {exc!r}"))

            # Sleep in 1s slices so SIGINT is responsive
            for _ in range(ALERT_TICK_SECONDS):
                if not self._running:
                    break
                time.sleep(1)

        self.stdout.write(self.style.SUCCESS("\nAlert engine stopped cleanly."))

    # ------------------------------------------------------------------ helpers

    def _shutdown(self, signum, _frame):
        self.stdout.write(self.style.WARNING(
            f"\nReceived signal {signum}. Shutting down gracefully..."
        ))
        self._running = False

    def _log_report(self, report) -> None:
        now = timezone.localtime().strftime("%Y-%m-%d %H:%M:%S")
        self.stdout.write(
            f"[{now}] Mode: {report.mode} | "
            f"Active: {report.active_devices}/{report.total_devices} | "
            f"New alerts: {report.new_alerts}"
        )
        for alert in report.alerts:
            self.stdout.write(self.style.WARNING(f"  -> [{alert.room}] {alert.message}"))