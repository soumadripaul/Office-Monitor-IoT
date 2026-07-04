/* =============================================================
   Office Monitor — dashboard.js
   Vanilla JS module wiring the dashboard to the unified
   /ws/dashboard/ Channels endpoint.

   Single socket drives every summary card, table and alerts list.
   Auto-reconnect with exponential backoff.
   ============================================================= */

(function () {
    "use strict";

    // ----------------------------- Config ----------------------------------
    const APP = window.APP_CONFIG || {};
    const WS_URL = APP.wsUrl || `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/dashboard/`;

    // ----------------------------- Helpers ---------------------------------
    const $ = (id) => document.getElementById(id);
    const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));

    const fmtNum = (v, digits) => {
        if (v === null || v === undefined || v === "") return "—";
        const n = Number(v);
        if (!Number.isFinite(n)) return String(v);
        return n.toFixed(digits != null ? digits : 2);
    };

    const fmtInt = (v) => {
        if (v === null || v === undefined || v === "") return "0";
        const n = Number(v);
        return Number.isFinite(n) ? Math.round(n).toString() : "0";
    };

    const fmtTime = (iso) => {
        if (!iso) return "—";
        try {
            const d = new Date(iso);
            if (isNaN(d.getTime())) return iso;
            return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
        } catch (e) {
            return iso;
        }
    };

    const fmtDate = (iso) => {
        if (!iso) return "—";
        try {
            const d = new Date(iso + "T00:00:00");
            if (isNaN(d.getTime())) return iso;
            return d.toLocaleDateString([], { month: "short", day: "numeric" });
        } catch (e) { return iso; }
    };

    const fmtDateLong = (iso) => {
        if (!iso) return "—";
        try {
            const d = new Date(iso + "T00:00:00");
            if (isNaN(d.getTime())) return iso;
            return d.toLocaleDateString([], { weekday: "long", month: "short", day: "numeric" });
        } catch (e) { return iso; }
    };

    const flashElement = (el, variant) => {
        if (!el) return;
        el.classList.remove("flash", "flash-success", "flash-danger");
        if (variant) el.classList.add(`flash-${variant}`);
        // force reflow to restart animation
        void el.offsetWidth;
        el.classList.add("flash");
    };

    const flashRow = (row) => {
        if (!row) return;
        row.classList.remove("row-flash");
        void row.offsetWidth;
        row.classList.add("row-flash");
    };

    const escapeHtml = (str) => {
        if (str === null || str === undefined) return "";
        return String(str)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    };

    const setText = (id, value) => {
        const el = $(id);
        if (el) el.textContent = value;
    };

    // ----------------------------- Connection pill -------------------------
    const setConnState = (state, label) => {
        const pill = $("connPill");
        const text = $("connText");
        const footer = $("footerStatus");
        if (!pill) return;
        pill.dataset.state = state;
        if (text) text.textContent = label;
        if (footer) footer.textContent = label;
    };

    // ----------------------------- Summary cards ---------------------------
    const updateTotalPower = (watts) => {
        const el = $("total-watts");
        if (!el) return;
        el.textContent = fmtNum(watts, 0);
        flashElement($("card-total-power"), "primary");
    };

    const updateTodayKwh = (kwh, date) => {
        setText("today-kwh-value", fmtNum(kwh, 2));
        if (date) setText("today-kwh-date", fmtDateLong(date));
        flashElement($("card-today-usage"), "info");
    };

    const updateDeviceCounts = (counts) => {
        if (!counts) return;
        const on = fmtInt(counts.devices_on);
        const off = fmtInt(counts.devices_off);
        const total = fmtInt(counts.total_devices);
        const onN = Number(on), offN = Number(off);

        setText("devices-on-value", on);
        setText("devices-off-value", off);
        setText("devices-total-value", total);

        // Donut / ring percentages
        const totalSafe = Math.max(1, onN + offN);
        const onPct = (onN / totalSafe) * 100;
        const offPct = (offN / totalSafe) * 100;

        const barOn = $("devices-on-bar");
        const barOff = $("devices-off-bar");
        if (barOn) barOn.style.width = onPct.toFixed(2) + "%";
        if (barOff) barOff.style.width = offPct.toFixed(2) + "%";

        const ratio = $("devices-on-ratio");
        if (ratio) ratio.textContent = onPct.toFixed(0) + "%";
        const total2 = $("devices-total-meta");
        if (total2) total2.textContent = `${onN} of ${total} devices drawing power`;

        flashElement($("card-devices-on"), "success");
        flashElement($("card-devices-off"), "secondary");
    };

    const updateActiveAlerts = (count) => {
        const c = fmtInt(count);
        setText("active-alerts-value", c);
        setText("sidebar-alert-badge", c);
        const badge = $("sidebarAlertBadge");
        if (badge) {
            badge.textContent = c;
            badge.style.display = c === "0" ? "none" : "";
        }
        const list = $("alerts-tab-badge");
        if (list) list.textContent = c;

        // Color shift when alerts exist
        const card = $("card-active-alerts");
        if (card) {
            card.classList.toggle("accent-warning", c === "0");
            card.classList.toggle("accent-danger", c !== "0");
        }
        flashElement($("card-active-alerts"), c !== "0" ? "danger" : "success");
    };

    // ----------------------------- Rooms table -----------------------------
    const renderRooms = (rooms) => {
        if (!Array.isArray(rooms)) return;
        const tbody = $("rooms-body");
        if (!tbody) return;

        // Compute % share based on max watts for the visual bar
        const maxW = Math.max(1, ...rooms.map(r => Number(r.total_watts) || 0));

        tbody.innerHTML = rooms.map((r) => {
            const watts = Number(r.total_watts) || 0;
            const pct = (watts / maxW) * 100;
            return `
                <tr data-room="${escapeHtml(r.room)}">
                    <td>
                        <div class="fw-semibold">${escapeHtml(r.room)}</div>
                        <div class="text-secondary small">${escapeHtml(r.devices_on + r.devices_off)} devices</div>
                    </td>
                    <td class="text-end">
                        <div class="fw-bold">${fmtNum(watts, 1)} <span class="text-secondary small">W</span></div>
                        <div class="summary-bar mt-1" aria-hidden="true">
                            <span style="width: ${pct.toFixed(2)}%"></span>
                        </div>
                    </td>
                    <td class="text-end"><span class="status-badge on">${fmtInt(r.devices_on)}</span></td>
                    <td class="text-end"><span class="status-badge off">${fmtInt(r.devices_off)}</span></td>
                </tr>
            `;
        }).join("");

        // remember highest watt room for quick lookup
        rooms.forEach((r) => {
            const tr = tbody.querySelector(`tr[data-room="${cssEscape(r.room)}"]`);
            if (tr) flashRow(tr);
        });
    };

    const cssEscape = (s) => {
        if (window.CSS && CSS.escape) return CSS.escape(s);
        return String(s).replace(/["\\]/g, "\\$&");
    };

    const updateRoom = (device) => {
        if (!device) return;
        const room = device.room;
        const tbody = $("rooms-body");
        if (!tbody) return;
        const tr = tbody.querySelector(`tr[data-room="${cssEscape(room)}"]`);
        if (!tr) {
            // We don't have this room yet; a full snapshot will arrive soon
            return;
        }
        // The single-device event only has this device; full counts come from snapshot.
        // We still update the row's power bar roughly:
        const bar = tr.querySelector(".summary-bar > span");
        if (bar && device.power != null) {
            const watts = Number(device.power) || 0;
            // Without recomputing the max, just scale relative to a sensible cap.
            const cap = Math.max(watts, 200);
            bar.style.width = ((watts / cap) * 100).toFixed(1) + "%";
        }
        flashRow(tr);
    };

    // ----------------------------- Devices panel ---------------------------
    const renderDevices = (devices) => {
        const list = $("devices-list");
        if (!list || !Array.isArray(devices)) return;
        if (!devices.length) {
            list.innerHTML = `
                <div class="alert-stream">
                    <li class="empty-state">
                        <i class="bi bi-inboxes"></i>
                        <div>No devices registered yet.</div>
                    </li>
                </div>`;
            return;
        }
        const html = devices.map((d) => {
            const on = (d.status || "").toUpperCase() === "ON";
            const icon = (d.type || "").toLowerCase() === "fan" ? "bi-fan" : "bi-lightbulb";
            return `
                <div class="device-card ${on ? "is-on" : "is-off"}" data-device-id="${escapeHtml(d.id)}">
                    <div>
                        <div class="device-name">
                            <i class="bi ${icon} me-2"></i>${escapeHtml(d.name)}
                        </div>
                        <div class="device-meta">${escapeHtml(d.room)} · ${escapeHtml(d.type)}</div>
                    </div>
                    <div class="text-end">
                        <span class="status-badge ${on ? "on" : "off"}">${on ? "ON" : "OFF"}</span>
                        <div class="small text-secondary mt-1">${fmtNum(d.power, 1)} W</div>
                    </div>
                </div>
            `;
        }).join("");
        list.innerHTML = `<div class="device-grid">${html}</div>`;
    };

    const updateDeviceCard = (device) => {
        if (!device || device.id == null) return;
        const card = document.querySelector(`.device-card[data-device-id="${cssEscape(String(device.id))}"]`);
        if (!card) return;
        const on = (device.status || "").toUpperCase() === "ON";
        card.classList.toggle("is-on", on);
        card.classList.toggle("is-off", !on);
        card.style.animation = "none";
        void card.offsetWidth;
        card.style.animation = "fade-in 0.45s ease-out";
        const badge = card.querySelector(".status-badge");
        if (badge) {
            badge.classList.toggle("on", on);
            badge.classList.toggle("off", !on);
            badge.textContent = on ? "ON" : "OFF";
        }
        const powerEl = card.querySelector(".text-end .small");
        if (powerEl && device.power != null) {
            powerEl.textContent = fmtNum(device.power, 1) + " W";
        }
    };

    // ----------------------------- Live devices panel (grouped by room) -----
    // Room order = canonical display order. Anything else (e.g. ad-hoc room
    // names) is appended alphabetically at the end.
    const ROOM_ORDER = ["Drawing Room", "Work Room 1", "Work Room 2"];

    const sortRooms = (names) => {
        const set = new Set(names);
        const ordered = ROOM_ORDER.filter((r) => set.has(r));
        const extras = Array.from(set).filter((r) => !ROOM_ORDER.includes(r))
            .sort((a, b) => a.localeCompare(b));
        return ordered.concat(extras);
    };

    const iconForType = (type) => {
        const t = (type || "").toLowerCase();
        if (t === "fan") return "bi-fan";
        if (t === "light") return "bi-lightbulb";
        return "bi-cpu";
    };

    const renderDevicePill = (d) => {
        const on = (d.status || "").toUpperCase() === "ON";
        const power = (d.power != null && d.power !== "") ? Number(d.power) : 0;
        return `
            <div class="device-pill ${on ? "is-on" : "is-off"}"
                 data-device-id="${escapeHtml(d.id)}"
                 data-room="${escapeHtml(d.room || "")}"
                 data-type="${escapeHtml(d.type || "")}">
                <div class="device-pill-main">
                    <div class="device-pill-name">
                        <i class="bi ${iconForType(d.type)}"></i>
                        ${escapeHtml(d.name || "—")}
                    </div>
                    <div class="device-pill-meta">
                        <span class="meta-item">
                            <i class="bi bi-lightning-charge"></i>
                            <span class="js-power">${fmtNum(power, 1)} W</span>
                        </span>
                        <span class="meta-item">
                            <i class="bi bi-clock-history"></i>
                            <span class="js-last">${escapeHtml(fmtTime(d.last_changed))}</span>
                        </span>
                    </div>
                </div>
                <div class="device-pill-status">
                    <span class="status-badge js-badge ${on ? "on" : "off"}">${on ? "ON" : "OFF"}</span>
                </div>
            </div>
        `;
    };

    const renderRoomCard = (room, devices, accentIndex) => {
        const fans = devices.filter((d) => (d.type || "").toLowerCase() === "fan");
        const lights = devices.filter((d) => (d.type || "").toLowerCase() === "light");
        const onCount = devices.filter((d) => (d.status || "").toUpperCase() === "ON").length;
        const totalPower = devices.reduce(
            (acc, d) => acc + (Number(d.power) || 0),
            0
        );
        const onDotClass = onCount > 0 ? "" : "is-zero";

        return `
            <div class="room-card accent-${accentIndex % 6}"
                 data-room="${escapeHtml(room)}">
                <div class="room-card-header">
                    <h6 class="room-card-title">
                        <i class="bi bi-door-open"></i>${escapeHtml(room)}
                    </h6>
                    <div class="room-card-summary">
                        <span class="dot ${onDotClass}"></span>
                        <span><span class="js-room-on">${onCount}</span>/${devices.length} ON · ${fmtNum(totalPower, 0)} W</span>
                    </div>
                </div>

                <div class="room-card-group">
                    <div class="room-card-group-label">
                        <i class="bi bi-fan"></i>Fans · <span class="js-fan-count">${fans.length}</span>
                    </div>
                    ${fans.map(renderDevicePill).join("") || emptySlot("Fan")}
                </div>

                <div class="room-card-group">
                    <div class="room-card-group-label">
                        <i class="bi bi-lightbulb"></i>Lights · <span class="js-light-count">${lights.length}</span>
                    </div>
                    ${lights.map(renderDevicePill).join("") || emptySlot("Light")}
                </div>
            </div>
        `;
    };

    const emptySlot = (kind) => `
        <div class="device-pill is-off">
            <div class="device-pill-main">
                <div class="device-pill-name text-secondary">
                    <i class="bi bi-dash-circle"></i>No ${kind.toLowerCase()} registered
                </div>
            </div>
            <div class="device-pill-status">
                <span class="status-badge off">—</span>
            </div>
        </div>
    `;

    const renderLiveDevicePanel = (devices) => {
        const grid = $("room-grid");
        const empty = $("live-devices-empty");
        const totalBadge = $("live-devices-total");
        if (!grid) return;
        const list = Array.isArray(devices) ? devices : [];

        if (totalBadge) totalBadge.textContent = list.length;

        if (!list.length) {
            grid.innerHTML = "";
            if (empty) empty.classList.remove("d-none");
            return;
        }
        if (empty) empty.classList.add("d-none");

        // Group by room while preserving canonical room order.
        const grouped = {};
        list.forEach((d) => {
            const r = d.room || "Unknown";
            (grouped[r] = grouped[r] || []).push(d);
        });
        const rooms = sortRooms(Object.keys(grouped));

        grid.innerHTML = rooms
            .map((room, idx) => renderRoomCard(room, grouped[room], idx))
            .join("");
    };

    const recomputeRoomSummary = (roomCard) => {
        if (!roomCard) return;
        const pills = roomCard.querySelectorAll(".device-pill[data-device-id]");
        let onCount = 0;
        let totalPower = 0;
        pills.forEach((p) => {
            if (p.classList.contains("is-on")) onCount += 1;
            const powerEl = p.querySelector(".js-power");
            if (powerEl) {
                const w = parseFloat((powerEl.textContent || "").replace(/[^0-9.\-]/g, ""));
                if (Number.isFinite(w)) totalPower += w;
            }
        });
        const onSpan = roomCard.querySelector(".js-room-on");
        const dot = roomCard.querySelector(".room-card-summary .dot");
        const summaryText = roomCard.querySelector(".room-card-summary > span:last-child");
        if (onSpan) onSpan.textContent = onCount;
        if (dot) dot.classList.toggle("is-zero", onCount === 0);
        if (summaryText) {
            summaryText.textContent = `${onCount}/${pills.length} ON · ${fmtNum(totalPower, 0)} W`;
        }
    };

    const updateLiveDevicePill = (device) => {
        if (!device || device.id == null || !device.room) return;
        const grid = $("room-grid");
        if (!grid) return;

        let pill = grid.querySelector(
            `.device-pill[data-device-id="${cssEscape(String(device.id))}"]`
        );

        // If the room doesn't exist yet (new room appeared) or device is
        // missing entirely, re-render the full panel from the latest snapshot.
        if (!pill) {
            renderLiveDevicePanel(window.__lastDeviceList || []);
            pill = grid.querySelector(
                `.device-pill[data-device-id="${cssEscape(String(device.id))}"]`
            );
            if (!pill) return;
        }

        const on = (device.status || "").toUpperCase() === "ON";
        const wasOn = pill.classList.contains("is-on");

        pill.classList.toggle("is-on", on);
        pill.classList.toggle("is-off", !on);

        const badge = pill.querySelector(".js-badge");
        if (badge) {
            badge.classList.toggle("on", on);
            badge.classList.toggle("off", !on);
            badge.textContent = on ? "ON" : "OFF";
        }

        if (device.power != null) {
            const powerEl = pill.querySelector(".js-power");
            if (powerEl) powerEl.textContent = fmtNum(Number(device.power), 1) + " W";
        }
        if (device.last_changed) {
            const lastEl = pill.querySelector(".js-last");
            if (lastEl) lastEl.textContent = fmtTime(device.last_changed);
        }

        // Flash animation reflects the new state.
        pill.classList.remove("flash", "flash-on", "flash-off");
        void pill.offsetWidth;
        pill.classList.add("flash", on ? "flash-on" : "flash-off");

        // Update the room summary line.
        const roomCard = pill.closest(".room-card");
        recomputeRoomSummary(roomCard);
    };

    // ----------------------------- Floor plan (top-view) ------------------
    // Maps each fan / light SVG slot declared in the template to a real
    // Device by matching room + type in DOM order. Since the seed migration
    // creates devices in a known order (Drawing Room → 2 fans, 3 lights;
    // Work Room 1 → 2 fans, 3 lights; Work Room 2 → 2 fans, 3 lights) we
    // match by position within (room, type) buckets. The function is
    // idempotent: re-running it just rewrites dataset.device-id.
    const FLOOR_PLAN_TYPE_ORDER = { Fan: 0, Light: 0 }; // no-op, used for clarity

    const renderFloorPlan = (devices) => {
        const svg = $("floorplan-svg");
        const totalBadge = $("floorplan-total");
        if (!svg) return;
        const list = Array.isArray(devices) ? devices : [];

        if (totalBadge) totalBadge.textContent = list.length;

        // Index devices by (room, position) so we can do stable slot matching
        // that survives device ordering changes (e.g. seed renames, name sorts).
        // Devices without a `position` field are not indexed here — they fall
        // through to the n-th fallback pass below.
        const byPosition = {};
        list.forEach((d) => {
            if (!d || !d.room || !d.position) return;
            const key = d.room + "|" + d.position;
            if (!byPosition[key]) byPosition[key] = [];
            byPosition[key].push(d);
        });
        const used = new WeakSet();

        // Pass 1 — match each slot to a device by (room, data-position).
        // Pass 2 — for any slot still unmatched, fall back to the legacy
        //          (room, type, n-th) cursor so devices without `position`
        //          still bind correctly.
        const cursor = {};
        const slots = Array.from(svg.querySelectorAll(
            ".fp-fan-pos[data-room], .fp-light-on-marker[data-room]"
        ));
        slots.forEach((slot) => {
            const room = slot.getAttribute("data-room");
            const type = slot.getAttribute("data-type");
            const position = slot.getAttribute("data-position");
            if (!room || !type) return;

            let candidate = null;

            // Pass 1: explicit (room, position) match.
            if (position) {
                const bucket = byPosition[room + "|" + position];
                if (bucket && bucket.length) {
                    const match = bucket.find((d) =>
                        d &&
                        ((d.type || "") + "").toLowerCase() === type.toLowerCase() &&
                        !used.has(d)
                    );
                    if (match) {
                        candidate = match;
                        used.add(match);
                    }
                }
            }

            // Pass 2: legacy (room, type, n-th) fallback.
            if (!candidate) {
                const key = room + "|" + type;
                cursor[key] = cursor[key] || 0;
                let nth = -1;
                for (let i = 0; i < list.length; i += 1) {
                    const d = list[i];
                    if (!d || used.has(d)) continue;
                    if ((d.room || "") !== room) continue;
                    if (((d.type || "") + "").toLowerCase() !== type.toLowerCase()) continue;
                    nth += 1;
                    if (nth === cursor[key]) { candidate = d; break; }
                }
                cursor[key] += 1;
                if (candidate) used.add(candidate);
            }

            if (candidate && candidate.id != null) {
                slot.setAttribute("data-device-id", String(candidate.id));
                slot.setAttribute("data-device-name", candidate.name || "");
                if (position) slot.setAttribute("data-position", position); // preserve template key
                updateFloorPlanSlot(slot, candidate);
            } else {
                slot.setAttribute("data-device-id", "");
                slot.setAttribute("data-device-name", "");
                slot.classList.remove("is-on", "is-off");
                slot.classList.add("is-off");
            }
        });
    };

    const updateFloorPlanSlot = (slot, device) => {
        if (!slot || !device) return;
        const on = (device.status || "").toUpperCase() === "ON";
        const wasOn = slot.classList.contains("is-on");
        slot.classList.toggle("is-on", on);
        slot.classList.toggle("is-off", !on);

        // Keep the SVG <title> in sync so hover tooltips show the live
        // device name and power draw. Falls back to a room+type label
        // when the API hasn't returned a name yet.
        const name = device.name || (slot.getAttribute("data-room") + " " + (slot.getAttribute("data-type") || ""));
        const watts = (device.power != null && device.power !== "") ? Number(device.power).toFixed(1) + " W" : "—";
        const stateText = on ? "ON" : "OFF";
        let titleEl = slot.querySelector("title");
        if (!titleEl) {
            titleEl = document.createElementNS("http://www.w3.org/2000/svg", "title");
            slot.insertBefore(titleEl, slot.firstChild);
        }
        titleEl.textContent = `${name} — ${stateText} · ${watts}`;

        // Brief flash on transition.
        slot.classList.remove("fp-flash");
        void slot.getBBox();
        slot.classList.add("fp-flash");
        if (wasOn !== on) {
            // No-op placeholder; animation handled by CSS class above.
        }
    };

    const updateFloorPlan = (device) => {
        if (!device || device.id == null) return;
        const svg = $("floorplan-svg");
        if (!svg) return;
        const idStr = String(device.id);
        const slot = svg.querySelector(
            `[data-device-id="${cssEscape(idStr)}"]`
        );
        if (!slot) {
            // Unknown device — try to remap if it's the first time we've seen one of this room/type.
            if (window.__lastDeviceList && Array.isArray(window.__lastDeviceList)) {
                renderFloorPlan(window.__lastDeviceList);
                return updateFloorPlan(device);
            }
            return;
        }
        updateFloorPlanSlot(slot, device);
    };

    const removeFromFloorPlan = (device) => {
        if (!device || device.id == null) return;
        const svg = $("floorplan-svg");
        if (!svg) return;
        const slot = svg.querySelector(
            `[data-device-id="${cssEscape(String(device.id))}"]`
        );
        if (!slot) return;
        slot.classList.remove("is-on");
        slot.classList.add("is-off");
    };

    // ----------------------------- History ---------------------------------
    let HISTORY_MAX = 0;

    const renderHistory = (history) => {
        if (!history || !Array.isArray(history.points)) return;
        const points = history.points.slice();
        HISTORY_MAX = Math.max(1, ...points.map(p => Number(p.energy_kwh) || 0));

        const body = $("history-body");
        if (!body) return;
        const todayIso = new Date().toISOString().slice(0, 10);

        body.innerHTML = points.map((p) => {
            const pct = ((Number(p.energy_kwh) || 0) / HISTORY_MAX) * 100;
            const isToday = p.date === todayIso;
            return `
                <div class="history-row ${isToday ? "is-today" : ""}">
                    <span class="h-date">${escapeHtml(fmtDate(p.date))}</span>
                    <div class="h-bar"><span style="width: ${pct.toFixed(2)}%"></span></div>
                    <span class="h-kwh">${fmtNum(p.energy_kwh, 2)} kWh</span>
                </div>
            `;
        }).join("");

        setText("history-total", fmtNum(history.total_kwh, 2));
        setText("history-average", fmtNum(history.average_kwh, 2));
        setText("history-window",
            `${fmtDate(history.window_start)} → ${fmtDate(history.window_end)}`);
    };

    const updateHistoryPoint = (energy) => {
        if (!energy || !energy.date) return;
        const rows = $$("#history-body .history-row");
        const todayIso = new Date().toISOString().slice(0, 10);
        let target = null;
        rows.forEach((row) => {
            const dateSpan = row.querySelector(".h-date");
            if (!dateSpan) return;
            if (dateSpan.textContent === fmtDate(energy.date)) {
                target = row;
            }
        });
        if (!target) {
            // re-render the whole history block — server is the source of truth
            return;
        }
        const kwh = Number(energy.energy_kwh) || 0;
        HISTORY_MAX = Math.max(HISTORY_MAX, kwh);
        const pct = (kwh / HISTORY_MAX) * 100;
        const bar = target.querySelector(".h-bar > span");
        const valEl = target.querySelector(".h-kwh");
        if (bar) bar.style.width = pct.toFixed(2) + "%";
        if (valEl) valEl.textContent = fmtNum(kwh, 2) + " kWh";
        if (energy.date === todayIso) target.classList.add("is-today");
    };

    // ----------------------------- Alerts ----------------------------------
    const ALERTS_LIMIT = 50;
    let activeAlertCount = 0;

    // Map a free-form severity string into one of the known buckets.
    // Falls back to "warning" so the panel keeps rendering even if the
    // server adds a new severity before the JS is refreshed.
    const normSeverity = (s) => {
        const v = (s == null ? "" : String(s)).toLowerCase();
        if (v === "info" || v === "warning" || v === "critical") return v;
        return "warning";
    };

    const severityIcon = (sev) => {
        switch (sev) {
            case "critical": return '<i class="bi bi-fire"></i>';
            case "info":     return '<i class="bi bi-info-circle-fill"></i>';
            default:         return '<i class="bi bi-exclamation-triangle-fill"></i>';
        }
    };

    // Strip the engine slug prefix (e.g. "[after_hours] ") from the message
    // so it reads naturally in the panel while still being available on the
    // row via the data-message attribute.
    const stripSlug = (msg) => {
        if (!msg) return "";
        const m = String(msg).match(/^\[[^\]]+\]\s*(.*)$/);
        return m ? m[1] : String(msg);
    };

    const renderAlertRow = (alert) => {
        if (!alert) return "";
        const sev = normSeverity(alert.severity);
        const isResolved = !!alert.resolved;
        const stateClass = isResolved ? "is-resolved" : "is-active";
        const ts = alert.timestamp || new Date().toISOString();
        const tsDisplay = fmtTime(ts);
        const tsIso = (() => {
            try { return new Date(ts).toISOString(); } catch (e) { return ""; }
        })();
        const tsTitle = (() => {
            try {
                return new Date(ts).toLocaleString([], {
                    month: "short", day: "numeric", year: "numeric",
                    hour: "2-digit", minute: "2-digit", second: "2-digit",
                });
            } catch (e) { return ts; }
        })();
        return `
            <tr class="alert-row sev-${sev} ${stateClass}"
                data-alert-id="${escapeHtml(alert.id != null ? String(alert.id) : "")}"
                data-severity="${sev}"
                data-resolved="${isResolved ? "true" : "false"}"
                data-timestamp="${escapeHtml(tsIso)}">
                <td class="col-state"><span class="alert-state-dot" aria-hidden="true"></span></td>
                <td class="col-severity">
                    <span class="severity-badge sev-${sev}">
                        ${severityIcon(sev)}${sev.charAt(0).toUpperCase() + sev.slice(1)}
                    </span>
                </td>
                <td class="col-room">
                    <span class="alert-room-pill">
                        <i class="bi bi-geo-alt me-1"></i>${escapeHtml(alert.room || "—")}
                    </span>
                </td>
                <td class="col-message">
                    <div class="alert-message-text">${escapeHtml(stripSlug(alert.message || ""))}</div>
                </td>
                <td class="col-time">
                    <time class="alert-time" datetime="${escapeHtml(tsIso)}" title="${escapeHtml(tsTitle)}">
                        <i class="bi bi-clock me-1"></i>${escapeHtml(tsDisplay)}
                    </time>
                    <span class="alert-status status-badge ${isResolved ? "off" : "on"}">
                        ${isResolved ? "Resolved" : "Active"}
                    </span>
                </td>
            </tr>
        `;
    };

    const renderAlerts = (alerts) => {
        const stream = $("alert-stream");
        if (!stream) return;
        if (!Array.isArray(alerts) || !alerts.length) {
            stream.innerHTML = `
                <tr class="alerts-empty">
                    <td colspan="5">
                        <div class="empty-state">
                            <i class="bi bi-check-circle"></i>
                            <div>No alerts — everything looks good.</div>
                        </div>
                    </td>
                </tr>`;
            activeAlertCount = 0;
            updateActiveAlerts(0);
            return;
        }
        // Newest first
        const sorted = alerts.slice().sort((a, b) => {
            const ta = a.timestamp ? new Date(a.timestamp).getTime() : 0;
            const tb = b.timestamp ? new Date(b.timestamp).getTime() : 0;
            return tb - ta;
        });
        activeAlertCount = sorted.filter(a => !a.resolved).length;
        stream.innerHTML = sorted.map(renderAlertRow).join("");
        updateActiveAlerts(activeAlertCount);
    };

    const prependAlert = (alert) => {
        if (!alert) return;
        const stream = $("alert-stream");
        if (!stream) return;

        // Drop the empty-state row before prepending so the new alert lands
        // at the top of the table body.
        const empty = stream.querySelector(".alerts-empty");
        if (empty) empty.remove();

        const wrapper = document.createElement("tbody");
        wrapper.innerHTML = renderAlertRow(alert).trim();
        const node = wrapper.firstElementChild;
        if (!node) return;
        stream.prepend(node);

        // Flash highlight when the alert first arrives.
        requestAnimationFrame(() => {
            node.classList.add("flash-new");
            setTimeout(() => node.classList.remove("flash-new"), 1400);
        });

        // Trim list length so we don't grow unbounded.
        const rows = $$("#alert-stream > tr.alert-row");
        if (rows.length > ALERTS_LIMIT) {
            rows.slice(ALERTS_LIMIT).forEach((n) => n.remove());
        }
        if (!alert.resolved) {
            activeAlertCount += 1;
            updateActiveAlerts(activeAlertCount);
        }
    };

    const markAlertResolved = (alert) => {
        if (!alert || alert.id == null) return;
        const row = document.querySelector(
            `#alert-stream tr.alert-row[data-alert-id="${cssEscape(String(alert.id))}"]`
        );
        if (row) {
            row.classList.remove("is-active");
            row.classList.add("is-resolved");
            row.setAttribute("data-resolved", "true");
            const statusBadge = row.querySelector(".alert-status");
            if (statusBadge) {
                statusBadge.classList.remove("on");
                statusBadge.classList.add("off");
                statusBadge.textContent = "Resolved";
            }
        }
        activeAlertCount = Math.max(0, activeAlertCount - 1);
        updateActiveAlerts(activeAlertCount);
    };

    // ----------------------------- Apply snapshot --------------------------
    const applySnapshot = (snap) => {
        if (!snap) return;
        if (snap.total_watts != null) updateTotalPower(snap.total_watts);
        if (snap.today_kwh != null) updateTodayKwh(snap.today_kwh, snap.today_date);
        if (snap.device_counts) updateDeviceCounts(snap.device_counts);
        if (Array.isArray(snap.room_breakdown)) renderRooms(snap.room_breakdown);
        if (snap.generated_at) {
            setText("generatedAtValue", fmtTime(snap.generated_at));
            setText("generated-at", fmtTime(snap.generated_at));
        }
    };

    // ----------------------------- Payload dispatcher ----------------------
    const handle = (payload) => {
        if (!payload || typeof payload !== "object") return;
        switch (payload.type) {
            case "bootstrap":
                applySnapshot(payload.snapshot);
                if (Array.isArray(payload.devices)) {
                    renderDevices(payload.devices);
                    window.__lastDeviceList = payload.devices;
                    renderLiveDevicePanel(payload.devices);
                    renderFloorPlan(payload.devices);
                }
                if (Array.isArray(payload.alerts)) renderAlerts(payload.alerts);
                else renderAlerts([]);
                if (payload.history) renderHistory(payload.history);
                break;
            case "power":
            case "power_update":
                applySnapshot(payload.snapshot);
                break;
            case "device":
            case "device_update":
                updateDeviceCard(payload.device);
                updateRoom(payload.device);
                updateLiveDevicePill(payload.device);
                updateFloorPlan(payload.device);
                break;
            case "device_snapshot":
                renderDevices(payload.devices || []);
                window.__lastDeviceList = payload.devices || [];
                renderLiveDevicePanel(window.__lastDeviceList);
                renderFloorPlan(window.__lastDeviceList);
                break;
            case "device_deleted":
                updateDeviceCard({ ...(payload.device || {}), status: "DELETED" });
                removeFromFloorPlan(payload.device);
                // Drop deleted device from cached list and re-render.
                if (payload.device && payload.device.id != null) {
                    const before = (window.__lastDeviceList || []).length;
                    window.__lastDeviceList = (window.__lastDeviceList || [])
                        .filter((d) => String(d.id) !== String(payload.device.id));
                    if (window.__lastDeviceList.length !== before) {
                        renderLiveDevicePanel(window.__lastDeviceList);
                        renderFloorPlan(window.__lastDeviceList);
                    }
                }
                break;
            case "alert":
            case "alert_update":
                prependAlert(payload.alert);
                break;
            case "alert_resolved":
                markAlertResolved(payload.alert);
                break;
            case "energy_usage":
            case "energy_usage_update":
                if (payload.energy_usage) updateHistoryPoint(payload.energy_usage);
                break;
            default:
                break;
        }
    };

    // ----------------------------- Sidebar toggle --------------------------
    const initSidebar = () => {
        const sidebar = $("appSidebar");
        const backdrop = $("sidebarBackdrop");
        const openMobile = () => {
            if (!sidebar) return;
            sidebar.classList.add("show");
            backdrop && backdrop.classList.add("show");
            document.body.classList.add("sidebar-open");
        };
        const closeMobile = () => {
            if (!sidebar) return;
            sidebar.classList.remove("show");
            backdrop && backdrop.classList.remove("show");
            document.body.classList.remove("sidebar-open");
        };
        $("sidebarToggleMobile") && $("sidebarToggleMobile").addEventListener("click", openMobile);
        $("sidebarCloseMobile") && $("sidebarCloseMobile").addEventListener("click", closeMobile);
        backdrop && backdrop.addEventListener("click", closeMobile);

        // Smooth scroll for in-page nav links
        $$(".sidebar-nav .nav-link, .navbar a[href^='#']").forEach((a) => {
            a.addEventListener("click", (ev) => {
                const href = a.getAttribute("href") || "";
                if (href.startsWith("#")) {
                    const target = document.querySelector(href);
                    if (target) {
                        ev.preventDefault();
                        target.scrollIntoView({ behavior: "smooth", block: "start" });
                        closeMobile();
                    }
                }
            });
        });
    };

    // ----------------------------- WebSocket with backoff ------------------
    let socket = null;
    let backoff = 1000;
    const MAX_BACKOFF = 15000;

    const connect = () => {
        if (typeof WebSocket === "undefined") {
            setConnState("retrying", "Browser does not support WebSockets");
            return;
        }
        setConnState("connecting", "Connecting…");
        try {
            socket = new WebSocket(WS_URL);
        } catch (err) {
            console.error("WebSocket construction failed:", err);
            setConnState("retrying", "Retrying…");
            scheduleReconnect();
            return;
        }

        socket.addEventListener("open", () => {
            backoff = 1000;
            setConnState("live", "Live — streaming updates");
        });

        socket.addEventListener("message", (ev) => {
            let data = null;
            try { data = JSON.parse(ev.data); }
            catch (err) { console.warn("Bad payload:", err); return; }
            try { handle(data); }
            catch (err) { console.error("Handler error:", err); }
        });

        socket.addEventListener("close", () => {
            setConnState("retrying", "Reconnecting…");
            scheduleReconnect();
        });

        socket.addEventListener("error", () => {
            try { socket && socket.close(); } catch (e) { /* ignore */ }
        });
    };

    const scheduleReconnect = () => {
        const wait = backoff;
        setTimeout(connect, wait);
        backoff = Math.min(backoff * 2, MAX_BACKOFF);
    };

    // ----------------------------- Page lifecycle --------------------------
    document.addEventListener("DOMContentLoaded", () => {
        initSidebar();
        setConnState("connecting", "Connecting…");
        connect();

        // Toolbar: "Refresh now" button hits the snapshot endpoint via socket restart
        const refreshBtn = $("refresh-now");
        if (refreshBtn) {
            refreshBtn.addEventListener("click", (ev) => {
                ev.preventDefault();
                if (socket && socket.readyState === 1) {
                    try { socket.close(); } catch (e) {}
                }
                backoff = 1000;
                connect();
            });
        }
    });

    // =============================================================
    //   Live Power Widgets (Chart.js)
    //
    //   Three charts driven by the same WebSocket as the rest of the
    //   dashboard:
    //
    //     1. Current power  – rolling sparkline of total watts.
    //     2. Per-room power – bar chart of per-room watts.
    //     3. Historical     – line chart of kWh per day.
    //
    //   The module hooks into `handle()` via a small dispatcher so it
    //   reacts to the same payloads already defined above
    //   (`bootstrap`, `power`/`power_update`, `energy_usage`,
    //   `device_snapshot`). It keeps its own state and DOM nodes
    //   to avoid entangling with the existing renderers.
    // =============================================================
    (function () {
        "use strict";

        // ----------------------------- Chart.js global defaults -----
        const WIDGET_COLORS = {
            primary: "#3b82f6",
            indigo:  "#6366f1",
            cyan:    "#06b6d4",
            emerald: "#10b981",
            amber:   "#f59e0b",
            red:     "#ef4444",
            pink:    "#ec4899",
            violet:  "#8b5cf6",
            teal:    "#14b8a6",
            grid:    "rgba(255, 255, 255, 0.06)",
            text:    "rgba(230, 237, 243, 0.85)",
            textDim: "rgba(154, 166, 178, 0.85)"
        };

        const PALETTE = [
            WIDGET_COLORS.primary, WIDGET_COLORS.indigo, WIDGET_COLORS.cyan,
            WIDGET_COLORS.emerald, WIDGET_COLORS.amber, WIDGET_COLORS.red,
            WIDGET_COLORS.pink,    WIDGET_COLORS.violet, WIDGET_COLORS.teal
        ];

        const applyChartDefaults = () => {
            if (!window.Chart) return;
            const C = window.Chart;
            C.defaults.color = WIDGET_COLORS.text;
            C.defaults.font.family = "system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif";
            C.defaults.font.size = 11;
            C.defaults.animation = { duration: 350, easing: "easeOutQuart" };
            C.defaults.elements.line.borderWidth = 2;
            C.defaults.elements.point.radius = 0;
            C.defaults.elements.point.hoverRadius = 4;
            C.defaults.elements.bar.borderRadius = 6;
            C.defaults.elements.bar.borderSkipped = false;
            C.defaults.plugins.legend.labels.color = WIDGET_COLORS.text;
            C.defaults.plugins.tooltip.backgroundColor = "rgba(15, 22, 33, 0.95)";
            C.defaults.plugins.tooltip.titleColor = WIDGET_COLORS.text;
            C.defaults.plugins.tooltip.bodyColor = WIDGET_COLORS.text;
            C.defaults.plugins.tooltip.padding = 10;
            C.defaults.plugins.tooltip.cornerRadius = 8;
            C.defaults.plugins.tooltip.boxPadding = 4;
        };

        // ----------------------------- State ------------------------
        const state = {
            currentChart: null,
            roomChart:    null,
            historyChart: null,
            spark:        { labels: [], values: [] },  // rolling window
            sparkMaxPoints: 60,
            sparkMax: 0,
            lastTotalWatts: 0,
            lastHistory: null,
            initialised: false,
            starting: false,
        };

        const $ = (id) => document.getElementById(id);

        const fmtNum = (v, digits) => {
            if (v === null || v === undefined || v === "") return "—";
            const n = Number(v);
            if (!Number.isFinite(n)) return String(v);
            return n.toFixed(digits != null ? digits : 2);
        };

        const cssEscape = (s) => {
            if (window.CSS && CSS.escape) return CSS.escape(s);
            return String(s).replace(/["\\]/g, "\\$&");
        };

        const showOverlay = (el, show) => {
            if (!el) return;
            el.classList.toggle("d-none", !show);
        };

        // ----------------------------- Chart builders ---------------
        const buildCurrentChart = () => {
            const ctx = $("chart-current-power");
            if (!ctx || !window.Chart) return null;
            const gradient = ctx.getContext("2d").createLinearGradient(0, 0, 0, 220);
            gradient.addColorStop(0, "rgba(59, 130, 246, 0.45)");
            gradient.addColorStop(1, "rgba(59, 130, 246, 0.02)");

            return new window.Chart(ctx, {
                type: "line",
                data: {
                    labels: state.spark.labels.slice(),
                    datasets: [{
                        label: "Watts",
                        data: state.spark.values.slice(),
                        borderColor: WIDGET_COLORS.primary,
                        backgroundColor: gradient,
                        fill: true,
                        tension: 0.35,
                        pointBackgroundColor: WIDGET_COLORS.primary,
                    }]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    interaction: { mode: "index", intersect: false },
                    scales: {
                        x: {
                            ticks: {
                                color: WIDGET_COLORS.textDim,
                                maxRotation: 0,
                                autoSkip: true,
                                maxTicksLimit: 6,
                            },
                            grid: { color: WIDGET_COLORS.grid, drawBorder: false },
                        },
                        y: {
                            beginAtZero: true,
                            ticks: {
                                color: WIDGET_COLORS.textDim,
                                callback: (v) => `${v} W`,
                            },
                            grid: { color: WIDGET_COLORS.grid, drawBorder: false },
                        }
                    },
                    plugins: {
                        legend: { display: false },
                        tooltip: {
                            callbacks: {
                                label: (ctx) => `${fmtNum(ctx.parsed.y, 0)} W`
                            }
                        }
                    }
                }
            });
        };

        const buildRoomChart = (rooms) => {
            const ctx = $("chart-room-power");
            if (!ctx || !window.Chart) return null;
            const labels = rooms.map((r) => r.room);
            const values = rooms.map((r) => Number(r.total_watts) || 0);
            const colors = labels.map((_, i) => PALETTE[i % PALETTE.length]);
            const totalBadge = $("widget-rooms-total");
            const sum = values.reduce((a, b) => a + b, 0);
            if (totalBadge) totalBadge.textContent = fmtNum(sum, 0);

            return new window.Chart(ctx, {
                type: "bar",
                data: {
                    labels,
                    datasets: [{
                        label: "Watts",
                        data: values,
                        backgroundColor: colors.map((c) => c + "cc"),
                        borderColor: colors,
                        borderWidth: 1.5,
                    }]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    indexAxis: "y",
                    scales: {
                        x: {
                            beginAtZero: true,
                            ticks: {
                                color: WIDGET_COLORS.textDim,
                                callback: (v) => `${v} W`,
                            },
                            grid: { color: WIDGET_COLORS.grid, drawBorder: false },
                        },
                        y: {
                            ticks: { color: WIDGET_COLORS.textDim },
                            grid: { display: false, drawBorder: false },
                        }
                    },
                    plugins: {
                        legend: { display: false },
                        tooltip: {
                            callbacks: {
                                label: (ctx) => `${ctx.label}: ${fmtNum(ctx.parsed.x, 1)} W`
                            }
                        }
                    }
                }
            });
        };

        const buildHistoryChart = (history) => {
            const ctx = $("chart-historical-usage");
            if (!ctx || !window.Chart) return null;
            const labels = history.points.map((p) => {
                const d = new Date(p.date + "T00:00:00");
                return d.toLocaleDateString([], { month: "short", day: "numeric" });
            });
            const values = history.points.map((p) => Number(p.energy_kwh) || 0);
            const totalEl = $("widget-history-total");
            const avgEl   = $("widget-history-avg");
            const winEl   = $("widget-history-window");
            if (totalEl) totalEl.textContent = fmtNum(history.total_kwh, 2);
            if (avgEl)   avgEl.textContent   = fmtNum(history.average_kwh, 2);
            if (winEl) {
                const start = new Date(history.window_start + "T00:00:00");
                const end   = new Date(history.window_end   + "T00:00:00");
                const opt   = { month: "short", day: "numeric" };
                winEl.textContent =
                    `${start.toLocaleDateString([], opt)} – ${end.toLocaleDateString([], opt)}`;
            }

            const gradient = ctx.getContext("2d").createLinearGradient(0, 0, 0, 120);
            gradient.addColorStop(0, "rgba(16, 185, 129, 0.5)");
            gradient.addColorStop(1, "rgba(16, 185, 129, 0.04)");

            return new window.Chart(ctx, {
                type: "line",
                data: {
                    labels,
                    datasets: [{
                        label: "kWh",
                        data: values,
                        borderColor: WIDGET_COLORS.emerald,
                        backgroundColor: gradient,
                        fill: true,
                        tension: 0.35,
                    }]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    scales: {
                        x: {
                            ticks: {
                                color: WIDGET_COLORS.textDim,
                                maxRotation: 0,
                                autoSkip: true,
                                maxTicksLimit: history.points.length,
                            },
                            grid: { color: WIDGET_COLORS.grid, drawBorder: false },
                        },
                        y: {
                            beginAtZero: true,
                            ticks: {
                                color: WIDGET_COLORS.textDim,
                                callback: (v) => `${v} kWh`,
                            },
                            grid: { color: WIDGET_COLORS.grid, drawBorder: false },
                        }
                    },
                    plugins: {
                        legend: { display: false },
                        tooltip: {
                            callbacks: {
                                label: (ctx) => `${fmtNum(ctx.parsed.y, 2)} kWh`
                            }
                        }
                    }
                }
            });
        };

        // ----------------------------- Updaters ----------------------
        const pushSparkSample = (watts) => {
            if (watts == null || !Number.isFinite(Number(watts))) return;
            const value = Number(watts);
            const now = new Date();
            const label = now.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
            state.spark.labels.push(label);
            state.spark.values.push(value);
            if (state.spark.labels.length > state.sparkMaxPoints) {
                state.spark.labels.splice(0, state.spark.labels.length - state.sparkMaxPoints);
                state.spark.values.splice(0, state.spark.values.length - state.sparkMaxPoints);
            }
            state.sparkMax = Math.max(state.sparkMax, value, 1);
            if (!state.currentChart) {
                state.currentChart = buildCurrentChart();
                showOverlay($("widget-current-empty"), false);
            }
            if (state.currentChart) {
                state.currentChart.data.labels = state.spark.labels.slice();
                state.currentChart.data.datasets[0].data = state.spark.values.slice();
                state.currentChart.options.scales.y.suggestedMax = state.sparkMax * 1.15;
                state.currentChart.update("none");
            }
            const valueEl = $("widget-current-value");
            if (valueEl) valueEl.textContent = fmtNum(value, 0);
        };

        const updateRoomChart = (rooms) => {
            if (!Array.isArray(rooms)) return;
            if (!rooms.length) {
                showOverlay($("widget-rooms-empty"), true);
                return;
            }
            showOverlay($("widget-rooms-empty"), false);
            if (!state.roomChart) {
                state.roomChart = buildRoomChart(rooms);
                return;
            }
            state.roomChart.data.labels = rooms.map((r) => r.room);
            state.roomChart.data.datasets[0].data = rooms.map((r) => Number(r.total_watts) || 0);
            const total = rooms.reduce((acc, r) => acc + (Number(r.total_watts) || 0), 0);
            const totalEl = $("widget-rooms-total");
            if (totalEl) totalEl.textContent = fmtNum(total, 0);
            state.roomChart.update();
        };

        const updateHistoryChart = (history) => {
            if (!history || !Array.isArray(history.points) || !history.points.length) {
                showOverlay($("widget-history-empty"), true);
                return;
            }
            state.lastHistory = history;
            showOverlay($("widget-history-empty"), false);
            if (!state.historyChart) {
                state.historyChart = buildHistoryChart(history);
                return;
            }
            const labels = history.points.map((p) => {
                const d = new Date(p.date + "T00:00:00");
                return d.toLocaleDateString([], { month: "short", day: "numeric" });
            });
            const values = history.points.map((p) => Number(p.energy_kwh) || 0);
            state.historyChart.data.labels = labels;
            state.historyChart.data.datasets[0].data = values;
            const totalEl = $("widget-history-total");
            const avgEl   = $("widget-history-avg");
            const winEl   = $("widget-history-window");
            if (totalEl) totalEl.textContent = fmtNum(history.total_kwh, 2);
            if (avgEl)   avgEl.textContent   = fmtNum(history.average_kwh, 2);
            if (winEl) {
                const start = new Date(history.window_start + "T00:00:00");
                const end   = new Date(history.window_end   + "T00:00:00");
                const opt   = { month: "short", day: "numeric" };
                winEl.textContent =
                    `${start.toLocaleDateString([], opt)} – ${end.toLocaleDateString([], opt)}`;
            }
            state.historyChart.update();
        };

        // ----------------------------- Payload handlers -------------
        const onSnapshot = (snap) => {
            if (!snap) return;
            const total = Number(snap.total_watts);
            if (Number.isFinite(total)) {
                state.lastTotalWatts = total;
                pushSparkSample(total);
            }
            if (Array.isArray(snap.room_breakdown)) {
                updateRoomChart(snap.room_breakdown);
            }
        };

        const onHistory = (history) => updateHistoryChart(history);

        // The dispatcher translates WS payload types into widget calls.
        const dispatch = (payload) => {
            if (!payload || typeof payload !== "object") return;
            switch (payload.type) {
                case "bootstrap":
                    onSnapshot(payload.snapshot);
                    if (payload.history) onHistory(payload.history);
                    break;
                case "power":
                case "power_update":
                    onSnapshot(payload.snapshot);
                    if (payload.energy_usage && payload.energy_usage.date) {
                        // Patch the existing history point for today in place
                        const today = new Date().toISOString().slice(0, 10);
                        if (payload.energy_usage.date === today && state.lastHistory) {
                            const points = state.lastHistory.points.slice();
                            const idx = points.findIndex((p) => p.date === today);
                            if (idx >= 0) {
                                points[idx] = {
                                    date: today,
                                    energy_kwh: Number(payload.energy_usage.energy_kwh) || 0
                                };
                                state.lastHistory = { ...state.lastHistory, points };
                                updateHistoryChart(state.lastHistory);
                            }
                        }
                    }
                    break;
                case "device_snapshot":
                    // Per-room totals are also derivable here; rebuild from snapshot
                    if (Array.isArray(payload.devices)) {
                        const grouped = {};
                        payload.devices.forEach((d) => {
                            const r = d.room || "Unknown";
                            grouped[r] = grouped[r] || { room: r, total_watts: 0, devices_on: 0, devices_off: 0 };
                            if ((d.status || "").toUpperCase() === "ON") {
                                grouped[r].total_watts += Number(d.power) || 0;
                                grouped[r].devices_on += 1;
                            } else {
                                grouped[r].devices_off += 1;
                            }
                        });
                        updateRoomChart(Object.values(grouped));
                    }
                    break;
                case "device":
                case "device_update":
                    // A single device event is already reflected in the next
                    // `power_update` snapshot, so no immediate redraw is
                    // required here. Keep the hook in case a future change
                    // ships room_breakdown alongside the device event.
                    break;
                case "energy_usage":
                case "energy_usage_update":
                    if (payload.energy_usage && state.lastHistory) {
                        const today = new Date().toISOString().slice(0, 10);
                        if (payload.energy_usage.date === today) {
                            const points = state.lastHistory.points.slice();
                            const idx = points.findIndex((p) => p.date === today);
                            if (idx >= 0) {
                                points[idx] = {
                                    date: today,
                                    energy_kwh: Number(payload.energy_usage.energy_kwh) || 0
                                };
                                state.lastHistory = { ...state.lastHistory, points };
                                updateHistoryChart(state.lastHistory);
                            }
                        }
                    }
                    break;
                default:
                    break;
            }
        };

        // Hook into the parent module's `handle()` pipeline. We monkey-patch
        // once on init: keep the original handler and call it after our
        // dispatcher so widget updates never block the existing renderers.
        const hookIntoDispatcher = () => {
            const MONITOR = window.OFFICE_MONITOR;
            if (!MONITOR || typeof MONITOR.handle !== "function") return false;
            const originalHandle = MONITOR.handle;
            MONITOR.handle = function (payload) {
                try { originalHandle(payload); } catch (e) { /* ignore */ }
                try { dispatch(payload); } catch (err) {
                    console.error("Widget dispatcher error:", err);
                }
                return MONITOR;
            };
            return true;
        };

        // ----------------------------- Public API -------------------
        const init = () => {
            if (state.initialised || state.starting) return;
            if (!document.getElementById("chart-current-power")) return;
            if (!window.Chart) {
                // Chart.js hasn't loaded yet — try again on next tick.
                state.starting = true;
                setTimeout(() => { state.starting = false; init(); }, 200);
                return;
            }
            applyChartDefaults();
            hookIntoDispatcher();

            // Seed the rolling window with the value rendered server-side so
            // the chart isn't empty on first paint.
            const initialTotal = parseFloat(
                (document.getElementById("total-watts") || {}).textContent || "0"
            ) || 0;
            if (initialTotal > 0) {
                state.lastTotalWatts = initialTotal;
                pushSparkSample(initialTotal);
            }

            const initialRooms = Array.from(
                document.querySelectorAll("#rooms-body tr[data-room]")
            ).map((tr) => {
                const room = tr.getAttribute("data-room") || "";
                const wattsEl = tr.querySelector("td:nth-child(2) .fw-bold");
                const watts = parseFloat(
                    (wattsEl ? wattsEl.textContent : "0").replace(/[^0-9.\-]/g, "")
                ) || 0;
                const on = parseInt(
                    (tr.querySelector("td:nth-child(3) .status-badge") || {}).textContent || "0", 10
                ) || 0;
                const off = parseInt(
                    (tr.querySelector("td:nth-child(4) .status-badge") || {}).textContent || "0", 10
                ) || 0;
                return { room, total_watts: watts, devices_on: on, devices_off: off };
            }).filter((r) => r.room);
            if (initialRooms.length) updateRoomChart(initialRooms);

            const initialHistoryPoints = Array.from(
                document.querySelectorAll("#history-body .history-row")
            ).map((row) => {
                const date = row.querySelector(".h-date");
                const kwh  = row.querySelector(".h-kwh");
                const rawDate = (date ? date.getAttribute("data-date") : "") ||
                                (date ? date.textContent : "");
                const numKwh = parseFloat(
                    (kwh ? kwh.textContent : "0").replace(/[^0-9.\-]/g, "")
                ) || 0;
                return { date: rawDate, energy_kwh: numKwh };
            }).filter((p) => p.date);
            if (initialHistoryPoints.length) {
                const total = initialHistoryPoints.reduce((a, p) => a + p.energy_kwh, 0);
                const avg = total / initialHistoryPoints.length;
                updateHistoryChart({
                    points: initialHistoryPoints,
                    total_kwh: total,
                    average_kwh: avg,
                    window_start: initialHistoryPoints[0].date,
                    window_end: initialHistoryPoints[initialHistoryPoints.length - 1].date,
                });
            }

            state.initialised = true;
        };

        window.OFFICE_MONITOR = window.OFFICE_MONITOR || {};
        window.OFFICE_MONITOR.widgets = {
            init,
            dispatch,
            state: () => ({ ...state }),
        };
    })();

    // ----------------------------- Expose for debugging ---------------------
    window.OFFICE_MONITOR = {
        connect, handle, applySnapshot, renderRooms, renderDevices, renderHistory, renderAlerts,
        renderLiveDevicePanel, updateLiveDevicePill,
        get state() { return { socket, backoff, HISTORY_MAX, activeAlertCount }; }
    };
})();
