"""Pretty-printer that turns REST payloads into friendly Discord text.

The bot is meant to sound conversational, not like an API echo. Everything
in this module is pure — it takes dicts and returns strings, so it can be
exercised in plain unit tests without spinning up Discord.
"""

from __future__ import annotations

from typing import Any, Iterable, Optional


# --- small helpers ---------------------------------------------------------- #


def _fmt_watts(value: Any) -> str:
    try:
        w = float(value)
    except (TypeError, ValueError):
        return "?"
    if w >= 1000:
        return f"{w / 1000:.2f} kW"
    return f"{w:.2f} W"


def _fmt_kwh(value: Any) -> str:
    try:
        k = float(value)
    except (TypeError, ValueError):
        return "?"
    return f"{k:.2f} kWh"


def _fmt_device_list(devices: Iterable[Any]) -> str:
    names = [str(d) for d in devices if d]
    if not names:
        return "_no devices registered_"
    return ", ".join(names)


def _fmt_alerts(alerts: Iterable[dict]) -> str:
    rows = list(alerts)
    if not rows:
        return "No active alerts — everything looks healthy. ✅"
    lines: list[str] = []
    for a in rows[:10]:
        room = a.get("room", "?")
        severity = str(a.get("severity", "info")).upper()
        msg = str(a.get("message", "")).strip() or "(no message)"
        lines.append(f"• **[{severity}] {room}** — {msg}")
    if len(rows) > 10:
        lines.append(f"_…and {len(rows) - 10} more_")
    return "\n".join(lines)


# --- status ----------------------------------------------------------------- #


def format_status(payload: dict) -> str:
    """Pretty ``!status`` reply."""
    office_hours: bool = bool(payload.get("office_hours"))
    total_watts = _fmt_watts(payload.get("total_watts", 0))
    today_kwh = _fmt_kwh(payload.get("today_kwh", 0))
    on_count = int(payload.get("devices_on", 0) or 0)
    off_count = int(payload.get("devices_off", 0) or 0)
    active_alerts = int(payload.get("active_alerts", 0) or 0)

    mood = "🟢 Office is humming along nicely." if active_alerts == 0 \
        else f"🟡 {active_alerts} alert{'s' if active_alerts != 1 else ''} need attention."

    hours = "We're in office hours." if office_hours else "We're outside office hours."

    head = (
        f"Here's what I see right now:\n"
        f"• Total draw: **{total_watts}**\n"
        f"• Devices: **{on_count} ON / {off_count} OFF**\n"
        f"• Today so far: **{today_kwh}**\n"
        f"• {hours}"
    )

    return f"{mood}\n{head}\n\n{_fmt_alerts(payload.get('alerts', []))}".strip()


# --- per-room --------------------------------------------------------------- #


def format_room(room_payload: Optional[dict], *, room_label: str) -> str:
    """Pretty ``!room <name>`` reply."""
    if room_payload is None:
        return (
            f"I don't have any devices registered for **{room_label}**. "
            f"Try `!rooms` to see what I know about."
        )

    room = str(room_payload.get("room") or room_label)
    watts = _fmt_watts(room_payload.get("total_watts", 0))
    on_count = int(room_payload.get("devices_on", 0) or 0)
    off_count = int(room_payload.get("devices_off", 0) or 0)
    total = int(room_payload.get("total_devices", 0) or 0)
    devices = _fmt_device_list(room_payload.get("devices", []))

    if on_count == 0:
        led = "💤 Everything in this room is currently off."
    else:
        led = f"⚡ Pulling **{watts}** with {on_count} device{'s' if on_count != 1 else ''} on."

    return (
        f"**{room}** — {led}\n"
        f"• ON: **{on_count}** / OFF: **{off_count}** / Total: **{total}**\n"
        f"• Devices: {devices}"
    )


# --- usage ------------------------------------------------------------------ #


