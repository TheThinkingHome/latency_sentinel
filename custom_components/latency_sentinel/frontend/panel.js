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
// tab, so a newer copy registers nothing and tells the running page; the
// server also sends the hash it serves with every status. A page that is
// not the file being served says so and offers a reload.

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

// Times as the person looking chose them in their Home Assistant profile:
// 12 or 24 hours as chosen, or as the language has it, in Home
// Assistant's own time zone. The words stay English, as the rest of the
// page is.
const CLOCK = { locale: {}, houseLanguage: undefined, serverZone: undefined };
function clockLanguage() {
  return CLOCK.locale.language || CLOCK.houseLanguage || "en";
}
function clockHour12() {
  const chosen = CLOCK.locale.time_format;
  if (chosen === "12") return true;
  if (chosen === "24") return false;
  try {
    return new Date("January 1, 2023 22:00:00").toLocaleString(clockLanguage()).includes("10");
  } catch (err) {
    return true;
  }
}
function fmtTime(date) {
  const options = { hour: "numeric", minute: "2-digit", second: "2-digit", hour12: clockHour12() };
  if (CLOCK.serverZone) options.timeZone = CLOCK.serverZone;
  try {
    return new Intl.DateTimeFormat("en-US", options).format(date);
  } catch (err) {
    delete options.timeZone;
    return new Intl.DateTimeFormat("en-US", options).format(date);
  }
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
  .figures { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px; }
  .figure { padding: 14px 16px; display: flex; flex-direction: column; gap: 4px; }
  .figure .label { font-size: 14px; color: var(--secondary-text-color); }
  .figure .value { font-size: 28px; font-weight: 500; font-variant-numeric: tabular-nums; }
  .figure .sub { font-size: 13px; color: var(--secondary-text-color); }
  .meter { height: 6px; border-radius: 3px; background: var(--divider-color); overflow: hidden; margin-top: 4px; }
  .meter > div { height: 100%; background: var(--primary-color); }
  .meter > div.over { background: var(--warning-color, #ffa600); }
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
    this._served = null;
    this._onUpdated = () => this._showStale();
  }

  set hass(hass) {
    this._hass = hass;
    CLOCK.houseLanguage = hass && hass.config ? hass.config.language : undefined;
    CLOCK.serverZone = hass && hass.config ? hass.config.time_zone : undefined;
    CLOCK.locale = (hass && hass.locale) || {};
    if (this._menu) this._menu.hass = hass;
    if (!this._started) {
      this._started = true;
      this._build();
      this._refresh();
    }
  }

  set narrow(narrow) {
    this._narrow = narrow;
    if (this._menu) this._menu.narrow = narrow;
  }

  connectedCallback() {
    window.addEventListener(UPDATED_EVENT, this._onUpdated);
  }

  disconnectedCallback() {
    window.removeEventListener(UPDATED_EVENT, this._onUpdated);
  }

  _build() {
    const root = this.shadowRoot;
    root.append(el("style", {}, STYLE));
    this._menu = document.createElement("ha-menu-button");
    this._menu.hass = this._hass;
    this._menu.narrow = this._narrow;
    this._version = el("span", { class: "version" });
    root.append(el("div", { class: "toolbar" }, this._menu, "Latency Sentinel", this._version));
    this._stale = el("div", { class: "card notice warn", hidden: "" },
      "Latency Sentinel was updated. Reload this page to see the new version.",
      el("button", { class: "pill", type: "button", onclick: () => window.location.reload() }, "Reload"));
    this._notice = el("div", { class: "card notice warn", hidden: "" });
    this._asOf = el("span", { class: "asof" });
    const actions = el("div", { class: "actions" },
      el("button", { class: "pill", type: "button", onclick: () => this._refresh() }, "Refresh"), this._asOf);
    this._figures = el("section", { class: "figures", "aria-label": "Today" });
    this._list = el("section", { class: "card list", "aria-label": "Today's stalls" });
    root.append(el("div", { class: "body" }, this._stale, this._notice, actions, this._figures, this._list));
  }

  async _call(message) {
    return this._hass.connection.sendMessagePromise(message);
  }

  async _refresh() {
    try {
      const [status, today] = await Promise.all([
        this._call({ type: "latency_sentinel/status" }),
        this._call({ type: "latency_sentinel/today" }),
      ]);
      this._served = status.panel;
      this._version.textContent = `Version ${status.version}`;
      if (PANEL_FILE && status.panel && status.panel !== PANEL_FILE) this._showStale();
      this._paint(today);
      this._asOf.textContent = `As of ${fmtTime(new Date())}`;
    } catch (err) {
      this._notice.replaceChildren(
        err && err.code === "not_loaded"
          ? "Latency Sentinel is not running. Check it on the Devices & Services page."
          : "The figures could not be read. Press Refresh to try again.");
      this._notice.hidden = false;
    }
  }

  _showStale() {
    this._stale.hidden = false;
  }

  _figure(label, value, sub, extra) {
    return el("div", { class: "card figure" },
      el("span", { class: "label" }, label),
      el("span", { class: "value" }, value),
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
    const startUp = today.start_up_stalls
      ? `and ${plural(today.start_up_stalls, "while Home Assistant started", "while Home Assistant started")}`
      : "since midnight";
    let cost;
    if (today.own_seconds_per_hour === null) {
      cost = this._figure("Latency Sentinel's own cost", "Measuring",
        `The first figure comes 15 minutes after monitoring starts. Budget ${today.budget_seconds_per_hour} s an hour.`);
    } else {
      const used = today.budget_used_percent || 0;
      const bar = el("div", { class: "meter", role: "img", "aria-label": `${used}% of the budget` },
        el("div", { class: used > 100 ? "over" : "", style: "" }));
      bar.firstChild.style.width = `${Math.min(used, 100)}%`;
      cost = this._figure("Latency Sentinel's own cost", `${today.own_seconds_per_hour.toFixed(2)} s/h`,
        `${Math.round(used)}% of the ${today.budget_seconds_per_hour} s an hour budget`, bar);
    }
    this._figures.replaceChildren(
      this._figure("Stalls today", String(today.stalls), startUp),
      this._figure("Time held up", fmtSeconds(today.held_seconds), "Home Assistant could not respond"),
      this._figure("Longest stall", today.stalls ? fmtSeconds(today.longest_seconds) : "None", null),
      cost);
    this._paintList(today);
  }

  _paintList(today) {
    const total = today.stalls + today.start_up_stalls;
    const title = el("h2", {}, total > today.list.length
      ? `Today's Stalls: the newest ${today.list.length} of ${total}` : "Today's Stalls");
    if (!today.list.length) {
      this._list.replaceChildren(title, el("p", { class: "muted" },
        today.monitoring ? "No stalls today. Home Assistant has not been held up since midnight." : "No stalls recorded today."));
      return;
    }
    const rows = today.list.map((stall) => el("tr", {},
      el("td", { class: "time" }, fmtTime(new Date(stall.ended)),
        stall.during_start_up ? el("span", { class: "tag" }, "while starting") : null),
      el("td", { class: "num" }, fmtSeconds(stall.seconds)),
      el("td", {}, stall.cause, stall.library ? el("span", { class: "tag" }, stall.library) : null)));
    this._list.replaceChildren(title, el("table", {},
      el("thead", {}, el("tr", {}, el("th", {}, "Ended"), el("th", { class: "num" }, "Length"), el("th", {}, "What Was Running"))),
      el("tbody", {}, rows)));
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
