"""Management command: ``python manage.py simulate``.

Background loop that drives the device simulator every 5 seconds. The actual
decision/persistence/broadcast logic lives in :mod:`simulator.services` so it
can be reused from other entrypoints (tests, REST endpoints, bots).
"""

from __future__ import annotations

import signal
import time

from django.core.management.base import BaseCommand
from django.utils import timezone

from simulator.services import (
    SimulatorService,
    TICK_SECONDS,
    is_office_hours,
)


class Command(BaseCommand):
    """Run the Office Monitor device simulator as a foreground process."""

    help = "Background simulation of office device status, power and energy usage."

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._running = True
        self._accumulated_kwh = 0.0

    # ------------------------------------------------------------------ entrypoint

    def handle(self, *args, **options):
        # Graceful shutdown on Ctrl+C / SIGTERM (POSIX hosts)
        signal.signal(signal.SIGINT, self._shutdown)
        try:
            signal.signal(signal.SIGTERM, self._shutdown)
        except (AttributeError, ValueError):
            # SIGTERM not available on some platforms (e.g. native Windows)
            pass

        self.stdout.write(self.style.SUCCESS("Starting Office Monitor Device Simulator..."))
        self.stdout.write(f"Interval: {TICK_SECONDS} seconds. Press Ctrl+C to stop.")

        service = SimulatorService()

        while self._running:
            report = None
            try:
                report, self._accumulated_kwh = service.tick(self._accumulated_kwh)
                self._log_report(report)
            except Exception:
                self.stderr.write(self.style.ERROR("Tick failed (continuing):"))
                if report is not None:
                    self.stderr.write(self.style.ERROR("  " + repr(report)))

            # Sleep in 1s slices so SIGINT is responsive
            for _ in range(TICK_SECONDS):
                if not self._running:
                    break
                time.sleep(1)

        self.stdout.write(self.style.SUCCESS("\nSimulator stopped cleanly."))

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
            f"Load: {report.total_power_watts:.1f} W | "
            f"Changes: {report.state_changes} | "
            f"+{report.interval_kwh:.6f} kWh"
        )
        if is_office_hours() and report.active_devices == 0 and report.total_devices > 0:
            self.stdout.write(self.style.WARNING(
                "  Note: no devices active during office hours — "
                "transitions will roll in over the next few ticks."
            ))
