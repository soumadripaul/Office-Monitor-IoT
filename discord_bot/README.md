# Office Monitor Discord Bot

A small `discord.py` companion for the Office Monitor Django project.
The bot **never** talks to the database — every command goes through the
existing REST API at `/api/status/`, `/api/power/`, `/api/rooms/`, and
`/api/usage/`.

---

## Project layout

```
discord_bot/
├── __init__.py
├── __main__.py          # `python -m discord_bot`
├── bot.py               # OfficeMonitorBot + command logic
├── alert_watcher.py     # background subscriber → posts alerts to Discord
├── api_client.py        # async REST client (httpx)
├── config.py            # env-driven settings
├── formatting.py        # JSON → friendly text
├── .env.example         # DISCORD_TOKEN, API_BASE_URL, ...
└── README.md
```

## Commands

| Command                       | What it does                                                       |
| ----------------------------- | ------------------------------------------------------------------ |
| `!status`                     | Office-wide snapshot: draw, devices on/off, today kWh, alerts      |
| `!room drawing`               | Per-room view of the Drawing Room (aliases: `drawing`, `dr`)       |
| `!room work1`                 | Per-room view of Work Room 1 (aliases: `wr1`)                      |
| `!room work2`                 | Per-room view of Work Room 2 (aliases: `wr2`)                      |
| `!usage`                      | Last 7 days of kWh (configurable via `USAGE_DEFAULT_DAYS`)         |
| `!usage 14`                   | Last 14 days of kWh                                                |
| `!rooms`                      | List every room the API knows about                                |
| `!help`                       | Show this menu                                                     |

Room aliases (`drawing`, `work1`, `work2`, `work room 1`, …) are
normalised in `config.resolve_room()` before hitting the API.

## Setup

1. Install dependencies (already in `requirements.txt`):
   ```bash
   pip install -r requirements.txt
   ```
2. Create a bot token at <https://discord.com/developers/applications>
   and invite it to your server with the **Send Messages** + **Read
   Message History** permissions and the **Message Content Intent**
   enabled.
3. Copy `.env.example` to `.env` and fill in `DISCORD_TOKEN`. Set
   `API_BASE_URL` to wherever the Django dev server is running
   (`http://127.0.0.1:8000` by default).
4. Start the Django API in one terminal:
   ```bash
   python manage.py runserver
   ```
5. Start the bot in another:
   ```bash
   python -m discord_bot
   ```

## Error handling

* Network timeouts → polite "API is slow" reply.
* 4xx/5xx API responses → polite "the API said no" reply with the status
  code.
* Connection refused → the bot reminds you to start Django.
* Any other exception → logged + friendly fallback message.

All errors funnel through `formatting.format_api_error()` so replies stay
consistent and conversational.

## Logging

Set `LOG_LEVEL=DEBUG` for verbose tracing or `LOG_API_RESPONSES=true` to
log every REST response body. By default only `WARNING` and above is
noisy from the discord.py internals.

## Alert auto-posting

The bot can subscribe to backend alerts and post every *new* one to a
Discord channel — no manual `!status` check needed.

Example post:

> ⚠️ **WARNING alert — Work Room 2**
> ⚠️ Work Room 2: All 5 device(s) in Work Room 2 have been ON for 2.3h (limit 2h)
> _Raised at 2026-07-04T18:15:32Z_
> _Alert ID #42_
> _Slug: `room_all_on`_

### How it works

1. The `AlertWatcher` task polls `GET /api/alerts/?resolved=false` every
   `ALERT_POLL_SECONDS` seconds.
2. It only posts alerts whose `id` is strictly greater than the last
   watermark persisted in `ALERT_SINCE_ID_FILE`. Restarts never replay
   history.
3. A per-slug cooldown (`ALERT_DEDUPE_MINUTES`) suppresses repeats when
   the engine keeps re-firing the same rule (e.g. devices still ON).
4. `ALERT_MIN_SEVERITY` lets you ignore `info`-level noise.

### Required configuration

| Env var                | Required | Default              | What it does                          |
| ---------------------- | -------- | -------------------- | ------------------------------------- |
| `ALERT_CHANNEL_ID`     | Yes      | _unset_              | Numeric channel snowflake to post to  |
| `ALERT_AUTO_POST`      | No       | `true`               | Master switch for Discord delivery    |
| `ALERT_POLL_SECONDS`   | No       | `15`                 | How often to poll `/api/alerts/`      |
| `ALERT_DEDUPE_MINUTES` | No       | `30`                 | Cooldown per `(slug, room)`           |
| `ALERT_MIN_SEVERITY`   | No       | `warning`            | `info` \| `warning` \| `critical`     |
| `ALERT_WATCHER_ENABLED`| No       | `true`               | Turn the watcher off entirely         |
| `ALERT_SINCE_ID_FILE`  | No       | `.alert_watermark`   | File storing the last posted `id`     |

If `ALERT_CHANNEL_ID` is unset or the channel is unreachable, the watcher
falls back to a log-only mode so alerts still get de-duplicated and the
watermark still advances — useful for staging.

## Tests / smoke check

You can import the helpers without a running bot:

```bash
python -c "from discord_bot.formatting import format_status; print(format_status({}))"
```

This makes it trivial to plug in unit tests via `pytest` or `unittest`.
