"""Discord bot entry point for the Office Monitor project.

This module wires together:

* :mod:`discord_bot.config`     — env-driven settings
* :mod:`discord_bot.api_client` — async REST client (the bot never touches the DB)
* :mod:`discord_bot.formatting` — JSON → conversational text

Run it with::

    python -m discord_bot.bot

or directly::

    python discord_bot/bot.py
"""

from __future__ import annotations

import logging
import sys
from typing import Optional

import discord
from discord.ext import commands

from . import config
from .api_client import APIError, OfficeAPIClient
from .alert_watcher import AlertWatcher
from .formatting import format_api_error, format_room, format_status, format_usage


logger = logging.getLogger("office_monitor.bot")


# --------------------------------------------------------------------------- #
# Custom exception — surfaced in ``on_command_error``
# --------------------------------------------------------------------------- #


class CommandUsageError(commands.CommandError):
    """Raised when a user invokes a command incorrectly."""


# --------------------------------------------------------------------------- #
# Bot subclass
# --------------------------------------------------------------------------- #


class OfficeMonitorBot(commands.Bot):
    """``discord.ext.commands.Bot`` with an attached API client."""

    def __init__(self, *, api_client: Optional[OfficeAPIClient] = None) -> None:
        intents = discord.Intents.default()
        intents.message_content = True  # required to read message bodies
        super().__init__(
            command_prefix=config.COMMAND_PREFIX,
            intents=intents,
            description="Conversational companion for the Office Monitor REST API.",
            help_command=commands.DefaultHelpCommand(
                command_attrs={"name": "help", "help": "Show this help menu."}
            ),
        )
        self.api: OfficeAPIClient = api_client or OfficeAPIClient()
        # Background task that subscribes to backend alerts and posts them
        # to the configured Discord channel. Disabled when
        # ``config.ALERT_WATCHER_ENABLED`` is False.
        self.watcher: Optional[AlertWatcher] = None

        # Command factories are stored (rather than registered in __init__)
        # because ``self.all_commands`` is only finalised once the parent
        # constructor has finished — calling ``add_command`` from here would
        # silently no-op.
        self._command_factories = [
            self._make_status_command,
            self._make_room_command,
            self._make_usage_command,
            self._make_rooms_command,
        ]




    # --- lifecycle hooks ---------------------------------------------------

    async def setup_hook(self) -> None:  # noqa: D401 — discord.py dunder hook
        await self.api.start()
        for factory in self._command_factories:
            self.add_command(factory())
        logger.info(
            "API client ready; targeting %s (commands: %s)",
            config.API_BASE_URL,
            ", ".join(sorted(self.all_commands.keys())),
        )

        # Spin up the alert subscription loop only when enabled. We share
        # the bot's ``self.api`` so both the commands and the watcher go
        # through the same httpx connection pool.
        if config.ALERT_WATCHER_ENABLED:
            self.watcher = AlertWatcher(self, api=self.api)
            await self.watcher.start()

    async def close(self) -> None:
        try:
            if self.watcher is not None:
                await self.watcher.stop()
                self.watcher = None
        finally:
            try:
                await self.api.aclose()
            finally:
                await super().close()

    async def on_ready(self) -> None:
        if self.user is not None:
            logger.info("Logged in as %s (id=%s)", self.user, self.user.id)
        else:
            logger.info("Bot is ready.")

    # --- command factories -------------------------------------------------

    def _make_status_command(self) -> commands.Command:
        async def status_cmd(ctx: commands.Context) -> None:
            """`!status` — overall office snapshot."""
            assert ctx.bot is self  # type narrowing for type-checkers
            try:
                payload = await self.api.get_status()
            except APIError as exc:
                await ctx.reply(format_api_error(exc), mention_author=False)
                return
            await ctx.reply(format_status(payload), mention_author=False)

        return commands.Command(
            status_cmd,
            name="status",
            help="Quick overall snapshot of the office.",
            brief="Current office status",
        )

    def _make_room_command(self) -> commands.Command:
        async def room_cmd(ctx: commands.Context, *, room: str = "") -> None:
            """`!room <name>` — per-room breakdown.

            Accepts friendly aliases such as ``drawing``, ``work1``, ``wr2``
            as well as full canonical names like ``Drawing Room``.
            """
            assert ctx.bot is self
            if not room:
                raise CommandUsageError(
                    "I need a room name — e.g. `!room drawing`, `!room work1`, or `!room work2`."
                )

            canonical = config.resolve_room(room)
            if canonical is None:
                supported = (
                    "`drawing`, `work1`, `work2` "
                    "(or the full names `Drawing Room`, `Work Room 1`, `Work Room 2`)"
                )
                await ctx.reply(
                    f"I don't recognise the room **{room}**. Try one of: {supported}.",
                    mention_author=False,
                )
                return

            try:
                room_payload = await self.api.get_room(canonical)
            except APIError as exc:
                await ctx.reply(format_api_error(exc), mention_author=False)
                return

            await ctx.reply(
                format_room(room_payload, room_label=canonical),
                mention_author=False,
            )

        return commands.Command(
            room_cmd,
            name="room",
            help="Per-room breakdown. Example: !room drawing",
            brief="Look up a room",
        )

    def _make_usage_command(self) -> commands.Command:
        async def usage_cmd(ctx: commands.Context, days: Optional[int] = None) -> None:
            """`!usage [days]` — historical kWh (defaults to last 7 days)."""
            assert ctx.bot is self
            window = days if days is not None else config.USAGE_DEFAULT_DAYS
            if window < 1 or window > 365:
                raise CommandUsageError(
                    "Days must be between 1 and 365 — try something like `!usage 14`."
                )

            try:
                payload = await self.api.get_usage(window)
            except APIError as exc:
                await ctx.reply(format_api_error(exc), mention_author=False)
                return

            await ctx.reply(format_usage(payload, days=window), mention_author=False)

        return commands.Command(
            usage_cmd,
            name="usage",
            help="Historical energy use. Example: !usage 14  (default: 7 days).",
            brief="Recent energy usage",
        )

    def _make_rooms_command(self) -> commands.Command:
        """Convenience: list every room the API knows about."""

        async def rooms_cmd(ctx: commands.Context) -> None:
            assert ctx.bot is self
            try:
                payload = await self.api.get_rooms()
            except APIError as exc:
                await ctx.reply(format_api_error(exc), mention_author=False)
                return

            rooms = payload.get("rooms", [])
            if not rooms:
                await ctx.reply(
                    "I have no rooms on file yet — check the database seed data.",
                    mention_author=False,
                )
                return
            lines = ["Here are the rooms I know about:"]
            for row in rooms:
                room = row.get("room", "?")
                on = row.get("devices_on", 0)
                off = row.get("devices_off", 0)
                lines.append(f"• **{room}** — {on} ON / {off} OFF")
            await ctx.reply("\n".join(lines), mention_author=False)

        return commands.Command(
            rooms_cmd,
            name="rooms",
            help="List every room the API knows about.",
            brief="List known rooms",
        )

    # --- global error handler --------------------------------------------

    async def on_command_error(self, ctx: commands.Context, error: Exception) -> None:
        # Don't double-report missing commands (discord.py logs them already).
        if isinstance(error, commands.CommandNotFound):
            return

        if isinstance(error, CommandUsageError):
            await ctx.reply(f"{error}", mention_author=False)
            return

        if isinstance(error, commands.MissingRequiredArgument):
            await ctx.reply(
                f"You're missing the `{error.param.name}` argument. "
                f"Try `{config.COMMAND_PREFIX}help` for usage.",
                mention_author=False,
            )
            return

        if isinstance(error, commands.BadArgument):
            await ctx.reply(
                f"That argument didn't parse. Try `{config.COMMAND_PREFIX}help`.",
                mention_author=False,
            )
            return

        if isinstance(error, commands.CommandOnCooldown):
            await ctx.reply(
                f"Slow down — try again in {error.retry_after:.1f}s.",
                mention_author=False,
            )
            return

        # Anything else: log + show a polite fallback.
        logger.exception("Unhandled error in command %r", ctx.command)
        await ctx.reply(
            "I hit an unexpected problem. I've logged it — please try again in a moment.",
            mention_author=False,
        )


# --------------------------------------------------------------------------- #
# Entrypoint
# --------------------------------------------------------------------------- #


def main(argv: Optional[list[str]] = None) -> int:
    """Script entry point. Returns a process exit code."""
    try:
        config.assert_runtime_configured()
    except RuntimeError as exc:
        # Print to stderr so it shows up in a normal console run.
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    bot = OfficeMonitorBot()
    assert bot.api.base_url  # populated by config

    try:
        bot.run(config.DISCORD_TOKEN or "", log_handler=None)  # type: ignore[arg-type]
    except discord.LoginFailure as exc:
        logger.error("Discord login failed: %s", exc)
        print("Discord login failed — check your DISCORD_TOKEN.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        logger.info("Interrupted — shutting down.")
    finally:
        logger.info("Bot stopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
