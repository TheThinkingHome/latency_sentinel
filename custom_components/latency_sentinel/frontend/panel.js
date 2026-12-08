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

// Latency Sentinel's Own Cost against the budget: green under 70%, where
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
  { key: "python", label: "Python, Clearing Out Memory", test: (s) => s.kind === "python" },
  { key: "homeassistant", label: "Home Assistant", test: (s) => s.kind === "homeassistant" },
  { key: "another_thread", label: "Code Outside the Event Loop", test: (s) => s.kind === "another_thread" },
  { key: "unknown", label: "Not Known", test: (s) => s.kind === "unknown" },
  { key: "start_up", label: "While Starting", test: (s) => s.during_start_up },
  { key: "automation", label: "During an Automation", test: (s) => s.automations.length > 0 },
];
const STORE_KEY = "latency_sentinel.today";

// The periods the page can show (rule DASH-09), as the server names them.
const PERIODS = [
  { key: "today", label: "Today", title: "Today's Stalls", count: "Stalls Today", none: "No stalls today." },
  { key: "last_24_hours", label: "Last 24 Hours", title: "Stalls in the Last 24 Hours", count: "Stalls in the Last 24 Hours", none: "No stalls in the last 24 hours." },
  { key: "yesterday", label: "Yesterday", title: "Yesterday's Stalls", count: "Stalls Yesterday", none: "No stalls yesterday." },
  { key: "last_7_days", label: "Last 7 Days", title: "Stalls in the Last 7 Days", count: "Stalls in the Last 7 Days", none: "No stalls in the last 7 days." },
  { key: "last_14_days", label: "Last 14 Days", title: "Stalls in the Last 14 Days", count: "Stalls in the Last 14 Days", none: "No stalls in the last 14 days." },
];
const periodOf = (key) => PERIODS.find((p) => p.key === key) || PERIODS[0];
// What the period chip offers (rule DASH-14): one day, stepped through
// with Back and Forward, or a span that runs to now.
const SPANS = [
  { key: "today", label: "One Day" },
  { key: "last_24_hours", label: "Last 24 Hours" },
  { key: "last_7_days", label: "Last 7 Days" },
  { key: "last_14_days", label: "Last 14 Days" },
];
// A reply's period in words; an earlier day is named by its date.
function periodFor(reply) {
  if (reply.period !== "day") return periodOf(reply.period);
  const at = new Date(reply.since);
  const named = `${clockFormatter("en-US", { weekday: "long" }).format(at)}, ${fmtDay(at)}`;
  return { key: "day", label: named, title: `Stalls on ${named}`, count: `Stalls on ${fmtDay(at)}`, none: `No stalls on ${named}.` };
}
// The hour and minute, for the line beside the day.
function fmtClock(date) {
  const hour12 = clockHour12();
  return clockFormatter("en-US", { hour: hour12 ? "numeric" : "2-digit", minute: "2-digit", hour12 }).format(date);
}
// How many stalls the list shows at a time; 0 shows them all at once.
const PAGE_SIZES = [100, 200, 500, 1000, 0];
const sizeWords = (size) => (size ? `${size} at a Time` : "All at Once");

// A period's reply carries each stall as a short row of numbers pointing
// into lists of names sent once (rule DASH-09); the page writes each out
// by name once, when it arrives.
function expand(reply) {
  const causes = reply.causes || [];
  const libraries = reply.libraries || [];
  const automations = reply.automations || [];
  const traces = reply.automation_links || [];
  reply.list = (reply.rows || []).map((row) => ({
    ended: row[0],
    seconds: row[1],
    during_start_up: row[2] === 1,
    cause: causes[row[3]].name,
    kind: causes[row[3]].kind,
    link: causes[row[3]].link || null,
    library: row[4] >= 0 ? libraries[row[4]] : null,
    automations: row[5].map((i) => automations[i]),
    traces: row[5].map((i) => traces[i] || null),
  }));
  return reply;
}
const thousands = (n) => n.toLocaleString("en-US");

function plural(count, one, many) {
  return `${count} ${count === 1 ? one : many}`;
}