def format_usage(payload: dict, *, days: int) -> str:
    """Pretty ``!usage [days]`` reply."""
    total_kwh = _fmt_kwh(payload.get("total_kwh", 0))
    avg_kwh = _fmt_kwh(payload.get("average_kwh", 0))
    window_start = payload.get("window_start") or "—"
    window_end = payload.get("window_end") or "—"
    points = payload.get("points", []) or []

    head = (
        f"Energy use over the last **{days} day{'s' if days != 1 else ''}** "
        f"({window_start} → {window_end}):\n"
        f"• Total: **{total_kwh}**\n"
        f"• Daily average: **{avg_kwh}**"
    )

    if not points:
        return head + "\n_No daily samples were recorded in that window._"

    sample = points[-10:]
    lines = [f"• {p['date']}: {_fmt_kwh(p.get('energy_kwh', 0))}" for p in sample]
    if len(points) > len(sample):
        lines.insert(0, f"_showing the most recent {len(sample)} of {len(points)} days:_")
    return head + "\n" + "\n".join(lines)


# --- alert posting --------------------------------------------------------- #


_SEVERITY_GLYPHS = {
    "info": "ℹ️",
    "warning": "⚠️",
    "critical": "🚨",
}


def _extract_slug(message: str) -> str:
    """Pull ``[slug]`` out of an alert message, or return ``""``.

    The alert engine prefixes its messages with ``[after_hours]`` or
    ``[room_all_on]`` (see :data:`alerts.services.MSG_AFTER_HOURS` /
    :data:`MSG_ROOM_ALL_ON`). We strip that prefix for the human-facing
    copy but keep it available so callers can dedupe on the slug.
    """
    msg = str(message or "").strip()
    if msg.startswith("[") and "]" in msg:
        return msg[1 : msg.index("]")].strip().lower()
    return ""


def _humanise_message(message: str) -> str:
    """Drop the ``[slug]`` prefix and tidy up whitespace."""
    msg = str(message or "").strip()
    if msg.startswith("[") and "]" in msg:
        msg = msg[msg.index("]") + 1 :].strip()
    return msg or "(no message)"


def format_alert_for_discord(alert: dict) -> tuple[str, str, str]:
    """Render an :class:`Alert` payload as a Discord message.

    Returns a 3-tuple ``(title, body, slug)``:

    * ``title`` — a short heading suitable for an embed title or bold line.
    * ``body``  — the multi-line body of the message.
    * ``slug``  — the stable alert slug used for deduplication; empty when
      the alert didn't come from the engine (e.g. a manual REST POST).

    The style targets the example from the brief::

        ⚠ Work Room 2 still has all devices ON after office hours.
    """
    severity = str(alert.get("severity", "warning")).strip().lower() or "warning"
    glyph = _SEVERITY_GLYPHS.get(severity, "⚠️")
    room = str(alert.get("room", "Unknown Room")).strip() or "Unknown Room"
    body_msg = _humanise_message(alert.get("message", ""))
    slug = _extract_slug(alert.get("message", ""))

    title = f"{glyph} {severity.upper()} alert — {room}"

    # First line is the headline, mirroring the requested example style.
    headline = f"{glyph} {room}: {body_msg}"

    extra: list[str] = []
    timestamp = alert.get("timestamp")
    if timestamp:
        extra.append(f"_Raised at {timestamp}_")
    alert_id = alert.get("id")
    if alert_id is not None:
        extra.append(f"_Alert ID #{alert_id}_")
    if slug:
        extra.append(f"_Slug: `{slug}`_")

    body = headline + ("\n" + "\n".join(extra) if extra else "")
    return title, body, slug


# --- errors ----------------------------------------------------------------- #


def format_api_error(exc: Exception) -> str:
    """Translate an :mod:`api_client` exception into a polite sentence."""
    from . import api_client  # local import to avoid a cycle at module load

    if isinstance(exc, api_client.APIHTTPError):
        code = exc.status_code or "?"
        return f"The office monitor API said no (HTTP {code}). Try again in a moment."
    if isinstance(exc, api_client.APITimeout):
        return "The office monitor API is being slow to respond. Give it a few seconds."
    if isinstance(exc, api_client.APIConnectionError):
        return (
            "I can't reach the office monitor API right now. "
            "Make sure the Django server is running."
        )
    return f"Something went wrong while talking to the API: {exc}"
