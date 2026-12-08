// Copyright (C) 2026 James Lander, The Thinking Home
// Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
// Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
//   Repository: https://github.com/TheThinkingHome/latency_sentinel
// File: custom_components/latency_sentinel/frontend/panel.js, Version: 0.0.5 (2026-12-07)
//
// The Latency Sentinel dashboard. One plain custom element: no framework,
// no build step, no outside library. Data comes from the integration's
// WebSocket commands when the page opens and when Refresh is pressed,
// never on a timer, so nothing moves while a person reads and a page left
// open costs nothing between presses (rule DASH-02). Colours are Home
// Assistant's theme variables, so the page follows light, dark and custom
// themes. Every name is set as text, never as markup, because names come
// from a person's own registry (rule DASH-04).
//
// A tab left open across an update (rule DASH-05). Home Assistant serves
// this file at an address carrying a hash of its contents, so an update
// gives it a new address. The element can be registered only once in a
// tab, so a newer copy registers nothing and tells the running page. The
// server names the file it serves with every status, and to a tab that
// subscribes; Home Assistant's frontend subscribes again when it
// reconnects after a restart, so the banner appears at the top of an open
// page without anyone pressing Refresh.

const PANEL_ELEMENT = "latency-sentinel-panel";
const UPDATED_EVENT = "latency-sentinel-updated";
// The hash in the address this copy was loaded from.
const PANEL_FILE = (() => {
  try {
    const found = /\/latency_sentinel_panel\/panel\.([0-9a-f]{12})\.js/.exec(String(import.meta.url));
    return found ? found[1] : null;
  } catch (err) {
    return null;
  }
})();

// Times as the person looking chose them in their Home Assistant profile,
// read from what Home Assistant stores for that person, never from the
// browser (rule DASH-08): 12 or 24 hours as chosen, or as the profile's
// language has it when the choice is the language's or the system's; with
// nothing saved, Home Assistant's own language. Always Home Assistant's
// own time zone. The words stay English, as the rest of the page is; a
// 24-hour time keeps its leading zero.
const CLOCK = { locale: {}, houseLanguage: undefined, serverZone: undefined, cache: new Map() };
// A formatter is slow to make and quick to use, so each is made once for
// the choices in force and kept: a list of thousands of rows makes none.
function clockFormatter(locale, options) {
  const key = JSON.stringify([locale, options, CLOCK.serverZone, CLOCK.locale, CLOCK.houseLanguage]);
  let made = CLOCK.cache.get(key);
  if (!made) {
    const zoned = CLOCK.serverZone ? { ...options, timeZone: CLOCK.serverZone } : options;
    try {
      made = new Intl.DateTimeFormat(locale, zoned);
    } catch (err) {
      made = new Intl.DateTimeFormat(locale, options);
    }
    if (CLOCK.cache.size > 50) CLOCK.cache.clear();
    CLOCK.cache.set(key, made);
  }
  return made;
}
function clockLanguage() {
  return CLOCK.locale.language || CLOCK.houseLanguage || "en";
}
function clockHour12() {
  const chosen = CLOCK.locale.time_format;
  if (chosen === "12") return true;
  if (chosen === "24") return false;
  const key = `hour12|${clockLanguage()}`;
  if (!CLOCK.cache.has(key)) {
    let hour12 = true;
    try {
      hour12 = new Date("January 1, 2023 22:00:00").toLocaleString(clockLanguage()).includes("10");
    } catch (err) {
      hour12 = true;
    }
    CLOCK.cache.set(key, hour12);
  }
  return CLOCK.cache.get(key);
}
function fmtTime(date) {
  const hour12 = clockHour12();
  return clockFormatter("en-US", { hour: hour12 ? "numeric" : "2-digit", minute: "2-digit", second: "2-digit", hour12 }).format(date);
}