const SVG_NS = "http://www.w3.org/2000/svg";
function svg(tag, attrs = {}, ...children) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, String(value));
  for (const child of children) node.append(child);
  return node;
}
// Home Assistant's own icons, as Device Sentinel's page draws them.
const DOTS_PATH = "M12,16A2,2 0 0,1 14,18A2,2 0 0,1 12,20A2,2 0 0,1 10,18A2,2 0 0,1 12,16M12,10A2,2 0 0,1 14,12A2,2 0 0,1 12,14A2,2 0 0,1 10,12A2,2 0 0,1 12,10M12,4A2,2 0 0,1 14,6A2,2 0 0,1 12,8A2,2 0 0,1 10,6A2,2 0 0,1 12,4Z";
const PRINTER_PATH = "M18,3H6V7H18M19,12A1,1 0 0,1 18,11A1,1 0 0,1 19,10A1,1 0 0,1 20,11A1,1 0 0,1 19,12M16,19H8V14H16M19,8H5A3,3 0 0,0 2,11V17H6V21H18V17H22V11A3,3 0 0,0 19,8Z";
// The hour and minute, then the date in words, as Device Sentinel's
// "As of" reads (rule DASH-12).
function longMoment(date) {
  const day = clockFormatter("en-US", { month: "long", day: "numeric", year: "numeric" }).format(date);
  return `${fmtClock(date)}, ${day}`;
}
// The views, each at its own address under the panel, so Back, a reload
// and a bookmark return to the view on screen (rule DASH-12). Stalls
// owns the bare address. A view joins the row when it is built.
const TABS = ["Stalls", "Causes"];
const TAB_SLUG = { "Stalls": "", "Causes": "causes" };
const TAB_BY_SLUG = Object.fromEntries(Object.entries(TAB_SLUG).map(([name, slug]) => [slug, name]));
// Where Settings goes: the integration's own page, where Configure is one
// click away. Home Assistant gives a custom panel no supported way to
// open the options dialog itself (rule DASH-12).
// How long the bar's note stays (rule DASH-12).
const NOTE_SECONDS = 30;
const SETTINGS_PATH = "/config/integrations/integration/latency_sentinel";
// The automation timing as the status tile says it, and its dot.
const TIMING = {
  "full": ["full", "var(--success-color, #43a047)"],
  "stalled runs only": ["stalled runs only", "var(--warning-color, #ffa600)"],
  "paused": ["paused", "var(--warning-color, #ffa600)"],
  "off": ["off", ""],
};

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
  .dots, .print { display: inline-flex; align-items: center; justify-content: center; width: 44px; height: 44px;
    border: 0; border-radius: 22px; padding: 0; background: transparent; color: var(--primary-text-color); cursor: pointer; }
  .toolbar > .note { margin-left: auto; min-width: 0; font-size: 13px; color: var(--secondary-text-color);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .dots:hover, .print:hover { background: var(--secondary-background-color, rgba(127,127,127,0.1)); }
  .body { padding: 20px 24px; display: flex; flex-direction: column; gap: 16px; }
  .head { display: flex; flex-direction: row; flex-wrap: wrap; align-items: center; column-gap: 20px; row-gap: 12px;
    padding: 14px 14px 22px; position: relative;
    background: var(--secondary-background-color, rgba(127,127,127,0.08)); border: 1px solid var(--divider-color);
    border-radius: var(--ha-card-border-radius, 12px); margin-bottom: 8px; }
  .head > .status { flex: 1 1 auto; display: flex; flex-wrap: wrap; gap: 8px; min-width: 0; }
  .part { padding: 6px 12px; display: flex; flex-direction: column; gap: 6px; flex: 0 0 auto; }
  .part .label { font-size: 14px; color: var(--secondary-text-color); }
  .part .state { display: flex; align-items: center; gap: 8px; font-size: 16px; font-weight: 500; }
  .dot { width: 10px; height: 10px; border-radius: 5px; background: var(--disabled-text-color, #888); }
  .head > .actions { flex: 0 1 auto; }
  .head .asof { position: absolute; right: 18px; bottom: 4px; font-size: 14px; }
  .tabs { display: flex; gap: 2px; padding: 0 8px; border-bottom: 1px solid var(--divider-color); overflow-x: auto;
    background: var(--secondary-background-color, rgba(127,127,127,0.08));
    border-radius: var(--ha-card-border-radius, 12px) var(--ha-card-border-radius, 12px) 0 0; }
  .tab { min-height: 48px; padding: 0 18px; background: transparent; border: 0; border-bottom: 3px solid transparent;
    color: var(--primary-text-color); font-size: 15px; font-weight: 500; cursor: pointer; white-space: nowrap; }
  .tab:hover { background: rgba(127,127,127,0.12); }
  .tab[aria-selected="true"] { color: var(--primary-color); font-weight: 600; border-bottom-color: var(--primary-color);
    background: var(--card-background-color, var(--ha-card-background)); }
  .pane { padding: 18px 20px; display: flex; flex-direction: column; gap: 14px; }
  .more { position: relative; display: inline-flex; align-items: center; gap: 8px; }
  .more .menu { position: absolute; top: calc(100% + 4px); right: 0; left: auto; z-index: 5; font-size: 15px; min-width: 200px; padding: 6px 0;
    background: var(--card-background-color, #fff); border: 1px solid var(--divider-color); border-radius: 12px;
    box-shadow: var(--ha-card-box-shadow, 0 2px 8px rgba(0,0,0,0.25)); }
  .more .menu[hidden] { display: none; }
  .more .menu button { display: block; width: 100%; text-align: left; padding: 10px 16px; min-height: 44px;
    background: transparent; border: 0; color: var(--primary-text-color); cursor: pointer; }
  .release { margin: 12px 4px 0; font-size: 13px; color: var(--secondary-text-color); text-align: center; }
  .release a { color: inherit; }
  .confirm { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; padding: 12px 14px;
    border: 1px solid var(--divider-color); border-radius: 12px; background: var(--card-background-color); }
  .confirm > span { flex: 1 1 260px; }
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
  .figure .value { font-size: 22px; font-weight: 500; font-variant-numeric: tabular-nums; }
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
  .chips { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; padding: 4px 10px 8px; }
  .chip-wrap { position: relative; }
  .chip { display: inline-flex; align-items: center; gap: 6px; border: 1px solid var(--divider-color);
    border-radius: 14px; min-height: 28px; padding: 0 11px; font-size: 14px; font-weight: 400; max-width: 280px;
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
  .sort { border: 0; background: transparent; padding: 0; font: inherit; letter-spacing: inherit; text-transform: inherit; color: inherit; cursor: pointer; }
  .sort.on { color: var(--primary-text-color); }
  tr.event td { color: var(--secondary-text-color); font-size: 13px; }
  tr.event td.what { border-left: 3px solid var(--primary-color); padding-left: 7px; }
  a.cause { color: var(--primary-color); text-decoration: none; cursor: pointer; }
  a.cause:hover { text-decoration: underline; }
  .share { display: flex; align-items: center; gap: 8px; min-width: 140px; }
  .share .bar { flex: 1 1 auto; height: 8px; border-radius: 4px; background: var(--divider-color); overflow: hidden; }
  .share .bar > div { height: 100%; background: var(--primary-color); }
  .share .pct { min-width: 3.5em; text-align: right; font-variant-numeric: tabular-nums; }
  .wide { overflow-x: auto; }
  @media (max-width: 600px) {
    .share { min-width: 0; }
    .share .bar { display: none; }
  }
  .summary { margin: 0 0 8px; padding: 0 10px; color: var(--secondary-text-color); }
  .pager { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; padding: 12px 10px; border-top: 1px solid var(--divider-color); }
  .refused { font-size: 13px; color: var(--error-color, #db4437); }
  .tag a.cause { color: var(--primary-color); }
  .chip-box { display: inline-flex; align-items: center; flex-wrap: wrap; gap: 8px; }
  .chip-box .dayname { min-width: 190px; text-align: center; font-weight: 500; }
  .chip-box .covers { font-size: 13px; color: var(--secondary-text-color); }
  .chip[aria-disabled="true"] { opacity: 0.45; cursor: default; }
  .chip[aria-pressed="true"] { border-color: var(--primary-color); color: var(--primary-color); }
  .chips.period { padding: 0; }
  .note { font-size: 13px; color: var(--secondary-text-color); padding: 0 10px 8px; margin: 0; }
  .actions { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
  .asof { font-size: 13px; color: var(--secondary-text-color); }
  button { font: inherit; font-size: 15px; font-weight: 500; cursor: pointer; }
  .pill { min-height: 44px; padding: 0 18px; border-radius: 22px; cursor: pointer;
    background: var(--card-background-color); color: var(--primary-text-color); border: 1px solid var(--divider-color); }
  .pill:disabled { opacity: 0.6; cursor: default; }
  .pill.new { background: var(--primary-color); color: var(--text-primary-color, #fff); border-color: var(--primary-color); }
  .pill:hover { background: var(--secondary-background-color, rgba(127,127,127,0.1)); }
  h2 { font-size: 16px; font-weight: 500; margin: 0; padding: 4px 10px 6px; }
  table { width: 100%; border-collapse: collapse; font-size: 15px; }
  th { text-align: left; font-size: 13px; font-weight: 500; letter-spacing: 0.04em; text-transform: uppercase;
    color: var(--secondary-text-color); padding: 8px 10px; border-bottom: 1px solid var(--divider-color); }
  td { padding: 9px 10px; border-bottom: 1px solid var(--divider-color); font-variant-numeric: tabular-nums; }
  tr:last-child td { border-bottom: 0; }
  td.num, th.num { text-align: right; white-space: nowrap; }
  td.time { white-space: nowrap; }
  .tag { font-size: 12px; color: var(--secondary-text-color); margin-left: 6px; }
  .muted { color: var(--secondary-text-color); padding: 8px 10px 16px; margin: 0; }
  .list { overflow-x: auto; }
  @media (max-width: 600px) {
    .body { padding: 12px; }
    th, td { padding: 8px 10px; }
    .figure .value { font-size: 24px; }
  }
`;

// The printout's own look: light on white whatever the theme, with the
// colours kept, as Device Sentinel's (rule DASH-12).
const PRINT_STYLE = `
  :root { --primary-background-color: #ffffff; --card-background-color: #ffffff;
    --secondary-background-color: #f2f2f2; --primary-text-color: #1a1a19; --secondary-text-color: #5f5e5a;
    --divider-color: #d3d1c7; --primary-color: #1e6fb8; --text-primary-color: #ffffff;
    --success-color: #2e7d32; --warning-color: #c77700; --error-color: #c62828;
    --disabled-text-color: #9e9e9e; color-scheme: light; }
  * { print-color-adjust: exact; -webkit-print-color-adjust: exact; }
  html, body { background: #ffffff; color: #1a1a19; margin: 0; }
  body { font-family: Roboto, "Helvetica Neue", Arial, sans-serif; font-size: 12px; padding: 16px; }
  .printhead { border-bottom: 1px solid #d3d1c7; margin-bottom: 12px; padding-bottom: 8px; }
  .printhead h1 { margin: 0; font-size: 18px; font-weight: 500; }
  .printhead p { margin: 4px 0 0; color: #5f5e5a; }
  .chips, .pager, .menu { display: none; }
  button { border: 0; background: none; color: inherit; font: inherit; padding: 0; }
  a { color: #1e6fb8; text-decoration: none; }
  tr { break-inside: avoid; }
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
    this._tab = "Stalls";
    this._stale = null;
    this._updated = false;
    this._latestMarker = null;
    this._shownMarker = null;
    this._recall();
    this._shownCount = this._pageSize || Infinity;
    this._onOutside = () => {
      if (this._moreMenu && !this._moreMenu.hidden) this._toggleMore(false);
      if (this._open) { this._open = null; this._repaint(); }
    };
    this._onKey = (ev) => { if (ev.key === "Escape") this._onOutside(); };
  }

  set hass(hass) {
    this._hass = hass;
    CLOCK.houseLanguage = hass && hass.config ? hass.config.language : undefined;
    CLOCK.serverZone = hass && hass.config ? hass.config.time_zone : undefined;
    // The viewer's stored choices are read with the rest of the page, and
    // again when the viewer changes them (rule DASH-08).
    const locale = JSON.stringify((hass && hass.locale) || {});
    if (this._started && locale !== this._localeSeen) this._refresh();
    this._localeSeen = locale;
    if (this._menu) this._menu.hass = hass;
    if (!this._started) {
      this._started = true;
      this._build();
      this._refresh();
      this._subscribe();
    }
  }

  // The view on screen comes from the address (rule DASH-12).
  get route() {
    return this._route;
  }

  set route(route) {
    this._route = route;
    if (route && route.prefix) this._base = route.prefix;
    const slug = ((route && route.path) || "").replace(/^\//, "").split("/")[0];
    const tab = TAB_BY_SLUG[slug] || "Stalls";
    if (tab === this._tab) return;
    this._tab = tab;
    if (this._tabRow) {
      this._paintTabs();
      this._paintPane();
    }
  }

  _tabPath(name) {
    const base = this._base || "/latency-sentinel";
    return TAB_SLUG[name] ? `${base}/${TAB_SLUG[name]}` : base;
  }

  _navigate(path) {
    history.pushState(null, "", path);
    window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
  }

  set narrow(narrow) {
    this._narrow = narrow;
    if (this._menu) this._menu.narrow = narrow;
  }

  connectedCallback() {
    window.addEventListener(UPDATED_EVENT, this._onUpdated);
    // Back on the page: what was on screen stays, and the live marker
    // is heard again.
    if (this._started && !this._unsubscribe) this._subscribe();
    window.addEventListener("click", this._onOutside);
    window.addEventListener("keydown", this._onKey);
  }

  disconnectedCallback() {
    if (this._unsubscribe) {
      this._unsubscribe();
      this._unsubscribe = null;
    }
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
    // Print, then the ⋮ menu, at the top right as on Home Assistant's own
    // pages and Device Sentinel's (rule DASH-12). The toolbar is not part
    // of a printout.
    const printer = el("button", {
      class: "print", type: "button", title: "Print this page", "aria-label": "Print this page", onclick: () => this._print(),
    }, svg("svg", { width: "24", height: "24", viewBox: "0 0 24 24", "aria-hidden": "true" },
      svg("path", { d: PRINTER_PATH, fill: "currentColor" })));
    this._moreMenu = el("div", { class: "menu", role: "menu", hidden: "" },
      el("button", { type: "button", role: "menuitem", class: "settings", onclick: () => {
        this._toggleMore(false);
        this._navigate(SETTINGS_PATH);
      } }, "Settings"));
    this._moreButton = el("button", { class: "dots", type: "button", "aria-label": "More actions", "aria-haspopup": "menu",
      "aria-expanded": "false", title: "More actions", onclick: (ev) => { ev.stopPropagation(); this._toggleMore(); } },
    svg("svg", { width: "24", height: "24", viewBox: "0 0 24 24", "aria-hidden": "true" },
      svg("path", { d: DOTS_PATH, fill: "currentColor" })));
    this._moreNote = el("span", { class: "note", role: "status" });
    root.append(el("div", { class: "toolbar" }, this._menu, "Latency Sentinel", this._moreNote, printer,
      el("div", { class: "more" }, this._moreButton, this._moreMenu)));

    this._stale = el("div", { class: "card notice updated", role: "status", hidden: "" },
      el("span", {}, "Latency Sentinel was updated. Reload this page to use the new version."),
      el("button", { class: "pill", type: "button", onclick: () => window.location.reload() }, "Reload"));
    this._notice = el("div", { class: "card notice warn", hidden: "" });
    this._statusRow = el("section", { class: "status", "aria-label": "Status" });
    this._refreshButton = el("button", { class: "pill", type: "button", onclick: () => this._refresh() }, "Refresh");
    this._monitorButton = el("button", { class: "pill", type: "button", hidden: "", onclick: () => this._monitoring() }, "");
    this._asOf = el("span", { class: "asof" });
    this._refused = el("span", { class: "refused", role: "status" });
    // The period chip opens every view, in the same place, above all it
    // changes (rule DASH-12). It is there on a day with nothing to list.
    this._periodBox = el("span", { class: "chip-box" });
    this._periodRow = el("div", { class: "chips period" }, this._periodBox);
    this._confirm = el("div", { class: "confirm", role: "alertdialog", hidden: "" });
    const actions = el("section", { class: "actions", "aria-label": "Actions" },
      this._refreshButton, this._monitorButton, this._refused, this._asOf);
    this._tabRow = el("div", { class: "tabs", role: "tablist", "aria-label": "Reports" });
    this._figures = el("section", { class: "figures", "aria-label": "Figures" });
    this._list = el("section", { class: "list", "aria-label": "Stalls" });
    this._causes = el("section", { class: "causes", "aria-label": "Causes" });
    this._pane = el("div", { class: "pane", role: "tabpanel" });
    // The release running, linked to its notes, at the foot of every view
    // (rule DASH-12).
    this._release = el("p", { class: "release" });
    this._body = el("div", { class: "body" }, this._stale, this._notice,
      el("div", { class: "head" }, this._statusRow, actions), this._confirm,
      el("div", { class: "card" }, this._tabRow, this._pane), this._release);
    root.append(this._body);
    if (this._updated) this._stale.hidden = false;
    this._paintTabs();
    this._paintPane();
  }

  _paintTabs() {
    this._tabRow.replaceChildren(...TABS.map((name) => el("button", {
      class: "tab", type: "button", role: "tab", "aria-selected": String(name === this._tab),
      onclick: () => { if (name !== this._tab) this._navigate(this._tabPath(name)); },
    }, name)));
    // On a narrow screen the row scrolls sideways; the open tab is brought
    // into its view. Only the row moves, never the page (rule DASH-12).
    const open = this._tabRow.querySelector('[aria-selected="true"]');
    if (open) {
      const row = this._tabRow;
      if (open.offsetLeft < row.scrollLeft) row.scrollLeft = open.offsetLeft;
      else if (open.offsetLeft + open.offsetWidth > row.scrollLeft + row.clientWidth) {
        row.scrollLeft = open.offsetLeft + open.offsetWidth - row.clientWidth;
      }
    }
  }

  // A name that opens a page of Home Assistant's own (rule DASH-15).
  _link(words, path) {
    return el("a", { class: "cause", href: path, onclick: (ev) => {
      if (ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.button) return;
      ev.preventDefault();
      this._navigate(path);
    } }, words);
  }

  // The bar's note: what happened, cleared after 30 seconds, as Device
  // Sentinel's (rule DASH-12).
  _say(words) {
    this._moreNote.textContent = words;
    clearTimeout(this._noteTimer);
    this._noteTimer = setTimeout(() => { this._moreNote.textContent = ""; }, NOTE_SECONDS * 1000);
  }

  _paintPane() {
    if (this._tab === "Causes") {
      this._pane.replaceChildren(this._periodRow, this._causes);
      this._paintCauses();
    } else {
      this._pane.replaceChildren(this._periodRow, this._figures, this._list);
      this._paintList();
    }
  }

  // Causes (rule DASH-13): each cause's stalls, time held up
  // and share of it, longest and typical, largest share first, for the
  // period chosen. A cause's name opens the Stalls view on its stalls.
  _paintCauses() {
    const today = this._today;
    if (!today) {
      this._causes.replaceChildren();
      return;
    }
    const period = periodFor(today);
    const title = el("h2", {}, "Causes");
    const rows = today.by_cause || [];
    if (!rows.length) {
      this._causes.replaceChildren(title, el("p", { class: "muted" }, period.none));
      return;
    }
    const held = today.held_seconds || 0;
    const summary = el("p", { class: "summary" },
      `${period.label}: ${plural(today.stalls, "stall", "stalls")}, ${fmtSeconds(held)} held up`
      + (today.start_up_stalls ? `, and ${today.start_up_stalls} while Home Assistant started.` : "."));
    const body = rows.map((row) => {
      const cause = today.causes[row.cause];
      const share = held > 0 ? (row.held_seconds / held) * 100 : 0;
      const bar = el("div", { class: "bar" }, el("div", {}));
      bar.firstChild.style.width = `${Math.min(share, 100)}%`;
      const link = el("a", { class: "cause", href: this._tabPath("Stalls"), onclick: (ev) => {
        ev.preventDefault();
        this._filters = { longer: 0, kind: "all", cause: cause.name };
        this._shownCount = this._pageSize || Infinity;
        this._remember();
        this._navigate(this._tabPath("Stalls"));
      } }, cause.name);
      return el("tr", {},
        el("td", {}, link, row.start_up_stalls ? el("span", { class: "tag" }, `and ${row.start_up_stalls} while starting`) : null),
        el("td", { class: "num" }, thousands(row.stalls)),
        el("td", { class: "num" }, row.stalls ? fmtSeconds(row.held_seconds) : "None"),
        el("td", {}, el("div", { class: "share" }, bar, el("span", { class: "pct" }, `${share < 1 && share > 0 ? "<1" : Math.round(share)}%`))),
        el("td", { class: `num ${row.stalls ? lengthBand(row.longest_seconds) : ""}` }, row.stalls ? fmtSeconds(row.longest_seconds) : "None"),
        el("td", { class: "num" }, row.stalls ? fmtSeconds(row.typical_seconds) : "None"));
    });
    this._causes.replaceChildren(title, summary, el("div", { class: "wide" }, el("table", {},
      el("thead", {}, el("tr", {},
        el("th", {}, "What Was Running"), el("th", { class: "num" }, "Stalls"), el("th", { class: "num" }, "Time Held Up"),
        el("th", {}, "Share"), el("th", { class: "num" }, "Longest"), el("th", { class: "num" }, "Typical"))),
      el("tbody", {}, body))));
  }

  _toggleMore(open) {
    const show = open === undefined ? this._moreMenu.hidden : open;
    this._moreMenu.hidden = !show;
    this._moreButton.setAttribute("aria-expanded", show ? "true" : "false");
  }

  // The view on screen, copied into a frame off the side of the screen
  // and printed from there, so the printout holds only the view and not
  // Home Assistant's sidebar and bars (rule DASH-12). Built with DOM
  // calls, as the rest of the page is: nothing is written as markup.
  _print() {
    const view = this._tab === "Stalls" && this._today ? periodFor(this._today).title : this._tab;
    const frame = document.createElement("iframe");
    frame.setAttribute("aria-hidden", "true");
    frame.setAttribute("tabindex", "-1");
    frame.style.cssText = "position:fixed;left:-10000px;top:0;width:1100px;height:600px;border:0;opacity:0";
    document.body.append(frame);
    const doc = frame.contentDocument;
    doc.title = `Latency Sentinel: ${view}`;
    const style = doc.createElement("style");
    style.textContent = STYLE + PRINT_STYLE;
    doc.head.append(style);
    const head = doc.createElement("div");
    head.className = "printhead";
    const title = doc.createElement("h1");
    title.textContent = `Latency Sentinel: ${view}`;
    const when = doc.createElement("p");
    when.textContent = `${this._readAt ? `Data as of ${longMoment(this._readAt)}. ` : ""}Printed ${longMoment(new Date())}.`;
    head.append(title, when);
    doc.body.append(head, doc.importNode(this._pane, true));
    const tabTitle = document.title;
    const done = () => {
      document.title = tabTitle;
      frame.remove();
    };
    frame.contentWindow.addEventListener("afterprint", done);
    // A browser names a saved PDF after the tab's title, so the tab
    // carries the name for the moment of printing.
    document.title = `Latency Sentinel - ${view}`;
    frame.contentWindow.focus();
    frame.contentWindow.print();
    document.title = tabTitle;
    // A browser that sends no afterprint keeps the frame until the next
    // print, which removes it first.
    if (this._printFrame && this._printFrame !== frame) this._printFrame.remove();
    this._printFrame = frame;
  }

  // Monitoring, turned on at once, or off after a question (rule DASH-11).
  // The page turns the integration's own switch, so a person who is not
  // an administrator is refused, the change is kept as an event, and the
  // switch reads the same everywhere.
  _monitoring() {
    const status = this._status || {};
    if (!status.monitoring) {
      this._setMonitoring(true);
      return;
    }
    this._confirm.replaceChildren(
      el("span", {}, "Turn off monitoring? No stalls are recorded while it is off."),
      el("button", { class: "pill", type: "button", onclick: () => this._setMonitoring(false) }, "Turn Off"),
      el("button", { class: "pill", type: "button", onclick: () => { this._confirm.hidden = true; } }, "Cancel"));
    this._confirm.hidden = false;
  }

  async _setMonitoring(on) {
    this._confirm.hidden = true;
    const entity = this._status && this._status.monitoring_entity;
    if (!entity) return;
    this._monitorButton.disabled = true;
    this._refused.textContent = "";
    try {
      await this._hass.callService("switch", on ? "turn_on" : "turn_off", { entity_id: entity });
      this._say(on ? "Monitoring turned on." : "Monitoring turned off.");
    } catch (err) {
      // Home Assistant's reason, beside the button that was refused
      // (rule DASH-11).
      this._refused.textContent = `Not changed: ${err.message || err.code || err}`;
    }
    this._monitorButton.disabled = false;
    await this._refresh();
  }

  _paintHead() {
    const status = this._status;
    const part = (label, colour, words) => el("div", { class: "card part" },
      el("div", { class: "label" }, label),
      el("div", { class: "state" }, el("span", { class: "dot", style: colour ? `background:${colour}` : "" }), words));
    const timing = TIMING[status.automation_timing] || [String(status.automation_timing || "off"), ""];
    this._statusRow.replaceChildren(
      part("Monitoring", status.monitoring ? "var(--success-color, #43a047)" : "", status.monitoring ? "on" : "off"),
      part("Automation Timing", timing[1], timing[0]));
    this._monitorButton.hidden = !status.monitoring_entity;
    this._monitorButton.textContent = status.monitoring ? "Turn Off Monitoring" : "Turn On Monitoring";
    if (this._readAt) this._asOf.textContent = `As of ${longMoment(this._readAt)}`;
    const release = status.release || {};
    const words = typeof release.words === "string" ? release.words : "";
    const url = typeof release.url === "string"
      && release.url.startsWith("https://github.com/TheThinkingHome/latency_sentinel/releases/tag/") ? release.url : null;
    this._release.replaceChildren(...(!words ? [] : url
      ? [el("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, words)] : [words]));
  }

  // Refresh lights as "Refresh: new data" once the server has kept
  // something the page has not read: a stall, or something that happened
  // (rule DASH-10). The page itself changes only when Refresh is pressed.
  _paintRefresh() {
    const fresh = this._latestMarker !== null && this._shownMarker !== null && this._latestMarker > this._shownMarker;
    this._refreshButton.classList.toggle("new", fresh);
    this._refreshButton.textContent = fresh ? "Refresh: new data" : "Refresh";
  }

  async _call(message) {
    return this._hass.connection.sendMessagePromise(message);
  }

  async _refresh() {
    this._refreshButton.disabled = true;
    try {
      const [status, today, stored] = await Promise.all([
        this._call({ type: "latency_sentinel/status" }),
        this._call(this._period === "today" && this._day
          ? { type: "latency_sentinel/period", period: "day", day: this._day }
          : { type: "latency_sentinel/period", period: this._period }),
        // The viewer's time choices as Home Assistant stores them; none
        // saved, or none readable, leaves Home Assistant's own.
        this._call({ type: "frontend/get_user_data", key: "language" }).catch(() => null),
      ]);
      const chosen = stored && stored.value;
      CLOCK.locale = chosen && typeof chosen === "object" ? chosen : {};
      this._status = status;
      this._readAt = new Date();
      this._noteServed(status.panel);
      this._shownMarker = status.marker;
      if (this._latestMarker === null || this._latestMarker < status.marker) this._latestMarker = status.marker;
      this._paintHead();
      this._paint(expand(today));
    } catch (err) {
      // What was on screen stays; the line says why it is not new.
      if (err && err.code === "not_kept") this._day = null;
      this._notice.replaceChildren(err && err.code === "not_loaded"
        ? "Latency Sentinel is not running. Check it on the Devices & Services page."
        : err && err.code === "not_kept" ? "That day is no longer kept. Press Today to go back to today."
          : "The figures could not be read. Press Refresh to try again.");
      this._notice.hidden = false;
    } finally {
      this._refreshButton.disabled = false;
      this._paintRefresh();
    }
  }

  async _subscribe() {
    try {
      this._unsubscribe = await this._hass.connection.subscribeMessage(
        (event) => {
          if (!event) return;
          this._noteServed(event.panel);
          if (Number.isFinite(event.marker)) {
            this._latestMarker = event.marker;
            this._paintRefresh();
          }
        },
        { type: "latency_sentinel/subscribe_changes" },
      );
    } catch (err) {
      // Nothing live from the server; Refresh still reads it all.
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
    this._updated = true;
    if (this._stale) this._stale.hidden = false;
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
      this._notice.replaceChildren("Monitoring is off. Press Turn On Monitoring to record stalls.");
      this._notice.hidden = false;
    } else {
      this._notice.hidden = true;
    }
    const period = periodFor(today);
    const startUp = today.start_up_stalls
      ? `and ${plural(today.start_up_stalls, "while Home Assistant started", "while Home Assistant started")}`
      : (period.key === "today" ? "since midnight" : null);
    let cost;
    if (today.own_seconds_per_hour === null) {
      cost = this._figure("Latency Sentinel's Own Cost", "Measuring",
        `The first figure comes 15 minutes after monitoring starts. Budget ${today.budget_seconds_per_hour} s an hour.`);
    } else {
      const used = today.budget_used_percent || 0;
      const band = costBand(used);
      const bar = el("div", { class: "meter", role: "img", "aria-label": `${used}% of the budget` },
        el("div", { class: band }));
      bar.firstChild.style.width = `${Math.min(used, 100)}%`;
      cost = this._figure("Latency Sentinel's Own Cost", `${today.own_seconds_per_hour.toFixed(2)} s/h`,
        `${Math.round(used)}% of the ${today.budget_seconds_per_hour} s an hour budget`, bar, band);
    }
    this._figures.replaceChildren(
      this._figure(period.count, thousands(today.stalls), startUp),
      this._figure("Time Held Up", fmtSeconds(today.held_seconds), "Home Assistant could not respond"),
      this._figure("Longest Stall", today.stalls ? fmtSeconds(today.longest_seconds) : "None", null),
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
      this._day = null;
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
    this._paintPane();
    this._keepMenusOnScreen();
  }

  // Back, the day, Forward and Today, then the period chip and what the
  // period covers, at the top of every view, as Device Sentinel's Daily
  // Brief (rule DASH-14). Back and Forward step a day at a time through
  // the 14 days kept; over a span of days there is nothing to step.
  _paintPeriod() {
    if (!this._periodBox) return;
    const reply = this._today;
    const span = SPANS.find((p) => p.key === this._period) || SPANS[0];
    const step = (words, day, label) => el("button", {
      class: "chip step", type: "button", "aria-disabled": String(!day), "aria-label": label,
      onclick: () => { if (day) this._goDay(day); },
    }, words);
    let label = span.label;
    let covers = "";
    if (reply) {
      const since = new Date(reply.since);
      if (reply.day) {
        label = reply.is_today ? `Today, ${fmtDay(since)}` : periodFor(reply).label;
        covers = reply.is_today ? `Midnight to ${fmtClock(new Date(reply.until))}, still running.` : "Midnight to midnight.";
      } else if (reply.period === "last_24_hours") {
        covers = `${fmtDay(since)}, ${fmtClock(since)} to now.`;
      } else {
        covers = `Midnight, ${fmtDay(since)}, to now.`;
      }
    }
    const isToday = this._period === "today" && !this._day;
    this._periodBox.replaceChildren(
      step("\u2039 Back", reply && reply.back, "The day before"),
      el("strong", { class: "dayname" }, label),
      step("Forward \u203a", reply && reply.forward, "The day after"),
      el("button", { class: "chip", type: "button", "aria-pressed": String(isToday), onclick: () => this._goDay(null) }, "Today"),
      this._chip("period", span.label, SPANS.map((p) => ({ value: p.key, label: p.label, chosen: this._period === p.key }))),
      el("span", { class: "covers" }, covers));
  }

  _goDay(day) {
    this._open = null;
    this._period = "today";
    this._day = day;
    this._remember();
    this._asOf.textContent = "Reading\u2026";
    this._paintPeriod();
    this._refresh();
  }

  _chips() {
    const f = this._filters;
    const longer = LONGER.map((t) => ({
      value: t, label: t ? `Longer Than ${t} s` : "All", chosen: f.longer === t,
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
      this._chip("longer", f.longer ? `Longer Than ${f.longer} s` : "Any Length", longer),
      this._chip("kind", kindLabel, kinds),
      this._chip("cause", f.cause === "all" ? "What Was Running" : f.cause, causes),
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
    const period = periodFor(today);
    const withDay = !["today", "yesterday", "day"].includes(period.key);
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
      chips.append(el("button", { class: "chip", type: "button", onclick: () => {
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
        el("td", { class: "time" }, fmtWhen(new Date(row.at), withDay)), el("td", { class: "num" }),
        el("td", { class: "what" }, row.event.words))
      : el("tr", {},
        el("td", { class: "time" }, fmtWhen(new Date(row.at), withDay),
          row.stall.during_start_up ? el("span", { class: "tag" }, "while starting") : null),
        el("td", { class: `num ${lengthBand(row.stall.seconds)}` }, fmtSeconds(row.stall.seconds)),
        el("td", {}, row.stall.link ? this._link(row.stall.cause, row.stall.link) : row.stall.cause,
          row.stall.library ? el("span", { class: "tag" }, row.stall.library) : null,
          row.stall.automations.length ? el("span", { class: "tag" }, "during ",
            ...row.stall.automations.flatMap((name, i) => [i ? ", " : "",
              row.stall.traces[i] ? this._link(name, row.stall.traces[i]) : name])) : null)));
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
      more.push(el("div", { class: "pager" },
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
    // How many are listed and in what order, as Device Sentinel's lists
    // say (rule DASH-06).
    const order = { ended: { desc: "newest first", asc: "oldest first" }, seconds: { desc: "longest first", asc: "shortest first" } };
    const summary = el("p", { class: "summary" }, `${filtering ? `${thousands(shown.length)} of ` : ""}`
      + `${thousands(today.list.length)} ${today.list.length === 1 ? "stall" : "stalls"}, ${order[this._sort.by][this._sort.dir]}.`);
    this._list.replaceChildren(title, chips, summary, ...notes, table, ...more);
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
    this._day = null;
    this._pageSize = 200;
    try {
      const kept = JSON.parse(window.localStorage.getItem(STORE_KEY) || "null");
      if (kept && SPANS.some((p) => p.key === kept.period)) this._period = kept.period;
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
