"""Async REST client for the Office Monitor REST API.

The bot uses this client exclusively — it **never** opens the SQLite database
nor imports any Django ORM models. Every command in :mod:`discord_bot.bot`
calls one of the methods on :class:`OfficeAPIClient`.

Network behaviour:

* One shared :class:`httpx.AsyncClient` is reused across the lifetime of the
  bot (``async with`` entry point).
* All public methods raise :class:`APIError` (or a subclass) on failure so
  command handlers can render a single, friendly error message.
* Optional verbose logging is gated by ``LOG_API_RESPONSES``.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

import httpx

from . import config


logger = logging.getLogger("office_monitor.bot.api")


# --------------------------------------------------------------------------- #
# Errors
# --------------------------------------------------------------------------- #


class APIError(Exception):
    """Base exception raised by :class:`OfficeAPIClient`."""

    def __init__(self, message: str, *, status_code: Optional[int] = None,
                 payload: Any = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload


class APITimeout(APIError):
    """The REST API did not respond within the configured timeout."""


class APIHTTPError(APIError):
    """The REST API returned a 4xx/5xx status code."""


class APIConnectionError(APIError):
    """The bot could not reach the REST API at all (DNS, refused, offline)."""


# --------------------------------------------------------------------------- #
# Client
# --------------------------------------------------------------------------- #


class OfficeAPIClient:
    """Thin async wrapper around the Office Monitor REST API.

    All public methods return plain ``dict`` / ``list`` values coming
    straight from the JSON response body. They raise :class:`APIError` on
    any failure so callers can render a single, consistent error message
    in Discord.
    """

    def __init__(
        self,
        base_url: Optional[str] = None,
        *,
        timeout: Optional[float] = None,
        client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        self.base_url = (base_url or config.API_BASE_URL).rstrip("/")
        self.timeout = timeout if timeout is not None else config.API_TIMEOUT_SECONDS
        self._client = client  # may be None; lazily created or set by ``start()``

    # --- lifecycle ---------------------------------------------------------

    async def start(self) -> None:
        """Create the underlying :class:`httpx.AsyncClient` if needed."""
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=self.timeout,
                headers={"Accept": "application/json"},
            )

    async def aclose(self) -> None:
        """Close the underlying HTTP client (idempotent)."""
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def __aenter__(self) -> "OfficeAPIClient":
        await self.start()
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.aclose()

    # --- core helper -------------------------------------------------------

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            raise RuntimeError(
                "OfficeAPIClient has not been started; "
                "call `await client.start()` or use it as an async context manager."
            )
        return self._client

    async def _get_json(self, path: str, **params: Any) -> Any:
        """Perform a GET and return the parsed JSON body.

        Raises:
            APITimeout: request did not finish in time.
            APIConnectionError: network-level failure (refused, DNS, ...).
            APIHTTPError: API returned 4xx/5xx.
            APIError: anything else unexpected.
        """
        logger.debug("GET %s params=%s", path, params)
        try:
            response = await self.client.get(path, params=params)
        except httpx.TimeoutException as exc:
            logger.warning("Timeout contacting %s%s: %s", self.base_url, path, exc)
            raise APITimeout(
                f"The office monitor API timed out after {self.timeout:.0f}s."
            ) from exc
        except httpx.RequestError as exc:
            logger.warning("Connection error contacting %s%s: %s",
                           self.base_url, path, exc)
            raise APIConnectionError(
                "I couldn't reach the office monitor API. Is the server running?"
            ) from exc

        if config.LOG_API_RESPONSES:
            logger.info("API response %s %s -> %s",
                        path, response.status_code, response.text[:500])

        if response.status_code >= 400:
            # The API returns JSON-shaped error bodies; fall back to text.
            try:
                payload: Any = response.json()
            except ValueError:
                payload = response.text
            raise APIHTTPError(
                f"Office monitor API returned HTTP {response.status_code}.",
                status_code=response.status_code,
                payload=payload,
            )

        try:
            return response.json()
        except ValueError as exc:
            raise APIError(
                "The office monitor API returned a non-JSON body.",
                status_code=response.status_code,
            ) from exc

    # --- high-level endpoints ---------------------------------------------

    async def get_status(self) -> dict:
        """Combined power + alerts snapshot from ``GET /api/status/``."""
        return await self._get_json("/api/status/")

    async def get_power(self) -> dict:
        """Live power profile from ``GET /api/power/``."""
        return await self._get_json("/api/power/")

    async def get_rooms(self) -> dict:
        """Per-room summary from ``GET /api/rooms/``."""
        return await self._get_json("/api/rooms/")

    async def get_usage(self, days: int = 7) -> dict:
        """Historical energy usage from ``GET /api/usage/?days=<n>``."""
        return await self._get_json("/api/usage/", days=days)

    async def get_room(self, room_name: str) -> Optional[dict]:
        """Return the per-room row for ``room_name``, or ``None`` if missing.

        The :mod:`rooms` endpoint returns one entry per known room; this
        method does a case-insensitive match so callers don't have to worry
        about exact capitalisation.
        """
        rooms = await self.get_rooms()
        target = room_name.strip().lower()
        for entry in rooms.get("rooms", []):
            value = str(entry.get("room", "")).strip().lower()
            if value == target:
                return entry
        return None

    async def get_alerts(
        self,
        *,
        resolved: Optional[bool] = None,
        since_id: Optional[int] = None,
        room: Optional[str] = None,
    ) -> list[dict]:
        """List alerts from ``GET /api/alerts/``.

        Parameters:
            resolved: when set, filter by resolution state (``True``/``False``).
                ``None`` returns every alert.
            since_id: when set, only return alerts with ``id > since_id``
                (used by the watcher for incremental polling).
            room: optional RoomChoices value to scope the query.

        Returns the parsed ``results`` list (DRF's standard envelope), or
        the raw list when the API returns one. Each entry contains
        ``id``, ``timestamp``, ``room``, ``message``, ``resolved`` and
        ``severity`` as produced by :class:`AlertSerializer`.
        """
        params: dict[str, Any] = {}
        if resolved is not None:
            params["resolved"] = "true" if resolved else "false"
        if room:
            params["room"] = room

        payload = await self._get_json("/api/alerts/", **params)

        # DRF default pagination uses ``{"results": [...]}``. The project
        # hasn't enabled pagination on ``AlertViewSet``, so the body is the
        # raw list — but be tolerant of either shape.
        if isinstance(payload, dict) and "results" in payload:
            items = payload.get("results") or []
        elif isinstance(payload, list):
            items = payload
        else:
            items = []

        # Apply the ``since_id`` filter client-side so we don't need to add
        # a backend query param just for the watcher.
        if since_id is not None:
            try:
                floor = int(since_id)
            except (TypeError, ValueError):
                floor = since_id
            items = [a for a in items if int(a.get("id", 0)) > floor]

        # Newest first — matches the API's default ordering.
        items.sort(key=lambda a: int(a.get("id", 0)), reverse=True)
        return items
