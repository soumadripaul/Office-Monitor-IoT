# Office Monitor

> Real-time power, device and alert intelligence for a small office — a Django
> REST + WebSocket backend, a live dark-themed dashboard, a built-in IoT
> simulator, and a companion Discord bot that mirrors the same data over chat.

See [Screenshots](#screenshots) for live dashboard, per-room, floor-plan,
alerts, Discord bot and circuit simulation captures, and the
[System architecture](#system-architecture) diagram below.

---

## Overview

**Office Monitor** is an end-to-end demo of a modern smart-building platform,
built around three rooms (**Drawing Room**, **Work Room 1**, **Work Room 2**) and
a fixed fleet of ceiling fans and lights. It shows, in real time:

- how much **watts** each room and the office as a whole are pulling right now,
- **historical energy usage** broken down per day,
- a live **device state board** (every fan/light flipped ON/OFF the instant
  it happens),
- an **alert stream** that surfaces rule violations (e.g. a room left with
  every device ON for too long),
- and optionally, the same data piped into a **Discord** channel by a small
  companion bot.

The project is intentionally a self-contained stack you can `git clone`, run
on a laptop, and present at a hackathon — no external services required beyond
an optional Discord bot token.

---

## Features

### Real-time power awareness
- **Live watts widget** — rolling 60-second window of office draw.
- **Per-room bar chart** — current consumption by room, refreshed every second.
- **Historical usage chart** — last N days of kWh with daily-average KPI.
- **Today's usage** KPI with date context.

### Device & room modelling
- **Top-view SVG floor plan** of the office (sofa lounge + 3 desks × 2 work
  rooms + corridor + entry) with live ceiling fans and light fixtures.
- **Live device panel** grouped by room, with per-device card flip animation
  on state change.
- **Summary cards** for devices ON, devices OFF, total draw, today's kWh and
  active alert count.

### Alert engine
- Configurable rule set against the seeded device fleet.
- Three severities: `info`, `warning`, `critical`.
- Live in-app feed with severity badges, active/resolved column, friendly
  messages.
- Two-layer deduplication (REST watermark + per-slug in-memory cooldown) for
  downstream consumers.

### Discord companion bot
- Chat commands: `!status`, `!room <alias>`, `!rooms`, `!usage [N]`, `!help`.
- Friendly aliases (`drawing` / `dr`, `work1` / `wr1`, `work2` / `wr2`, …).
- Auto-posts new alerts to a configured Discord channel.
- **Never** touches the database directly — only talks to the REST API.

### Built-in simulator
- A deterministic **simulator** that flips devices ON/OFF every few seconds,
  produces realistic watt readings, and feeds the alert engine with real
  conditions to fire on.

---

## 🎥 Demo video

A short walkthrough of the live dashboard, simulator and Discord bot:

[![Watch the demo on Loom](https://cdn.loom.com/sessions/thumbnails/PASTE_VIDEO_ID-with-play.gif)](https://www.loom.com/share/PASTE_VIDEO_ID)

---

## Architecture

```
                ┌────────────────────────┐
                │   Discord bot (user)   │
                │  discord.py + httpx    │
                └────────────┬───────────┘
                             │  REST (/api/status, /api/alerts, …)
                             ▼
   ┌────────────────────────────────────────────────┐
   │            Django + Django REST + Channels      │
   │  ┌────────────┐  ┌────────────┐  ┌────────────┐ │
   │  │  devices   │  │   power    │  │   alerts   │ │
   │  │  (ORM)     │  │ (services) │  │  (engine)  │ │
   │  └─────┬──────┘  └─────┬──────┘  └─────┬──────┘ │
   │        └───────────────┴───────────────┘        │
   │                     REST + WS broadcast          │
   └─────────────────┬──────────────────────────────┘
                     │
       ┌─────────────┴──────────────┐
       ▼                            ▼
┌──────────────┐              ┌──────────────────┐
│   Dashboard  │              │ Built-in sim.    │
│  (browser)   │◀─WebSocket──▶│ (manage.py cmd)  │
│ Chart.js +   │              │ pokes devices &  │
│ custom SVG   │              │   power readings │
└──────────────┘              └──────────────────┘
```

**Tech stack**

| Layer        | Choice                                                     |
| ------------ | ---------------------------------------------------------- |
| Backend      | Django 5 + Django REST Framework 3.15                      |
| Realtime     | Django Channels 4 + Daphne 4                               |
| Database     | SQLite (single-file `db.sqlite3`, no external service)     |
| Frontend     | Bootstrap 5 + Bootstrap Icons + Chart.js (vanilla JS)      |
| Discord bot  | discord.py 2.3 + httpx async client                        |
| Simulator    | `django.core.management` command, in-process               |
| Python       | 3.11+                                                      |

---

## Installation

### Prerequisites

- **Python 3.11+** on `PATH`
- **pip** + a virtualenv tool (`venv` is fine)
- (Optional) Node-free: everything is plain Django/HTML/JS — no node build step
- (Optional) A Discord application + bot token if you want the chat bot

### Steps

```powershell
# 1. Clone and enter the workspace
cd "g:\CODES\Hackathons\Office Monitor"

# 2. Create and activate a virtualenv
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1

# 3. Install dependencies
pip install -r requirements.txt

# 4. Apply migrations and seed the device fleet + alerts
python manage.py migrate

# 5. (Optional) collect static for a hardened deployment
python manage.py collectstatic --noinput
```

By default Django is configured for SQLite (file in the repo root) and
`DEBUG=True`. A `.env` file is **not** required to run the dashboard or the
simulator — it is only required for the Discord bot.

---

## Environment variables

The project reads configuration from environment variables, with a local
`.env` file auto-loaded when present (via `django-environ`).

### Required for the Discord bot

| Variable          | Required | Default                  | Description                                             |
| ----------------- | -------- | ------------------------ | ------------------------------------------------------- |
| `DISCORD_TOKEN`   | **Yes**  | _unset_                  | Bot token from <https://discord.com/developers/applications>. |
| `API_BASE_URL`    | **Yes**  | `http://127.0.0.1:8000`  | Where the Django REST API is reachable from the bot.    |

### Optional tunables (bot)

| Variable              | Default            | Description                                            |
| --------------------- | ------------------ | ------------------------------------------------------ |
| `COMMAND_PREFIX`      | `!`                | Prefix for chat commands (`!status`, `!room`, …).      |
| `USAGE_DEFAULT_DAYS`  | `7`                | Window used by `!usage` without an explicit argument.  |
| `API_TIMEOUT_SECONDS` | `10`               | Per-request REST timeout.                              |
| `LOG_LEVEL`           | `INFO`             | Standard `logging` level name.                         |
| `LOG_API_RESPONSES`   | `false`            | Log every REST response body to the console.           |
| `BOT_NAME`            | `Office Monitor Bot` | Friendly name in the startup banner.                 |

### Optional: alert auto-posting

| Variable                | Default             | Description                                                |
| ----------------------- | ------------------- | ---------------------------------------------------------- |
| `ALERT_CHANNEL_ID`      | _unset_             | Numeric channel snowflake the bot posts new alerts into.   |
| `ALERT_AUTO_POST`       | `true`              | Master switch for Discord delivery.                        |
| `ALERT_POLL_SECONDS`    | `15`                | How often the watcher polls `/api/alerts/`.                |
| `ALERT_DEDUPE_MINUTES`  | `30`                | Per-`(slug, room)` cooldown.                               |
| `ALERT_MIN_SEVERITY`    | `warning`           | Minimum severity to post (`info`/`warning`/`critical`).    |
| `ALERT_WATCHER_ENABLED` | `true`              | Disable the watcher entirely while keeping the bot alive.  |
| `ALERT_SINCE_ID_FILE`   | `.alert_watermark`  | On-disk watermark of the last posted `Alert.id`.           |

If `ALERT_CHANNEL_ID` is unset or unreachable, the watcher still runs and
the watermark still advances — it just falls back to log-only mode.

> ⚠️ **Security:** your `.env` contains a long-lived secret. **Never** commit a
> populated `.env`. Add it to `.gitignore` and rotate the token if it ever
> leaks (the sample file is a placeholder only).

---

## Running simulator

The simulator is the simplest way to populate the system with realistic
device and power events without hardware.

In a terminal with the virtualenv active:

```powershell
python manage.py simulate
```

It runs in the foreground, periodically flipping fans and lights, generating
watts telemetry and producing alerts when the rules fire. Stop it with
`Ctrl+C`.

---

## Running dashboard

The dashboard is served by Daphne (so WebSockets work out of the box):

```powershell
daphne -b 127.0.0.1 -p 8000 office_monitor.asgi:application
```

Then open <http://127.0.0.1:8000/>. You should see:

- the four summary cards animated in,
- the **Office Floor Plan** SVG drawing the three rooms, corridor and entry,
- live **fan and light fixtures** on the SVG matching the simulator state,
- the **Current Power** widget starting its rolling 60s window,
- and the **Alerts** table filling up as the alert engine fires.

For convenience, a PowerShell launcher starts every component in one shot:

```powershell
.\run_all.ps1                 # dashboard + simulator + alerts engine
.\run_all.ps1 -WithBot        # also start the Discord bot
.\run_all.ps1 -Clean          # kill leftover python/daphne processes first
.\run_all.ps1 -Port 9000      # use a non-default port
```

Logs from each component are tagged and written to `.\logs\`.

---

## Running Discord Bot

> Requires a populated `.env` (see [Environment variables](#environment-variables)).

1. **[Invite the bot to your server](https://discord.com/oauth2/authorize?client_id=PASTE_CLIENT_ID&scope=bot+applications.commands&permissions=274877906944)**
   with **Send Messages** and the **Message Content Intent** enabled.
   *(replace `PASTE_CLIENT_ID` with the **Application ID** from
   <https://discord.com/developers/applications>)*
2. Make sure the Django REST API is up (either via `run_all.ps1` or by
   starting daphne separately).
3. In a second terminal with the virtualenv active, run:

   ```powershell
   python -m discord_bot
   ```

The bot exposes the following chat commands:

| Command            | What it does                                                          |
| ------------------ | --------------------------------------------------------------------- |
| `!status`          | Office-wide snapshot: devices ON/OFF, today's kWh, active alerts.     |
| `!room drawing`    | Per-room view of *Drawing Room* (aliases: `drawing`, `dr`).           |
| `!room work1`      | Per-room view of *Work Room 1* (aliases: `wr1`).                      |
| `!room work2`      | Per-room view of *Work Room 2* (aliases: `wr2`).                      |
| `!usage`           | Last 7 days of kWh (override with `!usage 14`).                       |
| `!rooms`           | List every room the API knows about.                                  |
| `!help`            | Show the command menu.                                                |

Aliases like `wr1`, `drawing room`, `Work1`, … are normalised in
`discord_bot.config.resolve_room()` before hitting the API.

If `ALERT_CHANNEL_ID` is configured, the bot's background watcher will also
auto-post every *new* warning/critical alert to that channel — with a
persistent watermark and a per-slug cooldown so the same rule firing twice in
30 minutes doesn't spam the channel.

---

## Project structure

```
Office Monitor/
├── manage.py
├── requirements.txt
├── run_all.ps1                       # one-shot PowerShell launcher
├── daphne.out / daphne.err            # daphne logs
├── office_monitor/                    # Django project (settings, asgi, urls)
├── devices/                           # ORM models (Device, choices, validators)
├── power/                             # power telemetry service
├── alerts/                            # alert engine + REST + management cmd
│   └── management/commands/run_alerts.py
├── simulator/                         # built-in device/power simulator
│   └── management/commands/simulate.py
├── api/                               # DRF viewsets, serializers, signals, WS
│   └── routing.py / consumers.py / broadcasters.py
├── dashboard/                         # server-rendered dashboard view
├── templates/                         # base.html + dashboard/index.html
├── static/                            # css, js, vendor (bootstrap-icons, chart.js)
├── discord_bot/                       # discord.py companion (REST-only)
│   ├── bot.py                         # OfficeMonitorBot + command logic
│   ├── alert_watcher.py               # background subscriber → Discord
│   ├── api_client.py                  # async httpx REST client
│   ├── config.py                      # env-driven settings + room aliases
│   └── formatting.py                  # JSON → conversational text
├── logs/
└── tests/
```

---

## System architecture

The end-to-end flow: a **Python device simulator** pokes a Django REST + Channels
backend (REST for commands, WebSockets for live updates), which serves both the
**web dashboard** and the **Discord bot**. The **alert engine** watches writes
and fans new events out to the SQLite database, the dashboard, and the Discord
alert channel.

![System architecture](Screenshots/System%20Architecture.jpeg)

The diagram breaks down into four swimlanes:

- **Users** — *Office User* and *Boss* consume the system through the web
  dashboard and Discord.
- **Frontend** — the browser-rendered dashboard (live status, power meter,
  room usage, alerts, interactive layout) and the `discord.py` companion bot
  (`!status`, `!room`, `!usage`, plus auto-posted alerts).
- **Django Backend (single source of truth)** — REST API, WebSocket server
  (Channels), Device Service, Power Calculation Service, and the Alert
  Engine — all backed by a single SQLite database.
- **Simulated Device Layer** — the in-process Python simulator modelling
  three rooms (Drawing Room, Work Room 1, Work Room 2), each with 2 fans +
  3 lights.

The numbered arrows trace a single simulator tick end-to-end (REST push →
service writes → WS broadcast → Discord alert).

---

## Screenshots

> The captures below live in [`Screenshots/`](./Screenshots) and render
> inline on GitHub / GitLab.

### Live dashboard
![Dashboard overview](Screenshots/Dashboard.png)

The dark-themed dashboard with summary cards, live per-room breakdown and
the SVG floor plan.

### Per-room breakdown + history
![Per-room breakdown](Screenshots/Per%20Room%20Breakdown%20.png)

Per-room watt totals, ON/OFF counts, and the last-7-days energy bar list.

### Floor plan with live fixtures
![Floor plan](Screenshots/office%20Floor%20Plan.png)

The SVG floor plan: Drawing Room (sofa + coffee table + lounge chair),
Work Room 1 + Work Room 2 (desks & chairs), corridor + entry, with ceiling
fans and lights that visually flip ON/OFF as the simulator (or real
hardware) changes state.

### Alerts panel
![Alerts](Screenshots/Alerts.png)

Severity-badged alert stream — info / warning / critical — newest first,
with active/resolved column.

### Discord bot
![Discord bot](Screenshots/Discord%20Bot.png)

`!status`, `!room work1`, `!usage 14` rendered as conversational text. The
bottom shows an auto-posted alert from the watcher.

---

## 🔌 Hardware Design

### Circuit simulation
![Circuit simulation](Screenshots/Circuit%20Simulation.jpeg)

The ESP32 + 5-channel relay + LED load rig used to validate ON/OFF behaviour
end-to-end against the Django backend. The GPIO map and relay wiring below
mirror what is shown in the photo.

---

### 🧠 Core Controller
- **ESP32 DevKit V1**
  - Central microcontroller of the system
  - Sends digital signals to relay modules
  - Simulates IoT edge device behavior

### ⚡ Switching System
- **Relay Modules (5 × 1-Channel Relays)**

  Each relay acts as an electrically isolated switch between ESP32 and the load.

  **Working Principle:**
  - `GPIO LOW` → Relay **ON**
  - `GPIO HIGH` → Relay **OFF**

### 💡 Output Devices (Simulation)

| Device Type | Representation |
| ----------- | -------------- |
| Lights      | LEDs (Yellow)  |
| Fans        | LEDs (Blue)    |

Each relay controls one LED representing a device.

### 🔌 GPIO Mapping

| Device   | Room         | GPIO   |
| -------- | ------------ | ------ |
| Light 1  | Drawing Room | GPIO18 |
| Light 2  | Drawing Room | GPIO19 |
| Light 3  | Drawing Room | GPIO21 |
| Fan 1    | Drawing Room | GPIO22 |
| Fan 2    | Drawing Room | GPIO23 |

### 🔋 Relay Load Wiring

Each relay controls a simulated AC load (LED):

```
3.3V
 │
COM (Relay)
 │
NO (Relay)
 │
220Ω Resistor
 │
LED (Device)
 │
GND
```

### ⚙️ Working Process

1. **System Boot**
   - ESP32 initializes GPIO pins
   - All relays set to OFF state
2. **Control Signal**
   - Backend or test firmware sends ON/OFF signals
3. **Relay Activation**
   - `GPIO LOW` → Relay activates
   - Internal switch closes `COM → NO`
4. **Load Execution**
   - Current flows through LED
   - Device turns ON
5. **Deactivation**
   - `GPIO HIGH` → Relay OFF
   - Circuit opens → Device OFF

### 🔐 Safety Design

- Relay modules provide **electrical isolation**
- Protect ESP32 from high-voltage loads
- Ensures safe switching of real-world AC appliances (future scope)

### 🧪 Simulation Mapping

| Real World    | Simulation  |
| ------------- | ----------- |
| AC Light Bulb | LED         |
| Ceiling Fan   | LED         |
| Power Grid    | 3.3V Source |

---

## License

This project is released under the **MIT License**. You are free to use, modify
and distribute it for any purpose, including commercial, provided the copyright
and licence notice are preserved. See `LICENSE` (or the equivalent header in
each source file) for the full text.

```
MIT License

Copyright (c) 2026 Office Monitor contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

---

## Deployment notes

### Single-host, single-process (good enough for a demo or a small office)

Run everything under **Daphne** on a single port behind a reverse proxy
(Caddy / nginx / Traefik):

```
Internet ──▶ Caddy (TLS) ──▶ :8000 daphne (ASGI)
                              ├─ /            dashboard (Django views)
                              ├─ /api/...     DRF routers
                              └─ /ws/...      Channels consumers
```

Run the simulator and alert engine as **separate processes** (in two
terminals, or under systemd / `run_all.ps1`):

```powershell
daphne -b 0.0.0.0 -p 8000 office_monitor.asgi:application
python manage.py simulate
python manage.py run_alerts      # ticks the alert engine on its own cadence
```

The Discord bot is also a separate process:

```powershell
python -m discord_bot
```

### Production checklist

1. **Generate a real `SECRET_KEY`** and set `DJANGO_SETTINGS_MODULE=office_monitor.settings`
   with `DEBUG=False`, `ALLOWED_HOSTS=<your domain>`.
2. **Database.** SQLite works fine for a single instance. For HA, switch
   `DATABASES['default']` to Postgres — no app changes required, just a
   matching driver in `requirements.txt` and a new `DATABASE_URL` env var.
3. **Channels layer.** The default in-memory layer is fine for one process.
   For multiple daphne workers, configure `CHANNEL_LAYERS` to use Redis
   (`channels_redis.core.RedisChannelLayer`).
4. **Static files.** Run `python manage.py collectstatic` and let Caddy
   serve them (`/static/*` → `staticfiles/`). `run_all.ps1` already creates
   `staticfiles/` for you.
5. **Reverse proxy + TLS.** Terminate TLS at the proxy, forward to
   `:8000` over plain HTTP inside the container/VPS.
6. **Bot secrets.** Inject `DISCORD_TOKEN` and `API_BASE_URL` via the host
   environment — never bake them into the image. Rotate immediately if a
   `.env` ever leaks (yours looked clean in this repo, but keep it that way).
7. **Logging.** `run_all.ps1` already writes tagged logs to `.\logs\`; in
   production, ship them with `vector` / `fluent-bit` / `journald`.
8. **Observability.** Add a `/healthz` view returning 200, and let your
   orchestrator (systemd, Docker, Kubernetes) restart on failure.

### Container sketch (optional)

A minimal `Dockerfile` based on `python:3.11-slim`:

```dockerfile
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN python manage.py collectstatic --noinput
EXPOSE 8000
CMD ["daphne", "-b", "0.0.0.0", "-p", "8000", "office_monitor.asgi:application"]
```

The simulator, alert engine and Discord bot become sidecars (`docker compose`
or separate `Deployment`s on Kubernetes) so each can be scaled or restarted
independently.

---

**Questions or contributions?** Open an issue / PR — the codebase is small and
deliberately easy to fork.