// The day as the profile orders day and month: "8 Dec" or "Dec 8", in
// Home Assistant's own time zone (rule DASH-08).
function clockDayFirst() {
  const chosen = CLOCK.locale.date_format;
  if (chosen === "DMY") return true;
  if (chosen === "MDY" || chosen === "YMD") return false;
  const key = `dayFirst|${clockLanguage()}`;
  if (!CLOCK.cache.has(key)) {
    let first = false;
    try {
      const parts = new Intl.DateTimeFormat(clockLanguage(), { day: "numeric", month: "numeric" }).formatToParts(new Date(2023, 0, 22));
      first = parts.findIndex((p) => p.type === "day") < parts.findIndex((p) => p.type === "month");
    } catch (err) {
      first = false;
    }
    CLOCK.cache.set(key, first);
  }
  return CLOCK.cache.get(key);
}
function fmtDay(date) {
  const parts = clockFormatter("en-US", { day: "numeric", month: "short" }).formatToParts(date);
  const day = parts.find((p) => p.type === "day").value;
  const month = parts.find((p) => p.type === "month").value;
  return clockDayFirst() ? `${day} ${month}` : `${month} ${day}`;
}
// A time, with its day when the period runs over more than today.
function fmtWhen(date, withDay) {
  return withDay ? `${fmtDay(date)}, ${fmtTime(date)}` : fmtTime(date);
}

// A length of time in words a reader can use: seconds to one or two
// decimals, minutes past a minute.
function fmtSeconds(seconds) {
  if (seconds === null || seconds === undefined) return "";
  if (seconds >= 60) {
    const minutes = Math.floor(seconds / 60);
    const rest = Math.round(seconds - minutes * 60);
    return rest ? `${minutes} min ${rest} s` : `${minutes} min`;
  }
  return `${seconds >= 10 ? seconds.toFixed(1) : seconds.toFixed(2)} s`;
}
// The length of a stall, by colour: up to half a second in the plain
// text colour, from half a second yellow, from a second red (rule DASH-07).
function lengthBand(seconds) {
  // Judged as shown, to two decimals, so "1.00 s" is never yellow.
  const shown = Math.round(seconds * 100) / 100;
  if (shown >= 1) return "long";
  if (shown >= 0.5) return "mid";
  return "";
}

// Latency Sentinel's own cost against the budget: green under 70%, where
// the budget starts giving back detail, yellow up to the budget, red
// over it (rule DASH-07).
function costBand(usedPercent) {
  if (usedPercent > 100) return "over";
  if (usedPercent >= 70) return "near";
  return "ok";
}

const LONGER = [0, 0.3, 0.5, 1];
const KINDS = [
  { key: "integration", label: "Integration", test: (s) => s.kind === "integration" },
  { key: "python", label: "Python, clearing out memory", test: (s) => s.kind === "python" },
  { key: "homeassistant", label: "Home Assistant", test: (s) => s.kind === "homeassistant" },
  { key: "another_thread", label: "Code outside the event loop", test: (s) => s.kind === "another_thread" },
  { key: "unknown", label: "Not known", test: (s) => s.kind === "unknown" },
  { key: "start_up", label: "While starting", test: (s) => s.during_start_up },
  { key: "automation", label: "During an automation", test: (s) => s.automations.length > 0 },
];
const STORE_KEY = "latency_sentinel.today";

// The periods the page can show (rule DASH-09), as the server names them.
const PERIODS = [
  { key: "today", label: "Today", title: "Today's Stalls", count: "Stalls today", none: "No stalls today." },
  { key: "last_24_hours", label: "Last 24 hours", title: "Stalls in the Last 24 Hours", count: "Stalls in the last 24 hours", none: "No stalls in the last 24 hours." },
  { key: "yesterday", label: "Yesterday", title: "Yesterday's Stalls", count: "Stalls yesterday", none: "No stalls yesterday." },
  { key: "last_7_days", label: "Last 7 days", title: "Stalls in the Last 7 Days", count: "Stalls in the last 7 days", none: "No stalls in the last 7 days." },
  { key: "last_14_days", label: "Last 14 days", title: "Stalls in the Last 14 Days", count: "Stalls in the last 14 days", none: "No stalls in the last 14 days." },
];
const periodOf = (key) => PERIODS.find((p) => p.key === key) || PERIODS[0];
// How many stalls the list shows at a time; 0 shows them all at once.
const PAGE_SIZES = [100, 200, 500, 1000, 0];
const sizeWords = (size) => (size ? `${size} at a time` : "All at once");

