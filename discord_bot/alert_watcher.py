"""Background alert watcher for the Discord bot.

Subscribes to the backend by polling ``GET /api/alerts/`` on a fixed
interval and posting any *new* alerts to a configured Discord channel.

Design notes
------------

* **Two-layer deduplication.** A persistent watermark (highest ``Alert.id``
  we have already announced, stored in :data:`config.ALERT_SINCE_ID_FILE`)
  survives restarts; an in-memory ``(slug, room) -> last_posted_at`` map
  enforces a short cooldown so the same rule firing twice within a few
  minutes does not produce a wall of identical messages.
* **REST-only.** The bot never touches the Django database — it only uses
  :meth:`OfficeAPIClient.get_alerts`, exactly like the user-facing
  commands.
* **Independent task.** The watcher is a single ``asyncio.Task`` started
  from :meth:`OfficeMonitorBot.setup_hook` and cancelled on close, so it
  shares the bot's event loop and shuts down cleanly.
* **Best-effort delivery.** Network errors, missing channels and Discord
  rate limits are logged and swallowed — the watcher keeps running.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path
from typing import Optional

import discord
from discord.ext import commands

from . import config
from .api_client import APIConnectionError, APIError, APITimeout, OfficeAPIClient
from .formatting import format_alert_for_discord


logger = logging.getLogger("office_monitor.bot.watcher")


# Severity rank used for the configurable ``ALERT_MIN_SEVERITY`` gate.
_SEVERITY_RANK = {"info": 0, "warning": 1, "critical": 2}


def _severity_ok(value: str) -> bool:
    """Return True if ``value`` meets the configured minimum severity."""
    actual = _SEVERITY_RANK.get(str(value).strip().lower(), 1)
    minimum = _SEVERITY_RANK.get(config.ALERT_MIN_SEVERITY, 1)
    return actual >= minimum


class AlertWatcher:
    """Polls the REST API for new alerts and posts them to Discord.

    Parameters
    ----------
    bot:
        The running :class:`commands.Bot` instance. We resolve channels via
        ``bot.get_channel`` and post via the bot's HTTP layer.
    api:
        An optional pre-built :class:`OfficeAPIClient`. When ``None`` we
        construct one ourselves and manage its lifecycle.
    """

    def __init__(
        self,
        bot: commands.Bot,
        api: Optional[OfficeAPIClient] = None,
    ) -> None:
        self.bot = bot
        self.api = api or OfficeAPIClient()
        self._owns_api = api is None
        self._task: Optional[asyncio.Task[None]] = None
        self._stop = asyncio.Event()
        # ``(slug, room)`` -> monotonic seconds of last successful post.
        self._cooldowns: dict[tuple[str, str], float] = {}

    # ------------------------------------------------------------------ lifecycle

    async def start(self) -> None:
        """Start the background polling task (idempotent)."""
        if self._task is not None and not self._task.done():
            return
        if self._owns_api:
            await self.api.start()
        self._stop.clear()
        self._task = asyncio.create_task(self._run(), name="office-monitor-alert-watcher")
        logger.info(
            "Alert watcher started (poll=%ss, dedupe=%smin, channel=%s)",
            config.ALERT_POLL_SECONDS,
            config.ALERT_DEDUPE_MINUTES,
            config.ALERT_CHANNEL_ID,
        )

    async def stop(self) -> None:
        """Signal the loop to exit and wait for the task to drain."""
        self._stop.set()
        task = self._task
        if task is not None:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            self._task = None
        if self._owns_api:
            await self.api.aclose()
        logger.info("Alert watcher stopped.")

    # ------------------------------------------------------------------ watermark I/O

    def _read_watermark(self) -> int:
        """Return the highest ``Alert.id`` we've already posted.

        Returns ``0`` when the file is missing or unreadable so the first
        run starts at the most recent alert (no historical replay).
        """
        path = Path(config.ALERT_SINCE_ID_FILE)
        try:
            raw = path.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            return 0
        except OSError as exc:
            logger.warning("Could not read watermark file %s: %s", path, exc)
            return 0
        try:
            return int(raw)
        except ValueError:
            logger.warning("Watermark file %s contained %r; resetting to 0", path, raw)
            return 0

    def _write_watermark(self, value: int) -> None:
        """Persist the watermark atomically (best-effort)."""
        path = Path(config.ALERT_SINCE_ID_FILE)
        try:
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_text(str(int(value)), encoding="utf-8")
            os.replace(tmp, path)
        except OSError as exc:
            logger.warning("Could not write watermark file %s: %s", path, exc)

    # ------------------------------------------------------------------ helpers

    def _cooldown_active(self, slug: str, room: str) -> bool:
        """Return True if ``(slug, room)`` was posted within the cooldown."""
        if not slug:
            return False
        key = (slug.lower(), room.lower())
        last = self._cooldowns.get(key)
        if last is None:
            return False
        return (time.monotonic() - last) < (config.ALERT_DEDUPE_MINUTES * 60.0)

    def _stamp_cooldown(self, slug: str, room: str) -> None:
        if not slug:
            return
        self._cooldowns[(slug.lower(), room.lower())] = time.monotonic()

    async def _resolve_channel(self) -> Optional[discord.abc.Messageable]:
        """Find the configured channel, logging clearly when it's missing."""
        if not config.ALERT_CHANNEL_ID:
            logger.warning(
                "ALERT_CHANNEL_ID is not set — alert watcher will run in "
                "log-only mode. Set ALERT_CHANNEL_ID to a numeric channel "
                "snowflake to enable Discord posting."
            )
            return None
        channel = self.bot.get_channel(config.ALERT_CHANNEL_ID)
        if channel is None:
            # ``get_channel`` returns ``None`` when not in cache — try fetch
            # so the bot works even right after startup.
            try:
                channel = await self.bot.fetch_channel(config.ALERT_CHANNEL_ID)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException) as exc:
                logger.error(
                    "Cannot access alert channel %s: %s",
                    config.ALERT_CHANNEL_ID, exc,
                )
                return None
        if not isinstance(channel, discord.abc.Messageable):  # pragma: no cover - defensive
            logger.error(
                "Configured alert channel %s is not messageable (%r).",
                config.ALERT_CHANNEL_ID, channel,
            )
            return None
        return channel

    async def _post(self, channel: discord.abc.Messageable, title: str, body: str) -> None:
        """Send one alert to Discord, swallowing transient errors."""
        try:
            # Discord limits embed descriptions to 4096 chars; the bot's
            # bodies are tiny so a plain message keeps things simple.
            await channel.send(f"**{title}**\n{body}")
        except discord.HTTPException as exc:
            logger.warning("Failed to post alert to Discord: %s", exc)
        except Exception as exc:  # noqa: BLE001 - last line of defence
            logger.exception("Unexpected error posting alert: %s", exc)

    # ------------------------------------------------------------------ main loop

    async def _run(self) -> None:
        """Poll loop. Runs until :meth:`stop` is called."""
        # Tiny delay so the bot's HTTP session is fully ready before we start.
        try:
            await asyncio.sleep(2.0)
        except asyncio.CancelledError:
            return

        while not self._stop.is_set():
            try:
                await self._tick()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - never let the loop die
                logger.exception("Alert watcher tick failed: %s", exc)

            # Sleep in short slices so ``stop()`` is responsive.
            sleep_for = max(1, int(config.ALERT_POLL_SECONDS))
            for _ in range(sleep_for):
                if self._stop.is_set():
                    break
                try:
                    await asyncio.sleep(1.0)
                except asyncio.CancelledError:
                    return

    async def _tick(self) -> None:
        """Single poll: fetch new alerts, dedupe, post, persist watermark."""
        watermark = self._read_watermark()
        try:
            alerts = await self.api.get_alerts(resolved=False, since_id=watermark)
        except (APITimeout, APIConnectionError) as exc:
            logger.warning("Alert poll skipped (%s)", exc)
            return
        except APIError as exc:
            logger.warning("Alert poll failed: %s", exc)
            return

        if not alerts:
            return

        channel = await self._resolve_channel()
        # If we can't post we still want to bump the watermark so a missing
        # channel doesn't cause every historical alert to be re-tried.
        if not config.ALERT_AUTO_POST:
            channel = None
        if channel is None and config.ALERT_AUTO_POST:
            logger.debug("No channel resolved; running in log-only mode for this tick.")

        new_high = watermark
        posted = 0
        skipped_cooldown = 0
        skipped_severity = 0

        # Alerts come newest-first; iterate oldest-first so chat order matches
        # the order they fired on the backend.
        for alert in reversed(alerts):
            try:
                alert_id = int(alert.get("id", 0))
            except (TypeError, ValueError):
                continue
            new_high = max(new_high, alert_id)

            severity = str(alert.get("severity", "warning")).lower()
            if not _severity_ok(severity):
                skipped_severity += 1
                continue

            title, body, slug = format_alert_for_discord(alert)
            room = str(alert.get("room", ""))

            if self._cooldown_active(slug, room):
                skipped_cooldown += 1
                logger.debug(
                    "Suppressing duplicate alert id=%s slug=%s room=%s",
                    alert_id, slug, room,
                )
                continue

            if channel is not None:
                await self._post(channel, title, body)
                posted += 1
            else:
                logger.info(
                    "[alert-watch log-only] %s — %s (id=%s, slug=%s)",
                    title, body, alert_id, slug or "-",
                )
                posted += 1  # counted as "handled" so the watermark advances

            self._stamp_cooldown(slug, room)

        if new_high > watermark:
            self._write_watermark(new_high)

        if posted or skipped_cooldown or skipped_severity:
            logger.info(
                "Alert tick: posted=%s cooldown_skipped=%s severity_skipped=%s "
                "watermark=%s -> %s",
                posted, skipped_cooldown, skipped_severity, watermark, new_high,
            )


__all__ = ["AlertWatcher"]