// A period's reply carries each stall as a short row of numbers pointing
// into lists of names sent once (rule DASH-09); the page writes each out
// by name once, when it arrives.
function expand(reply) {
  const causes = reply.causes || [];
  const libraries = reply.libraries || [];
  const automations = reply.automations || [];
  reply.list = (reply.rows || []).map((row) => ({
    ended: row[0],
    seconds: row[1],
    during_start_up: row[2] === 1,
    cause: causes[row[3]].name,
    kind: causes[row[3]].kind,
    library: row[4] >= 0 ? libraries[row[4]] : null,
    automations: row[5].map((i) => automations[i]),
  }));
  return reply;
}
const thousands = (n) => n.toLocaleString("en-US");

function plural(count, one, many) {
  return `${count} ${count === 1 ? one : many}`;
}

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (value !== undefined && value !== null) node.setAttribute(key, value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

const STYLE = `
  [hidden] { display: none !important; }
  :host { display: block; min-height: 100%; background: var(--primary-background-color);
    color: var(--primary-text-color); font-family: var(--paper-font-body1_-_font-family, Roboto, sans-serif); }
  .toolbar { display: flex; align-items: center; gap: 12px; height: 56px; padding: 0 16px;
    border-bottom: 1px solid var(--divider-color); font-size: 20px; }
  .toolbar .version { margin-left: auto; font-size: 13px; color: var(--secondary-text-color); }
  .body { padding: 20px 24px; display: flex; flex-direction: column; gap: 16px; max-width: 1100px; }
  .card { background: var(--card-background-color, var(--ha-card-background)); border-radius: var(--ha-card-border-radius, 12px);
    box-shadow: var(--ha-card-box-shadow, none); border: 1px solid var(--divider-color); }
  .notice { padding: 12px 16px; display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
  .notice.warn { border-left: 4px solid var(--warning-color, #ffa600); }
  /* The update banner glows three times when it appears, then holds
     still, so it catches the eye without blinking for as long as it is
     shown; a viewer who asked for less motion sees it still (rule DASH-05). */
  .updated { border: 1px solid var(--warning-color, #ffa600); border-left-width: 6px;
    animation: ls-updated-glow 1.2s ease-in-out 3; }
  .updated > span { flex: 1 1 260px; }
  @keyframes ls-updated-glow {
    0%, 100% { box-shadow: 0 0 0 0 transparent; }
    50% { box-shadow: 0 0 0 4px var(--warning-color, #ffa600), 0 0 18px 6px var(--warning-color, #ffa600); }
  }
  @media (prefers-reduced-motion: reduce) { .updated { animation: none; } }
  .figures { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px; }
  .figure { padding: 14px 16px; display: flex; flex-direction: column; gap: 4px; }
  .figure .label { font-size: 14px; color: var(--secondary-text-color); }
  .figure .value { font-size: 28px; font-weight: 500; font-variant-numeric: tabular-nums; }
  .figure .sub { font-size: 13px; color: var(--secondary-text-color); }
  .meter { height: 6px; border-radius: 3px; background: var(--divider-color); overflow: hidden; margin-top: 4px; }
  .meter > div { height: 100%; background: var(--success-color, #43a047); }
  .meter > div.near { background: var(--warning-color, #ffa600); }
  .meter > div.over { background: var(--error-color, #db4437); }
  .value.ok { color: var(--success-color, #43a047); }
  .value.near { color: var(--warning-color, #ffa600); }
  .value.over { color: var(--error-color, #db4437); }
  td.num.mid { color: var(--warning-color, #ffa600); font-weight: 500; }
  td.num.long { color: var(--error-color, #db4437); font-weight: 500; }
  .chips { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; padding: 4px 16px 8px; }
  .chip-wrap { position: relative; }
  .chip { display: inline-flex; align-items: center; gap: 6px; border: 1px solid var(--divider-color);
    border-radius: 16px; padding: 4px 12px; font-size: 14px; font-weight: 400; max-width: 280px;
    background: transparent; color: var(--primary-text-color); }
  .chip > span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .chip.set { border-color: var(--primary-color); background: rgba(var(--rgb-primary-color, 3, 169, 244), 0.12); }
  .menu { position: absolute; z-index: 5; top: calc(100% + 4px); left: 0; min-width: 240px; max-width: min(420px, 90vw);
    max-height: 320px; overflow-y: auto; padding: 4px 0; background: var(--card-background-color, #fff);
    border: 1px solid var(--divider-color); border-radius: 8px; box-shadow: 0 4px 12px rgba(0, 0, 0, 0.2); }
  .menu button { display: flex; justify-content: space-between; gap: 12px; width: 100%; padding: 8px 14px;
    border: 0; background: transparent; color: var(--primary-text-color); font-size: 14px; font-weight: 400; text-align: left; }
  .menu button:hover { background: var(--secondary-background-color, rgba(127, 127, 127, 0.1)); }
  .menu button.chosen { font-weight: 500; color: var(--primary-color); }
  .menu button:disabled { color: var(--disabled-text-color, #bdbdbd); cursor: default; }
  .menu .count { color: var(--secondary-text-color); font-variant-numeric: tabular-nums; flex-shrink: 0; white-space: nowrap; }
  @media (min-width: 601px) { .menu button > span:first-child { white-space: nowrap; } }
  .shown { font-size: 13px; color: var(--secondary-text-color); }
  .sort { border: 0; background: transparent; padding: 0; font-size: 14px; font-weight: 500; color: inherit; }
  .sort.on { color: var(--primary-text-color); }
  tr.event td { color: var(--secondary-text-color); font-size: 13px; }
  tr.event td:last-child { border-left: 3px solid var(--primary-color); }
  .more { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; padding: 12px 16px; border-top: 1px solid var(--divider-color); }
  .chip-box { display: inline-flex; }
  .note { font-size: 13px; color: var(--secondary-text-color); padding: 0 16px 8px; margin: 0; }
  .actions { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
  .asof { font-size: 13px; color: var(--secondary-text-color); }
  button { font: inherit; font-size: 15px; font-weight: 500; cursor: pointer; }
  .pill { border: 1px solid var(--divider-color); border-radius: 18px; padding: 6px 16px;
    background: var(--card-background-color, transparent); color: var(--primary-text-color); }
  .pill:hover { background: var(--secondary-background-color, rgba(127,127,127,0.1)); }
  h2 { font-size: 18px; font-weight: 500; margin: 0; padding: 14px 16px 6px; }
  table { width: 100%; border-collapse: collapse; font-size: 14px; }
  th { text-align: left; font-weight: 500; color: var(--secondary-text-color); padding: 8px 16px;
    border-bottom: 1px solid var(--divider-color); }
  td { padding: 8px 16px; border-bottom: 1px solid var(--divider-color); font-variant-numeric: tabular-nums; }
  tr:last-child td { border-bottom: 0; }
  td.num, th.num { text-align: right; white-space: nowrap; }
  td.time { white-space: nowrap; }
  .tag { font-size: 12px; color: var(--secondary-text-color); margin-left: 6px; }
  .muted { color: var(--secondary-text-color); padding: 8px 16px 16px; margin: 0; }
  .list { overflow-x: auto; }
  @media (max-width: 600px) {
    .body { padding: 12px; }
    th, td { padding: 8px 10px; }
    .figure .value { font-size: 24px; }
  }
`;

class LatencySentinelPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._started = false;
    this._loadedFrom = PANEL_FILE;
    this._unsubscribe = null;
    this._onUpdated = () => this._showStale();
    this._open = null;
    this._today = null;
    this._recall();
    this._shownCount = this._pageSize || Infinity;
    this._onOutside = () => { if (this._open) { this._open = null; this._repaint(); } };
    this._onKey = (ev) => { if (ev.key === "Escape") this._onOutside(); };
  }

  set hass(hass) {
    this._hass = hass;
    CLOCK.houseLanguage = hass && hass.config ? hass.config.language : undefined;
    CLOCK.serverZone = hass && hass.config ? hass.config.time_zone : undefined;
    if (this._menu) this._menu.hass = hass;
    if (!this._started) {
      this._started = true;
      this._build();
      this._subscribe();
      this._refresh();
    }
  }

  set narrow(narrow) {
    this._narrow = narrow;
    if (this._menu) this._menu.narrow = narrow;
  }

  connectedCallback() {
    window.addEventListener(UPDATED_EVENT, this._onUpdated);
    window.addEventListener("click", this._onOutside);
    window.addEventListener("keydown", this._onKey);
  }

  disconnectedCallback() {
    if (this._unsubscribe) {
      this._unsubscribe();
      this._unsubscribe = null;
    }
    // Opened again, the page subscribes again.
    this._started = false;
    this.shadowRoot.replaceChildren();
    window.removeEventListener(UPDATED_EVENT, this._onUpdated);
    window.removeEventListener("click", this._onOutside);
    window.removeEventListener("keydown", this._onKey);
  }

  _build() {
    const root = this.shadowRoot;
    root.append(el("style", {}, STYLE));
    this._menu = document.createElement("ha-menu-button");
    this._menu.hass = this._hass;
    this._menu.narrow = this._narrow;
    this._version = el("span", { class: "version" });
    root.append(el("div", { class: "toolbar" }, this._menu, "Latency Sentinel", this._version));
    this._stale = el("div", { class: "card notice updated", role: "status", hidden: "" },
      el("span", {}, "Latency Sentinel was updated. Reload this page to use the new version."),
      el("button", { class: "pill", type: "button", onclick: () => window.location.reload() }, "Reload"));
    this._notice = el("div", { class: "card notice warn", hidden: "" });
    this._asOf = el("span", { class: "asof" });
    // The period chip sits with Refresh, above the figures it changes,
    // so it is there on a day with nothing to list.
    this._periodBox = el("span", { class: "chip-box" });
    const actions = el("div", { class: "actions" },
      el("button", { class: "pill", type: "button", onclick: () => this._refresh() }, "Refresh"), this._periodBox, this._asOf);
    this._figures = el("section", { class: "figures", "aria-label": "Today" });
    this._list = el("section", { class: "card list", "aria-label": "Today's stalls" });
    root.append(el("div", { class: "body" }, this._stale, this._notice, actions, this._figures, this._list));
  }

  async _call(message) {
    return this._hass.connection.sendMessagePromise(message);
  }

  async _refresh() {
    try {
      const [status, today, stored] = await Promise.all([
        this._call({ type: "latency_sentinel/status" }),
        this._call({ type: "latency_sentinel/period", period: this._period }),
        // The viewer's time choices as Home Assistant stores them; none
        // saved, or none readable, leaves Home Assistant's own.
        this._call({ type: "frontend/get_user_data", key: "language" }).catch(() => null),
      ]);
      const chosen = stored && stored.value;
      CLOCK.locale = chosen && typeof chosen === "object" ? chosen : {};
      this._version.textContent = `Version ${status.version}`;
      this._noteServed(status.panel);
      this._paint(expand(today));
      this._asOf.textContent = `As of ${fmtTime(new Date())}`;
    } catch (err) {
      this._notice.replaceChildren(
        err && err.code === "not_loaded"
          ? "Latency Sentinel is not running. Check it on the Devices & Services page."
          : "The figures could not be read. Press Refresh to try again.");
      this._notice.hidden = false;
    }
  }

  async _subscribe() {
    try {
      this._unsubscribe = await this._hass.connection.subscribeMessage(
        (event) => this._noteServed(event && event.panel),
        { type: "latency_sentinel/subscribe_panel" },
      );
    } catch (err) {
      // No banner from the server; Refresh still compares the file.
      this._unsubscribe = null;
    }
  }

  // The page the server says it serves (rule DASH-05). When the browser
  // could not name this copy, the first one heard stands for it.
  _noteServed(file) {
    if (typeof file !== "string" || !file) return;
    if (this._loadedFrom === null) {
      this._loadedFrom = file;
      return;
    }
    if (file !== this._loadedFrom) this._showStale();
  }

  _showStale() {
    this._stale.hidden = false;
  }

  _figure(label, value, sub, extra, band) {
    return el("div", { class: "card figure" },
      el("span", { class: "label" }, label),
      el("span", { class: band ? `value ${band}` : "value" }, value),
      sub ? el("span", { class: "sub" }, sub) : null,
      extra || null);
  }

  _paint(today) {
    if (!today.monitoring) {
      this._notice.replaceChildren("Monitoring is off. Turn on the Monitoring switch to record stalls.");
      this._notice.hidden = false;
    } else {
      this._notice.hidden = true;
    }
    const period = periodOf(today.period);
    const startUp = today.start_up_stalls
      ? `and ${plural(today.start_up_stalls, "while Home Assistant started", "while Home Assistant started")}`
      : (period.key === "today" ? "since midnight" : null);
    let cost;
    if (today.own_seconds_per_hour === null) {
      cost = this._figure("Latency Sentinel's own cost", "Measuring",
        `The first figure comes 15 minutes after monitoring starts. Budget ${today.budget_seconds_per_hour} s an hour.`);
    } else {
      const used = today.budget_used_percent || 0;
      const band = costBand(used);
      const bar = el("div", { class: "meter", role: "img", "aria-label": `${used}% of the budget` },
        el("div", { class: band }));
      bar.firstChild.style.width = `${Math.min(used, 100)}%`;
      cost = this._figure("Latency Sentinel's own cost", `${today.own_seconds_per_hour.toFixed(2)} s/h`,
        `${Math.round(used)}% of the ${today.budget_seconds_per_hour} s an hour budget`, bar, band);
    }
    this._figures.replaceChildren(
      this._figure(period.count, thousands(today.stalls), startUp),
      this._figure("Time held up", fmtSeconds(today.held_seconds), "Home Assistant could not respond"),
      this._figure("Longest stall", today.stalls ? fmtSeconds(today.longest_seconds) : "None", null),
      cost);
    this._today = today;
    this._shownCount = this._pageSize || Infinity;
    this._repaint();
  }

  // ---------------------------------------------------- today's list
  //
  // Filtering and sorting happen here, on the figures already read: a
  // chip or a heading costs Home Assistant nothing (rule DASH-06).

  _matches(stall, skip) {
    const f = this._filters;
    if (skip !== "longer" && stall.seconds < f.longer) return false;
    if (skip !== "kind" && f.kind !== "all" && !KINDS.find((k) => k.key === f.kind).test(stall)) return false;
    if (skip !== "cause" && f.cause !== "all" && stall.cause !== f.cause) return false;
    return true;
  }

  _count(skip, test) {
    return this._today.list.filter((stall) => this._matches(stall, skip) && test(stall)).length;
  }

  _chip(key, label, options) {
    const open = this._open === key;
    const wrap = el("div", { class: "chip-wrap" },
      el("button", {
        class: key !== "period" && key !== "size" && options.some((o) => o.chosen && o.value !== "all" && o.value !== 0) ? "chip set" : "chip",
        type: "button", "aria-haspopup": "listbox", "aria-expanded": String(open),
        onclick: (ev) => { ev.stopPropagation(); this._open = open ? null : key; this._repaint(); },
      }, el("span", {}, label), "▾"));
    if (open) {
      wrap.append(el("div", { class: "menu", role: "listbox" }, options.map((o) => el("button", {
        type: "button", role: "option", class: o.chosen ? "chosen" : "",
        disabled: o.count === 0 && !o.chosen ? "" : undefined,
        onclick: (ev) => { ev.stopPropagation(); this._choose(key, o.value); },
      }, el("span", {}, o.label), o.count === undefined ? null : el("span", { class: "count" }, `(${thousands(o.count)})`)))));
    }
    return wrap;
  }

  _choose(key, value) {
    this._open = null;
    if (key === "period") {
      this._period = value;
      this._remember();
      this._asOf.textContent = "Reading\u2026";
      this._paintPeriod();
      this._refresh();
      return;
    }
    if (key === "size") this._pageSize = value;
    else this._filters[key] = value;
    this._shownCount = this._pageSize || Infinity;
    this._remember();
    this._repaint();
  }

  _repaint() {
    this._paintPeriod();
    this._paintList();
    this._keepMenusOnScreen();
  }

  _paintPeriod() {
    if (!this._periodBox) return;
    this._periodBox.replaceChildren(this._chip("period", periodOf(this._period).label,
      PERIODS.map((p) => ({ value: p.key, label: p.label, chosen: this._period === p.key }))));
  }

  _chips() {
    const f = this._filters;
    const longer = LONGER.map((t) => ({
      value: t, label: t ? `Longer than ${t} s` : "All", chosen: f.longer === t,
      count: this._count("longer", (stall) => stall.seconds >= t),
    }));
    const kinds = [{ value: "all", label: "All", chosen: f.kind === "all", count: this._count("kind", () => true) },
      ...KINDS.map((k) => ({ value: k.key, label: k.label, chosen: f.kind === k.key, count: this._count("kind", k.test) }))];
    const counts = new Map();
    for (const stall of this._today.list) {
      if (this._matches(stall, "cause")) counts.set(stall.cause, (counts.get(stall.cause) || 0) + 1);
    }
    if (f.cause !== "all" && !counts.has(f.cause)) counts.set(f.cause, 0);
    const causes = [{ value: "all", label: "All", chosen: f.cause === "all", count: this._count("cause", () => true) },
      ...[...counts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
        .map(([cause, count]) => ({ value: cause, label: cause, chosen: f.cause === cause, count }))];
    const kindLabel = f.kind === "all" ? "Kind" : KINDS.find((k) => k.key === f.kind).label;
    return [
      this._chip("longer", f.longer ? `Longer than ${f.longer} s` : "Any length", longer),
      this._chip("kind", kindLabel, kinds),
      this._chip("cause", f.cause === "all" ? "What was running" : f.cause, causes),
    ];
  }

  _sortHeading(key, label, numeric) {
    const on = this._sort.by === key;
    const arrow = on ? (this._sort.dir === "desc" ? " ↓" : " ↑") : "";
    return el("th", { class: numeric ? "num" : "", "aria-sort": on ? (this._sort.dir === "desc" ? "descending" : "ascending") : "none" },
      el("button", { class: on ? "sort on" : "sort", type: "button", onclick: () => {
        this._sort = on ? { by: key, dir: this._sort.dir === "desc" ? "asc" : "desc" } : { by: key, dir: "desc" };
        this._shownCount = this._pageSize || Infinity;
        this._remember();
        this._paintList();
      } }, label + arrow));
  }

  _paintList() {
    const today = this._today;
    if (!today) return;
    const period = periodOf(today.period);
    const withDay = period.key !== "today";
    const total = today.stalls + today.start_up_stalls;
    const title = el("h2", {}, total > today.list.length
      ? `${period.title}: the newest ${thousands(today.list.length)} of ${thousands(total)}` : period.title);
    if (!today.list.length && !today.events.length) {
      const words = period.key === "today" && today.monitoring
        ? "No stalls today. Home Assistant has not been held up since midnight." : period.none;
      this._list.replaceChildren(title, el("p", { class: "muted" }, words));
      return;
    }
    const f = this._filters;
    const filtering = f.longer !== 0 || f.kind !== "all" || f.cause !== "all";
    const shown = today.list.filter((stall) => this._matches(stall));
    const chips = el("div", { class: "chips" }, this._chips(),
      this._chip("size", sizeWords(this._pageSize),
        PAGE_SIZES.map((size) => ({ value: size, label: sizeWords(size), chosen: this._pageSize === size }))));
    if (filtering) {
      chips.append(el("span", { class: "shown" }, `${thousands(shown.length)} of ${thousands(today.list.length)} stalls`),
        el("button", { class: "chip", type: "button", onclick: () => {
          this._filters = { longer: 0, kind: "all", cause: "all" };
          this._shownCount = this._pageSize || Infinity;
          this._remember();
          this._repaint();
        } }, el("span", {}, "Clear")));
    }
    const notes = [];
    if (f.kind === "automation" && today.automation_timing_paused) {
      notes.push(el("p", { class: "note" }, period.key === "today"
        ? "Automation timing was paused for part of today, so some stalls during an automation are not counted."
        : "Automation timing was paused for part of this period, so some stalls during an automation are not counted."));
    }
    // What happened in Home Assistant goes between the stalls by time;
    // sorted by length there is no place for it.
    const byTime = this._sort.by === "ended";
    const rows = shown.map((stall) => ({ at: stall.ended, stall }));
    if (byTime) for (const event of today.events) rows.push({ at: Date.parse(event.at), event });
    const dir = this._sort.dir === "desc" ? -1 : 1;
    rows.sort((a, b) => byTime || !a.stall || !b.stall
      ? dir * (a.at - b.at)
      : dir * (a.stall.seconds - b.stall.seconds) || b.at - a.at);
    // The list shows so many stalls at a time (rule DASH-09); what
    // happened between them shows with them.
    const limit = this._shownCount;
    const visible = [];
    let stallsShown = 0;
    for (const row of rows) {
      if (row.stall) {
        if (stallsShown >= limit) break;
        stallsShown += 1;
      }
      visible.push(row);
    }
    const body = visible.map((row) => row.event
      ? el("tr", { class: "event" },
        el("td", { class: "time" }, fmtWhen(new Date(row.at), withDay)), el("td", { colspan: "2" }, row.event.words))
      : el("tr", {},
        el("td", { class: "time" }, fmtWhen(new Date(row.at), withDay),
          row.stall.during_start_up ? el("span", { class: "tag" }, "while starting") : null),
        el("td", { class: `num ${lengthBand(row.stall.seconds)}` }, fmtSeconds(row.stall.seconds)),
        el("td", {}, row.stall.cause, row.stall.library ? el("span", { class: "tag" }, row.stall.library) : null,
          row.stall.automations.length ? el("span", { class: "tag" }, `during ${row.stall.automations.join(", ")}`) : null)));
    const table = shown.length || !filtering
      ? el("table", {},
        el("thead", {}, el("tr", {}, this._sortHeading("ended", "Ended", false),
          this._sortHeading("seconds", "Length", true), el("th", {}, "What Was Running"))),
        el("tbody", {}, body))
      : el("p", { class: "muted" }, "No stalls match. Press Clear to see them all.");
    const more = [];
    const left = shown.length - stallsShown;
    if (left > 0) {
      const next = Math.min(this._pageSize || left, left);
      more.push(el("div", { class: "more" },
        el("span", { class: "shown" }, `Showing ${thousands(stallsShown)} of ${thousands(shown.length)} stalls`),
        el("button", { class: "pill", type: "button", onclick: () => {
          this._shownCount = stallsShown + next;
          this._paintList();
        } }, next === left ? `Show the last ${thousands(left)}` : `Show ${thousands(next)} more`),
        next < left ? el("button", { class: "pill", type: "button", onclick: () => {
          this._shownCount = Infinity;
          this._paintList();
        } }, "Show all") : null));
    }
    this._list.replaceChildren(title, chips, ...notes, table, ...more);
    this._keepMenusOnScreen();
  }

  // A menu that would run off the right of a narrow screen is moved
  // back onto it.
  _keepMenusOnScreen() {
    for (const menu of this.shadowRoot.querySelectorAll(".menu")) {
      const over = menu.getBoundingClientRect().right - (window.innerWidth - 8);
      if (over > 0) menu.style.left = `${-over}px`;
    }
  }

  // The chips and the sort are remembered in this browser only, so the
  // page opens the way it was left. Storage that is full or refused
  // only means they are not remembered.
  _remember() {
    try {
      window.localStorage.setItem(STORE_KEY, JSON.stringify({
        filters: this._filters, sort: this._sort, period: this._period, size: this._pageSize,
      }));
    } catch (err) {
      // Not remembered; the page works the same.
    }
  }

  _recall() {
    this._filters = { longer: 0, kind: "all", cause: "all" };
    this._sort = { by: "ended", dir: "desc" };
    this._period = "today";
    this._pageSize = 200;
    try {
      const kept = JSON.parse(window.localStorage.getItem(STORE_KEY) || "null");
      if (kept && PERIODS.some((p) => p.key === kept.period)) this._period = kept.period;
      if (kept && PAGE_SIZES.includes(kept.size)) this._pageSize = kept.size;
      if (kept && kept.filters) {
        if (LONGER.includes(kept.filters.longer)) this._filters.longer = kept.filters.longer;
        if (KINDS.some((k) => k.key === kept.filters.kind)) this._filters.kind = kept.filters.kind;
        if (typeof kept.filters.cause === "string") this._filters.cause = kept.filters.cause;
      }
      if (kept && kept.sort && ["ended", "seconds"].includes(kept.sort.by) && ["asc", "desc"].includes(kept.sort.dir)) {
        this._sort = kept.sort;
      }
    } catch (err) {
      // Nothing remembered; the page opens on all of today's stalls.
    }
  }

}

// Registered once per tab (rule DASH-05). A second copy, loaded into a
// tab already running one after an update, registers nothing and tells
// the running page, which offers a reload.
if (!customElements.get(PANEL_ELEMENT)) {
  customElements.define(PANEL_ELEMENT, LatencySentinelPanel);
} else {
  window.dispatchEvent(new CustomEvent(UPDATED_EVENT, { detail: { file: PANEL_FILE } }));
}
