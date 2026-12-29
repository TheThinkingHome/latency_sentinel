// Copyright (C) 2026 James Lander, The Thinking Home
// Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
// Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
//   Repository: https://github.com/TheThinkingHome/latency_sentinel
// File: custom_components/latency_sentinel/frontend/panel.js, Version: 1.5.1 (2026-12-29)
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
// A step's time in a stall's outline (rule CAUSE-11): most steps take a
// few milliseconds, so under a second it is in milliseconds, to a tenth
// under 10 ms.
function fmtStep(seconds) {
  if (seconds === null || seconds === undefined) return "";
  if (seconds >= 1) return fmtSeconds(seconds);
  const ms = seconds * 1000;
  return ms < 10 ? `${ms.toFixed(1)} ms` : `${Math.round(ms)} ms`;
}

// A line's length: hours and minutes from an hour on (rule DASH-28).
function fmtLasted(seconds) {
  if (seconds < 3600) return fmtSeconds(seconds);
  const minutes = Math.round(seconds / 60);
  return minutes % 60 ? `${Math.floor(minutes / 60)} h ${minutes % 60} min` : `${minutes / 60} h`;
}

function fmtSeconds(seconds) {
  if (seconds === null || seconds === undefined) return "";
  if (seconds >= 60) {
    const minutes = Math.floor(seconds / 60);
    const rest = Math.round(seconds - minutes * 60);
    return rest ? `${minutes} min ${rest} s` : `${minutes} min`;
  }
  return `${seconds >= 10 ? seconds.toFixed(1) : seconds.toFixed(2)} s`;
}
// A number of seconds alone, for a range said in words (rule NOTE-04):
// thousandths below a hundredth, so a quick automation is not "0.00".
function fmtNumber(seconds) {
  if (seconds < 0.0005) return "under 0.001";
  if (seconds < 0.01) return seconds.toFixed(3);
  return seconds >= 10 ? seconds.toFixed(1) : seconds.toFixed(2);
}
// A run's time: an automation's steps can take thousandths of a second,
// which read as "under 0.01 s" rather than "0.00 s".
function fmtRun(seconds) {
  if (seconds === null || seconds === undefined) return "";
  return seconds < 0.005 ? "under 0.01 s" : fmtSeconds(seconds);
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
  { key: "python", label: "Python, Garbage Collection", test: (s) => s.kind === "python" },
  { key: "homeassistant", label: "Home Assistant", test: (s) => s.kind === "homeassistant" },
  { key: "another_thread", label: "Code Outside the Event Loop", test: (s) => s.kind === "another_thread" },
  { key: "paused", label: "Home Assistant Paused", test: (s) => s.kind === "paused" },
  { key: "piled_up", label: "Work Piling Up", test: (s) => s.waiting > 0 && !s.workers },
  { key: "workers", label: "Workers Busy", test: (s) => s.workers },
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
// The groups of lines between the stalls, each with its colour and its
// name in the key (rule DASH-19).
// A stall's row names this many runs it fell in, then counts the rest.
const RUNS_NAMED_IN_A_ROW = 3;
// Two presses of Refresh this close turn live on; while live the page
// reads again at most this often (rule DASH-10).
const LIVE_DOUBLE_PRESS_MS = 500;
const LIVE_EVERY_MS = 5000;
const GROUPS = [
  { key: "home_assistant", label: "Home Assistant" },
  { key: "integrations", label: "Integrations" },
  { key: "problems", label: "Problems" },
  { key: "backups", label: "Backups" },
  { key: "database", label: "Database" },
  { key: "updates", label: "Updates" },
  { key: "commands", label: "Commands" },
  { key: "workers", label: "Worker Threads Busy" },
];
const groupOf = (key) => GROUPS.find((g) => g.key === key) || GROUPS[0];
const GROUP_CHOICE = "group:";
// A wait for the worker threads, told as a line in words (rule LOOP-13).
const workersWords = (stall) => `Worker threads busy for ${fmtSeconds(stall.seconds)}, ${stall.waiting} `
  + `${stall.waiting === 1 ? "job" : "jobs"} waiting: ${stall.cause === "Many sources" ? "from many sources" : `mostly ${stall.cause}`}`;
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
  const doings = reply.doings || [];
  const working = reply.working_on || [];
  const whys = reply.whys || [];
  const cameUpon = reply.came_upon || [];
  const automations = reply.automations || [];
  const traces = reply.automation_links || [];
  // The stalls that held something someone may have felt (rule DASH-26).
  reply.feltStalls = new Set((reply.felt && reply.felt.stalls) || []);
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
    cleared: row[6] || 0,
    waiting: row[7] || 0,
    // A wait for the worker threads: listed, but not a stall (rule LOOP-13).
    workers: row[8] === 1,
    // What the integration was doing, in words (rule DASH-06).
    doing: row[9] >= 0 ? doings[row[9]] || null : null,
    // The entity or service call it was working on (rule CAUSE-09).
    working: row.length > 10 && row[10] >= 0 ? working[row[10]] || null : null,
    // Why, in plain words (rule CAUSE-10).
    why: row.length > 11 && row[11] >= 0 ? whys[row[11]] || null : null,
    // It overlapped one of Home Assistant's own backups (rule DASH-21).
    backup: row.length > 12 && row[12] === 1,
    // Whose code a garbage collection came upon (rule CAUSE-08).
    came_upon: row.length > 13 && row[13] >= 0 ? cameUpon[row[13]] || null : null,
  }));
  return reply;
}
// Names in a sentence: "A", "A and B", "A, B and C"; past ten, the
// first ten and how many more.
function wordsList(names) {
  const shown = names.length > 10 ? [...names.slice(0, 10), `${names.length - 10} more`] : names;
  return shown.length < 2 ? shown.join("") : `${shown.slice(0, -1).join(", ")} and ${shown[shown.length - 1]}`;
}

const thousands = (n) => n.toLocaleString("en-US");

function plural(count, one, many) {
  return `${thousands(count)} ${count === 1 ? one : many}`;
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
const TABS = ["Stalls", "Causes", "When", "Automations", "Devices", "Details", "Alerts"];
const TAB_SLUG = { "Stalls": "", "Causes": "causes", "When": "when", "Automations": "automations", "Devices": "devices", "Details": "details", "Alerts": "alerts" };
const TAB_BY_SLUG = Object.fromEntries(Object.entries(TAB_SLUG).map(([name, slug]) => [slug, name]));
// The Settings page, opened from the ⋮ menu, at its own address but not
// on the row of views (rule DASH-22).
TAB_BY_SLUG.settings = "Settings";
// The integration's own page, where Configure is one click away, linked
// from the Settings page (rule DASH-22).
// How many held-up and holding runs the Automations view shows at a time.
const RUNS_AT_A_TIME = 100;
// The device columns the Devices view sorts by, and the value each sorts on.
const DEVICE_SORTS = {
  name: (d) => d.name.toLowerCase(),
  commands: (d) => d.commands,
  typical: (d) => d.typical_ms ?? -1,
  longest: (d) => d.longest_ms ?? -1,
  home: (d) => d.home_typical_ms ?? -1,
  held: (d) => d.held,
  no_answer: (d) => d.no_answer,
  failed: (d) => d.failed,
};
// The automation columns the Automations view sorts by, the value each
// sorts on, and which way it sorts first (rule DASH-17).
const AUTOMATION_SORTS = {
  name: [(a) => a.name.toLowerCase(), "asc"],
  runs: [(a) => a.runs, "desc"],
  delayed: [(a) => a.delayed, "desc"],
  delaying: [(a) => a.delaying, "desc"],
  usual: [(a) => a.usual_seconds ?? -1, "desc"],
  slowest: [(a) => a.slowest_seconds ?? -1, "desc"],
};
// Whether a name holds what was typed in a Find box, case and accents
// set aside (rule DASH-24).
function plainWords(text) {
  return String(text || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
}
function found(words, ...names) {
  const wanted = plainWords(words).trim();
  return !wanted || names.some((name) => plainWords(name).includes(wanted));
}
// How long the bar's note stays (rule DASH-12).
const NOTE_SECONDS = 30;
// The wiki, and the page that explains each view, each heading of the
// Settings page, the outline and the Monitoring switch (rule DASH-27).
// Each opens in a new tab.
const WIKI = "https://github.com/TheThinkingHome/latency_sentinel/wiki/";
const TAB_HELP = {
  Stalls: "Stalls-and-Why-They-Happen",
  Causes: "How-Latency-Sentinel-Works#how-a-cause-is-named",
  When: "Looking-Up-a-Slow-Moment",
  Automations: "Late-Automations",
  Devices: "Slow-Devices",
  Details: "Looking-Up-a-Slow-Moment",
  Alerts: "Alerts",
};
const SETTINGS_HELP = {
  storage: "How-Long-History-Is-Kept",
  budget: "Processor-Budget",
  floors: "Alerts#each-device-gets-its-own-alert-floor",
};
const OUTLINE_HELP = "Each-Step-Inside-a-Stall";
const GARBAGE_HELP = "Garbage-Collection";
const MONITORING_HELP = "The-Monitoring-Switch";
const wikiLink = (page, words) => el("a", { class: "wiki", href: `${WIKI}${page}`, target: "_blank", rel: "noopener noreferrer" }, words);
// The wiki section on giving an automation an id (rule DASH-23).
const WIKI_NO_ID = "https://github.com/TheThinkingHome/latency_sentinel/wiki/Late-Automations#an-automation-is-missing";
const SETTINGS_PATH = "/config/integrations/integration/latency_sentinel";
// The step kept for a command from an automation with no id (rule LOOP-19).
const STEP_NO_ID = "no id";
// The automation timing as the status tile says it, and its dot.
const TIMING = {
  "full": ["full", "var(--success-color, #43a047)"],
  "stalled runs only": ["stalled runs only", "var(--warning-color, #ffa600)"],
  "paused": ["paused", "var(--warning-color, #ffa600)"],
  "off": ["off", ""],
};

// Each kind on the Alerts view: its title and what it is (rule NOTE-01).
// Device and Combined Latency are timed by Device Sentinel: where it is
// set up, which devices it times; where not, that it is needed and where
// to get it (rule NOTE-02).
const NEEDS_DEVICE_SENTINEL = new Set(["device_latency", "combined_latency"]);
const DS_TIMES_URL = "https://github.com/TheThinkingHome/device_sentinel/wiki/Automation-Events#response-event";
const DS_GET_URL = "https://my.home-assistant.io/redirect/hacs_repository/?owner=TheThinkingHome&repository=device_sentinel&category=integration";
const ANNOUNCE_WORDS = {
  device_latency: ["Device Latency", "Latency caused by the device or its network."],
  command_latency: ["Command Latency", "Latency caused within Home Assistant while sending the command."],
  combined_latency: ["Combined Latency", "Latency caused within Home Assistant while sending the command and by the device executing it."],
  home_assistant_latency: ["Home Assistant Latency", "Latency caused when Home Assistant freezes, making everything wait until the freeze ends."],
  automations_delayed: ["Automations & Scripts Delayed", "Latency caused when an automation or script takes longer than its usual time."],
  automations_delaying: ["Automations & Scripts Delaying Others", "Latency caused when one of the automation's or script's actions freezes Home Assistant, holding up everything else."],
  slow_updates: ["Slow Updates", "Latency caused when an integration's update takes longer than the time between its updates."],
};
// The learned kinds' own lines (rule NOTE-04): what was timed, and who
// has an alert floor.
const LEARNED_WORDS = {
  device_latency: ["your devices took", "Each device is assigned its own alert floor based on its individual statistics."],
  combined_latency: ["your devices took", "Each device is assigned its own alert floor based on its individual statistics."],
  automations_delayed: ["your automations and scripts took", "Each automation and script is assigned its own alert floor based on its individual statistics."],
};
const LEARNED_HELP = "Be conservative. 0% already filters out normal latency.";
// What a test alert did, in words: each speaker spoke or why not.
function testWords(reply) {
  if (!reply.speakers.length) return "Test event sent. No speaker is ticked under Speak On.";
  const each = reply.speakers.map((one) => (one.spoke ? `${one.name} spoke` : `${one.name} could not speak (${one.why})`));
  return `Test sent: ${each.join(", ")}.`;
}
// How long after the last change the settings are kept.
const ANNOUNCE_SAVE_MS = 600;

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

// An SVG element, for the lines joining a stall's outline (rule CAUSE-11).
function svgEl(tag, attrs = {}) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  return node;
}

// The outline's geometry: one row's height, one level's indent, and where
// the first level's dot sits.
const OUTLINE_ROW = 26;
const OUTLINE_INDENT = 20;
const OUTLINE_LEFT = 10;

// The parts of a cause's time on Causes, and on Details' outline bars
// (rules CAUSE-11, DASH-13), in the order shown.
const SPLIT_PARTS = [
  ["template", "templates"],
  ["state", "states saved"],
  ["automation", "automations and scripts"],
  ["garbage collection", "garbage collection"],
  ["own", "its own code"],
  ["not attributed", "not attributed"],
];

// The class of a part whose name is more than one word.
const SPLIT_CLASS = { "not attributed": "unseen", "garbage collection": "garbage" };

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
  .tabs { position: relative; display: flex; gap: 2px; padding: 0 8px; border-bottom: 1px solid var(--divider-color); overflow-x: auto;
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
    background: var(--ls-solid); border: 1px solid var(--divider-color); border-radius: 12px;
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
  button.card.figure.press { font: inherit; color: inherit; text-align: left; cursor: pointer; }
  button.card.figure.press:hover { border-color: var(--primary-color); }
  button.card.figure.press:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
  button.card.figure.press[aria-pressed="true"] { border-color: var(--primary-color); box-shadow: inset 0 0 0 1px var(--primary-color); }
  .help { margin: 0 0 6px; text-align: right; font-size: 13px; }
  a.wiki { color: var(--primary-color); text-decoration: none; }
  a.wiki:hover { text-decoration: underline; }
  h3 a.wiki { font-size: 13px; font-weight: 400; margin-left: 8px; }
  .label a.wiki { color: inherit; text-decoration: underline dotted; }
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
  td.num.long, table.kv td.long { color: var(--error-color, #db4437); font-weight: 500; }
  table.kv td.mid { color: var(--warning-color, #ffa600); font-weight: 500; }
  .chips { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; padding: 4px 10px 8px; }
  .chip-wrap { position: relative; }
  .chip { display: inline-flex; align-items: center; gap: 6px; border: 1px solid var(--divider-color);
    border-radius: 14px; min-height: 28px; padding: 0 11px; font-size: 14px; font-weight: 400; max-width: 280px;
    background: transparent; color: var(--primary-text-color); }
  .chip > span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .chip.set { border-color: var(--primary-color); background: rgba(var(--rgb-primary-color, 3, 169, 244), 0.12); }
  .menu { position: absolute; z-index: 5; top: calc(100% + 4px); left: 0; min-width: 240px; max-width: min(420px, 90vw);
    max-height: 320px; overflow-y: auto; padding: 4px 0; background: var(--ls-solid);
    border: 1px solid var(--divider-color); border-radius: 8px; box-shadow: 0 4px 12px rgba(0, 0, 0, 0.2); }
  .menu button { display: flex; justify-content: space-between; gap: 12px; width: 100%; padding: 8px 14px;
    border: 0; background: transparent; color: var(--primary-text-color); font-size: 14px; font-weight: 400; text-align: left; }
  .menu button:hover { background: var(--secondary-background-color, rgba(127, 127, 127, 0.1)); }
  .menu button.chosen { font-weight: 500; color: var(--primary-color); }
  .menu button:disabled { color: var(--disabled-text-color, #bdbdbd); cursor: default; }
  .menu .count { color: var(--secondary-text-color); font-variant-numeric: tabular-nums; flex-shrink: 0; white-space: nowrap; }
  @media (min-width: 601px) { .menu button > span:first-child { white-space: nowrap; } }
  .shown { font-size: 13px; color: var(--secondary-text-color); }
  .sort:not(.on)::after { content: " \u2195"; opacity: 0.45; }
  .find { display: flex; align-items: center; gap: 8px; margin: 0 10px 10px; }
  .find input { flex: 0 1 320px; min-width: 0; font: inherit; color: var(--primary-text-color); background: var(--card-background-color);
    border: 1px solid var(--divider-color); border-radius: 18px; padding: 6px 12px; }
  .find input:focus { outline: 2px solid var(--primary-color); outline-offset: -1px; }
  .find .count { color: var(--secondary-text-color); font-size: 13px; }
  .sort { border: 0; background: transparent; padding: 0; font: inherit; letter-spacing: inherit; text-transform: inherit; color: inherit; cursor: pointer; }
  .sort.on { color: var(--primary-text-color); }
  tr.event td { color: var(--secondary-text-color); font-size: 13px; }
  tr.event td.what { border-left: 3px solid var(--primary-color); padding-left: 7px; }
  /* Each group of lines has its own colour, from Home Assistant's theme,
     named in the key above the list (rule DASH-19). */
  /* Fixed, never the theme's, so no theme can make two groups alike (rule DASH-19). */
  .g-home_assistant { --line: #039be5; } /* light blue */
  .g-integrations { --line: #ff5722; } /* deep orange: grey read like the brown beside it on a light theme */
  .g-problems { --line: #795548; } /* brown: the theme's error colour read as orange beside pink */
  .g-backups { --line: #43a047; } /* green */
  .g-database { --line: #009688; } /* teal */
  .g-updates { --line: #e91e63; } /* pink */
  .g-commands { --line: #ffc107; } /* amber */
  .g-workers { --line: #9c27b0; } /* purple */
  tr.event td.what[class*="g-"] { border-left-color: var(--line); }
  .key { display: flex; flex-wrap: wrap; gap: 4px 14px; margin: 4px 0 8px; color: var(--secondary-text-color); font-size: 13px; }
  .key span { border-left: 3px solid var(--line); padding-left: 6px; }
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
  .chart { padding: 4px 10px 0; }
  .chart .scale { font-size: 12px; color: var(--secondary-text-color); }
  .chart .cols { display: grid; grid-template-columns: repeat(24, 1fr); gap: 4px; height: 180px; align-items: end;
    border-bottom: 1px solid var(--divider-color); }
  .chart .col { height: 100%; display: flex; flex-direction: column; justify-content: flex-end; }
  .chart .col:hover { background: rgba(127,127,127,0.08); }
  .chart .held { background: var(--primary-color); border-radius: 2px 2px 0 0; }
  .chart .starting { background: var(--primary-color); opacity: 0.35; }
  .chart .ticks { display: grid; grid-template-columns: repeat(24, 1fr); gap: 4px; font-size: 12px; color: var(--secondary-text-color); }
  .chart .tick { white-space: nowrap; overflow: visible; }
  .when .note { margin-top: 10px; }
  table.grid { width: auto; }
  table.grid td.cell { width: 22px; min-width: 22px; height: 22px; padding: 0; border: 2px solid var(--card-background-color); }
  table.grid td.cell.on { background: color-mix(in srgb, var(--primary-color) var(--share), transparent); }
  table.grid td.cell.on.starting { opacity: 0.5; }
  table.grid th.hourhead { padding: 4px 0; font-size: 11px; letter-spacing: 0; text-transform: none; }
  table.grid td.dayname { white-space: nowrap; }
  .opener { background: none; border: 0; padding: 0; color: inherit; font: inherit; cursor: pointer; white-space: nowrap; }
  tr.runparts td { background: var(--secondary-background-color, rgba(127,127,127,0.06)); }
  .parts { display: flex; flex-wrap: wrap; gap: 16px 40px; padding: 4px 0; }
  .stages { display: grid; grid-template-columns: auto auto; gap: 4px 16px; align-content: start; }
  .stage { display: contents; }
  .label { color: var(--secondary-text-color); font-size: 14px; }
  .steps { display: flex; flex-direction: column; gap: 4px; }
  .steps .step { display: flex; gap: 10px; align-items: baseline; flex-wrap: wrap; }
  .steptime { min-width: 6.5em; text-align: right; font-variant-numeric: tabular-nums; }
  table.kv { width: auto; }
  table.kv th, table.kv td { vertical-align: baseline; }
  table.kv th { text-transform: none; letter-spacing: 0; font-size: 14px; white-space: nowrap; }
  table.kv tr:last-child th { border-bottom: 0; }
  .tag.felt.mid { color: var(--warning-color, #ffa600); border-color: currentColor; }
  .tag.felt.long { color: var(--error-color, #db4437); border-color: currentColor; }
  .why { margin-left: 8px; color: var(--secondary-text-color); font-style: italic; } /* why it stalled (rule CAUSE-10) */
  .doing { margin-left: 8px; color: var(--secondary-text-color); } /* what the integration was doing (rule DASH-06) */
  .outline { position: relative; margin: 4px 10px 8px; }
  .outline svg.lines { position: absolute; left: 0; top: 0; overflow: visible; pointer-events: none; }
  .outline svg.lines path { fill: none; stroke: var(--secondary-text-color); stroke-width: 1.5; opacity: 0.6; }
  .outline svg.lines circle { fill: var(--primary-color); }
  .outline svg.lines circle.unseen { fill: var(--disabled-text-color, #999); }
  .orow { display: grid; grid-template-columns: minmax(0, 1fr) 5.5em minmax(60px, 28%); align-items: center; gap: 8px; height: ${OUTLINE_ROW}px; }
  .orow .olabel { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .orow .olabel .tag { margin-left: 6px; }
  .orow.root .olabel { font-weight: 500; }
  .orow.unseen .olabel { color: var(--secondary-text-color); font-style: italic; }
  .orow .num { text-align: right; font-variant-numeric: tabular-nums; }
  .obar { height: 8px; border-radius: 4px; background: var(--divider-color); overflow: hidden; }
  .obar > div, .splitbar > div { height: 100%; }
  /* The outline's own colours, the same in every theme, light or dark,
     so no two parts share one (rules CAUSE-11, DASH-13). */
  :host { --ls-garbage: #ec4899; --ls-template: #3b82f6; --ls-state: #f59e0b; --ls-automation: #10b981; --ls-own: #8b5cf6; --ls-unseen: #94a3b8; --ls-root: #64748b; }
  /* A menu is never see-through, though a theme's cards may be: the card's
     colour over the page's. */
  :host { --ls-solid: linear-gradient(var(--card-background-color, #fff), var(--card-background-color, #fff)), var(--primary-background-color, #fff); }
  .part-template { background: var(--ls-template); }
  .part-state { background: var(--ls-state); }
  .part-automation { background: var(--ls-automation); }
  .part-garbage { background: var(--ls-garbage); }
  .part-own { background: var(--ls-own); }
  .part-root { background: var(--ls-root); }
  .part-unseen { background: repeating-linear-gradient(135deg, var(--ls-unseen) 0 3px, transparent 3px 6px); }
  .splitbar { display: flex; height: 8px; border-radius: 4px; overflow: hidden; background: var(--divider-color); min-width: 80px; }
  .split .words { font-size: 12px; color: var(--secondary-text-color); margin-top: 2px; }
  .legend { display: flex; flex-wrap: wrap; gap: 12px; font-size: 12px; color: var(--secondary-text-color); margin: 0 10px 6px; }
  .legend span:not(.lead)::before { content: ""; display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 4px; vertical-align: -1px; background: var(--swatch); }
  ol.where { margin: 0; padding: 0 10px 0 40px; font-family: var(--code-font-family, monospace); font-size: 13px; overflow-wrap: anywhere; }
  ol.where li { padding: 2px 0; }
  table.linebars { table-layout: auto; }
  table.linebars th { text-transform: none; letter-spacing: 0; font-size: 14px; }
  table.linebars + h3, table.kv + h3 { margin-top: 18px; }
  table.linebars tr:last-child th { border-bottom: 0; }
  table.linebars td.bar { width: 60%; vertical-align: middle; }
  .linebar { height: 10px; min-width: 2px; border-radius: 3px; background: var(--line, var(--primary-color)); }
  ol.owners { margin: 0; padding: 0 10px 0 40px; }
  ol.owners li { padding: 2px 0; }
  .autos h2 + p, .details h2 + p { margin-top: 0; }
  .autos .wide + h2, .details ol + h2, .details p + h2, .autos .wide + .pager + h2 { margin-top: 18px; }
  h3.section { margin: 8px 0 0; padding: 0 10px; font-size: 16px; font-weight: 500; }
  .devs .wide + h3, .devs .note + h3, .devs .summary + .wide + h3 { margin-top: 18px; }
  .announce .top { display: flex; flex-wrap: wrap; gap: 12px 28px; align-items: flex-start; padding: 0 10px 12px; }
  .announce .top label { display: flex; align-items: center; gap: 8px; margin: 2px 0; }
  .announce .top .group .what { margin-bottom: 2px; }
  .announce input[type="number"] { width: 3.6em; }
  .announce input, .announce select { font: inherit; color: var(--primary-text-color); background: var(--card-background-color);
    border: 1px solid var(--divider-color); border-radius: 4px; padding: 3px 5px; }
  .announce input[type="checkbox"] { width: 18px; height: 18px; accent-color: var(--primary-color); }
  .announce td { vertical-align: top; }
  .announce .say { display: inline-flex; align-items: center; gap: 6px; white-space: nowrap; }
  .announce .what { color: var(--secondary-text-color); font-size: 13px; }
  .announce .count { white-space: nowrap; }
  .announce tr.unready .say { opacity: 0.45; }
  .announce .timedby a { color: var(--primary-color); }
  .announce input.percent { width: 4.6em; }
  .announce button.testalert { margin-top: 8px; }
  .announce .testresult { max-width: 22em; white-space: normal; }
  .announce .every { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; max-width: 100%; }
  .announce .top select { max-width: 100%; }
  .announce .normal { margin-top: 4px; }
  .announce button.linkish { font: inherit; color: var(--primary-color); background: none; border: 0; padding: 0; cursor: pointer; text-align: left; }
  .announce button.linkish:hover { text-decoration: underline; }
  .announce ul.stoodout { margin: 4px 0 0; padding-left: 18px; color: var(--secondary-text-color); font-size: 13px; white-space: normal; }
  .settingspage .setting { border-top: 1px solid var(--divider-color); padding: 6px 10px; }
  .settingspage .heading { background: none; border: 0; color: inherit; cursor: pointer;
    font-size: 16px; padding: 8px 0; display: flex; gap: 12px; align-items: baseline; width: 100%; text-align: left; }
  .settingspage .foot { border-top: 1px solid var(--divider-color); padding: 12px 10px 4px; }
  .settingspage .waiting { font-size: 13px; color: var(--primary-color); }
  .settingspage .field { padding: 6px 0 10px; }
  .settingspage .name { font-weight: 500; }
  .settingspage .what { color: var(--secondary-text-color); font-size: 13px; margin: 2px 0 6px; }
  .settingspage .say { display: inline-flex; align-items: center; gap: 8px; }
  .settingspage .say .what { margin: 0; }
  .settingspage input[type="number"] { width: 4.5em; font: inherit; color: var(--primary-text-color); background: var(--card-background-color);
    border: 1px solid var(--divider-color); border-radius: 4px; padding: 3px 5px; }
  .settingspage input[type="checkbox"] { width: 18px; height: 18px; accent-color: var(--primary-color); }
  .settingspage .choices label { display: flex; align-items: center; gap: 8px; margin: 4px 0; }
  .settingspage .refused { color: var(--error-color, #db4437); margin: 4px 0; }
  .settingspage .pill:disabled { opacity: 0.45; }
  @media (max-width: 600px) {
    .announce table, .announce tbody, .announce tr, .announce td { display: block; width: auto; }
    .announce thead { display: none; }
    .announce tr { padding: 8px 0; border-bottom: 1px solid var(--divider-color); }
    .announce td { border: 0; padding: 3px 10px; }
    .announce td[data-label]::before { content: attr(data-label); display: inline-block; width: 6em; color: var(--secondary-text-color); }
    .announce td.count .what { display: inline; }
    .announce td.count .what::before { content: ", "; }
  }
  .answerbar { position: relative; display: flex; height: 10px; min-width: 160px; border-radius: 3px;
    background: var(--divider-color); overflow: visible; }
  .answerbar .home { background: var(--primary-color); }
  .answerbar .stall { background: var(--error-color, #db4437); }
  .answerbar .device { background: var(--success-color, #43a047); }
  .answerbar .usual { position: absolute; top: -3px; bottom: -3px; width: 2px; background: var(--primary-text-color); }
  .answerwords { margin-top: 4px; font-size: 13px; color: var(--secondary-text-color); }
  table.answers td { vertical-align: top; }
  .answerkey span { border-left-width: 10px; }
  .k-home { --line: var(--primary-color); }
  .k-stall { --line: var(--error-color, #db4437); }
  .k-device { --line: var(--success-color, #43a047); }
  .k-usual { --line: var(--primary-text-color); }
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
  .pill.reading { opacity: 0.6; }
  .tag.backup { color: var(--info-color, #039be5); }
  .pill.refresh { touch-action: manipulation; }
  .pill.live::before { content: ""; display: inline-block; width: 8px; height: 8px; border-radius: 4px; margin-right: 6px; background: var(--success-color, #43a047); }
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
  td .muted { padding: 0; }
  td.startonly { color: var(--secondary-text-color); }
  .list { overflow-x: auto; }
  @media (max-width: 600px) {
    .body { padding: 12px; }
    th, td { padding: 8px 10px; }
    .figure .value { font-size: 24px; }
    /* On a phone, what was running goes under its time and length, not
       off the side. */
    table.stalls, table.stalls thead, table.stalls tbody { display: block; }
    table.stalls tr { display: grid; grid-template-columns: 1fr auto; border-bottom: 1px solid var(--divider-color); }
    table.stalls tr > * { border-bottom: 0; }
    table.stalls tr > :nth-child(3) { grid-column: 1 / -1; padding-top: 0; overflow-wrap: anywhere; }
    table.stalls thead tr > :nth-child(3) { display: none; }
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
    this._traced = null;
    this._loadedFrom = PANEL_FILE;
    this._unsubscribe = null;
    this._onUpdated = () => this._showStale();
    this._open = null;
    this._today = null;
    this._tab = "Stalls";
    this._stallAsked = null;
    this._autos = null;
    this._autosFor = null;
    this._autosOpen = new Set();
    this._autosShown = RUNS_AT_A_TIME;
    this._devs = null;
    this._devsFor = null;
    this._devsSort = { by: "typical", dir: "desc" };
    // The Automations table's order: the server's until a heading is
    // pressed (rule DASH-17).
    this._autosSort = { by: null, dir: "desc" };
    // What is typed in each view's Find box, kept while the dashboard is
    // open (rule DASH-24).
    this._autosFind = "";
    this._devsFind = "";
    // A device asked for from a command's line, found once the devices
    // are read (rule DASH-25).
    this._devsFindDevice = null;
    this._autosFindBox = this._findBox("Find an automation or script", () => this._autosFind, (words) => {
      this._autosFind = words;
      this._autosShown = RUNS_AT_A_TIME;
      this._paintAutos();
    });
    this._devsFindBox = this._findBox("Find a device or integration", () => this._devsFind, (words) => {
      this._devsFind = words;
      this._paintDevs();
    });
    this._devOpen = null;
    this._devAnswers = null;
    this._stallShown = null;
    this._stallFor = null;
    // A coloured line asked for from the Stalls list: when and its kind.
    this._lineAsked = null;
    this._stale = null;
    this._updated = false;
    this._latestMarker = null;
    this._shownMarker = null;
    // Live: off at every start; a double press of Refresh turns it on
    // (rule DASH-10).
    this._live = false;
    this._lastPress = 0;
    this._liveTimer = null;
    this._liveReadAt = 0;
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
    const slug = ((route && route.path) || "").replace(/^\//, "").split("/")[0].split("?")[0];
    const tab = TAB_BY_SLUG[slug] || "Stalls";
    // A stall asked for by when it ended, from the Stalls list (rule DASH-18).
    const query = new URLSearchParams(window.location.search);
    const asked = Number(query.get("stall")) || null;
    // A coloured line, by when it was kept and its kind (rule DASH-28).
    const line = query.get("line") ? `${query.get("line")}|${query.get("kind") || ""}` : null;
    if (tab === this._tab && asked === this._stallAsked && line === this._lineAsked) return;
    this._tab = tab;
    this._stallAsked = asked;
    this._lineAsked = line;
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
    this._setLive(false);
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
        this._navigate(`${this._base || "/latency-sentinel"}/settings`);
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
    this._refreshButton = el("button", { class: "pill refresh", type: "button", onclick: () => this._pressRefresh() }, "Refresh");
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
    this._when = el("section", { class: "when", "aria-label": "When" });
    this._autosBox = el("section", { class: "autos", "aria-label": "Automations" });
    this._devsBox = el("section", { class: "devs", "aria-label": "Devices" });
    this._details = el("section", { class: "details", "aria-label": "Details" });
    this._annBox = el("section", { class: "announce", "aria-label": "Alerts" });
    this._setBox = el("section", { class: "settingspage", "aria-label": "Settings" });
    // Which headings are open, the changes not yet saved, and what each
    // heading last said (rule DASH-22).
    this._setOpen = new Set();
    this._setDraft = {};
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
  // A happening's words, with a command's entity opening the Devices
  // view at its device and the automation or script that sent it opening
  // the Automations view at it, each found and the device opened, in the
  // same period (rule DASH-25).
  _eventWords(event) {
    const links = Array.isArray(event.links) ? event.links : [];
    let rest = String(event.words || "");
    const parts = [];
    for (const link of links) {
      const at = rest.indexOf(link.words);
      if (!link.words || at < 0) continue;
      parts.push(rest.slice(0, at));
      const path = this._tabPath(link.view === "devices" ? "Devices" : "Automations");
      parts.push(el("a", { class: "cause", href: path, title: link.view === "devices" ? "Open this device on Devices" : "Open this automation on Automations", onclick: (ev) => {
        if (ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.button) return;
        ev.preventDefault();
        if (link.view === "devices") {
          this._devsFindDevice = { device: link.device, words: link.words };
          this._devOpen = link.device;
        } else {
          this._autosFind = link.find || link.words;
          this._autosShown = RUNS_AT_A_TIME;
        }
        this._navigate(path);
      } }, link.words));
      rest = rest.slice(at + link.words.length);
    }
    parts.push(rest);
    return parts;
  }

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
    if (this._tab !== "Alerts") this._annShown = false;
    if (this._tab !== "Settings") this._setShown = false;
    if (this._tab === "Causes") {
      this._pane.replaceChildren(this._periodRow, this._causes);
      this._paintCauses();
    } else if (this._tab === "When") {
      this._pane.replaceChildren(this._periodRow, this._when);
      this._paintWhen();
    } else if (this._tab === "Automations") {
      // Read again each time the view is opened, so it is never an older
      // read (rule DASH-17).
      this._autosFor = null;
      this._pane.replaceChildren(this._periodRow, this._autosBox);
      this._paintAutos();
      this._loadAutos();
    } else if (this._tab === "Devices") {
      // Read again each time the view is opened (rule DASH-20).
      this._devsFor = null;
      this._pane.replaceChildren(this._periodRow, this._devsBox);
      this._paintDevs();
      this._loadDevs();
    } else if (this._tab === "Details") {
      this._pane.replaceChildren(this._periodRow, this._details);
      this._paintDetails();
    } else if (this._tab === "Settings") {
      // Read when opened, and taken from a save's reply; never redrawn by a live
      // refresh, so nothing typed is drawn over (rule DASH-22).
      this._pane.replaceChildren(this._setBox);
      if (!this._setShown) {
        this._setShown = true;
        this._loadSettings();
      }
    } else if (this._tab === "Alerts") {
      // Settings, not a period: no period chip (rule NOTE-02). Read when
      // the view is opened, never again while it is open, so a live
      // refresh never redraws a box being changed.
      this._pane.replaceChildren(this._annBox);
      if (!this._annShown) {
        this._annShown = true;
        this._loadAnnouncements();
      }
    } else {
      this._pane.replaceChildren(this._periodRow, this._figures, this._list);
      this._paintList();
    }
    // How to read this view, on the wiki (rule DASH-27).
    if (TAB_HELP[this._tab]) {
      const help = el("p", { class: "help" }, wikiLink(TAB_HELP[this._tab], "How to read this tab \u2197"));
      if (this._pane.firstChild === this._periodRow) this._periodRow.after(help); else this._pane.prepend(help);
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
      // A cause seen only while Home Assistant started has nothing to
      // count apart from that: said once, not as a row of zeros.
      if (!row.stalls && row.start_up_stalls) {
        return el("tr", {},
          el("td", {}, link, el("span", { class: "tag" }, `${row.start_up_stalls} while starting`)),
          el("td", { class: "startonly", colspan: "6" }, "Only while Home Assistant was starting"));
      }
      return el("tr", {},
        el("td", {}, link, row.start_up_stalls ? el("span", { class: "tag" }, `and ${row.start_up_stalls} while starting`) : null,
          // How many of its stalls fell during a backup (rule DASH-21).
          row.during_backups ? el("span", { class: "tag backup" },
            row.during_backups === row.stalls ? "all during backups" : `${thousands(row.during_backups)} during backups`) : null),
        el("td", { class: "num" }, thousands(row.stalls)),
        el("td", { class: "num" }, row.stalls ? fmtSeconds(row.held_seconds) : "None"),
        el("td", {}, el("div", { class: "share" }, bar, el("span", { class: "pct" }, `${share < 1 && share > 0 ? "<1" : Math.round(share)}%`))),
        el("td", { class: `num ${row.stalls ? lengthBand(row.longest_seconds) : ""}` }, row.stalls ? fmtSeconds(row.longest_seconds) : "None"),
        el("td", { class: "num" }, row.stalls ? fmtSeconds(row.typical_seconds) : "None"),
        el("td", { class: "split" }, this._splitCell(row, cause.kind)));
    });
    const swatch = { template: "var(--ls-template)", state: "var(--ls-state)", automation: "var(--ls-automation)", "garbage collection": "var(--ls-garbage)", own: "var(--ls-own)", "not attributed": "var(--ls-unseen)" };
    const legend = el("p", { class: "legend" }, el("span", { class: "lead" }, "Where the time went:"),
      ...SPLIT_PARTS.map(([key, words]) => {
        const item = el("span", {}, words[0].toUpperCase() + words.slice(1));
        item.style.setProperty("--swatch", swatch[key]);
        return item;
      }));
    this._causes.replaceChildren(title, summary, legend, el("div", { class: "wide" }, el("table", {},
      el("thead", {}, el("tr", {},
        el("th", {}, "What Was Running"), el("th", { class: "num" }, "Stalls"), el("th", { class: "num" }, "Time Held Up"),
        el("th", {}, "Share"), el("th", { class: "num" }, "Longest"), el("th", { class: "num" }, "Typical"),
        el("th", {}, "Where the Time Went"))),
      el("tbody", {}, body))));
  }

  // Where a cause's time went (rule DASH-13): templates, states saved,
  // automations and scripts, Python's garbage collection, its own code
  // and time not attributed, from its stalls with steps
  // recorded; how many those were when not all.
  _splitCell(row, kind) {
    const split = row.split;
    if (!split || !split.stalls) return el("span", { class: "muted" }, "No steps recorded");
    const whole = SPLIT_PARTS.reduce((sum, [key]) => sum + (split[key] || 0), 0);
    if (whole <= 0) return el("span", { class: "muted" }, "No steps recorded");
    const bar = el("div", { class: "splitbar" });
    const words = [];
    for (const [key, called] of SPLIT_PARTS) {
      // Garbage collection has no code of its own: it is whoever's code
      // it came upon (rule CAUSE-08).
      const name = key === "own" && kind === "python" ? "other code" : called;
      const share = ((split[key] || 0) / whole) * 100;
      if (share <= 0) continue;
      const piece = el("div", { class: `part-${SPLIT_CLASS[key] || key}`, title: `${name}: ${Math.round(share)}%` });
      piece.style.width = `${share}%`;
      bar.append(piece);
      if (share >= 5) words.push(`${name} ${Math.round(share)}%`);
    }
    const text = words.join(", ");
    return [bar, el("div", { class: "words" }, text.charAt(0).toUpperCase() + text.slice(1),
      split.stalls < row.stalls ? `; from ${thousands(split.stalls)} of ${thousands(row.stalls)} stalls` : "")];
  }

  _stallPath(at) {
    return `${this._tabPath("Details")}?stall=${Math.round(at)}`;
  }

  _linePath(event) {
    return `${this._tabPath("Details")}?line=${encodeURIComponent(event.at)}&kind=${encodeURIComponent(event.kind)}`;
  }

  // The period's key, so a view's own read is made once for what is shown.
  _periodKey() {
    return `${this._period}|${this._day || ""}|${this._readAt ? this._readAt.getTime() : ""}`;
  }

  _periodAsked() {
    return this._period === "today" && this._day ? { period: "day", day: this._day } : { period: this._period };
  }

  // When (rule DASH-16): the time Home Assistant was held up, hour by
  // hour. One day, or the last 24 hours, is a bar for each hour; a span
  // of days is a row for each day, an hour to a square.
  _paintWhen() {
    const today = this._today;
    if (!today) {
      this._when.replaceChildren();
      return;
    }
    const period = periodFor(today);
    const title = el("h2", {}, "When");
    if (!today.list.length) {
      this._when.replaceChildren(title, el("p", { class: "muted" }, period.none));
      return;
    }
    const parts = clockFormatter("en-CA", { year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", hourCycle: "h23" });
    const hours = new Map();
    for (const stall of today.list) {
      // A wait for the workers did not hold Home Assistant (rule LOOP-13).
      if (stall.workers) continue;
      const bits = Object.fromEntries(parts.formatToParts(new Date(stall.ended)).map((p) => [p.type, p.value]));
      const key = `${bits.year}-${bits.month}-${bits.day}|${Number(bits.hour)}`;
      const hour = hours.get(key) || { held: 0, starting: 0, stalls: 0, longest: 0 };
      if (stall.during_start_up) hour.starting += stall.seconds;
      else {
        hour.held += stall.seconds;
        hour.longest = Math.max(hour.longest, stall.seconds);
      }
      hour.stalls += 1;
      hours.set(key, hour);
    }
    const hourName = (h) => (clockHour12() ? `${h % 12 || 12} ${h < 12 ? "AM" : "PM"}` : `${String(h).padStart(2, "0")}:00`);
    const words = (h, hour) => `${hourName(h)}: ${plural(hour.stalls, "stall", "stalls")}, ${fmtSeconds(hour.held)} held up`
      + (hour.starting ? `, and ${fmtSeconds(hour.starting)} while Home Assistant started` : "");
    // The hours in order: one day's 24, the last 24 hours from the first,
    // or each day's for a span.
    const sinceBits = Object.fromEntries(parts.formatToParts(new Date(today.since)).map((p) => [p.type, p.value]));
    const firstDay = `${sinceBits.year}-${sinceBits.month}-${sinceBits.day}`;
    const empty = { held: 0, starting: 0, stalls: 0, longest: 0 };
    let chart;
    if (["today", "yesterday", "day", "last_24_hours"].includes(today.period)) {
      const slots = [];
      const start = new Date(today.since).getTime();
      for (let i = 0; i < 24; i += 1) {
        const at = today.period === "last_24_hours" ? new Date(start + i * 3600000) : null;
        const bits = at ? Object.fromEntries(parts.formatToParts(at).map((p) => [p.type, p.value])) : null;
        const day = bits ? `${bits.year}-${bits.month}-${bits.day}` : firstDay;
        const h = bits ? Number(bits.hour) : i;
        slots.push({ h, hour: hours.get(`${day}|${h}`) || empty });
      }
      chart = this._bars(slots, hourName, words);
    } else {
      chart = this._grid(hours, firstDay, hourName, words);
    }
    const busiest = [...hours.entries()].sort((a, b) => b[1].held - a[1].held)[0];
    const [busyKey, busy] = busiest;
    const busyHour = Number(busyKey.split("|")[1]);
    const busyDay = ["today", "yesterday", "day"].includes(today.period) ? "" : `${fmtDay(new Date(`${busyKey.split("|")[0]}T12:00:00Z`))}, `;
    const summary = el("p", { class: "summary" },
      `Busiest hour: ${busyDay}${hourName(busyHour)}, ${fmtSeconds(busy.held)} held up in ${plural(busy.stalls, "stall", "stalls")}.`);
    const key = chart.classList.contains("chart")
      ? "Each column is one hour, as high as the time Home Assistant was held up. The fainter part is stalls while Home Assistant started."
      : "Each square is one hour; the darker, the longer Home Assistant was held up. Press a day to see it alone.";
    this._when.replaceChildren(title, summary, chart, el("p", { class: "note" }, key));
  }

  // One column for each hour, as high as the time held up; the part
  // while Home Assistant started is lighter. Drawn with the page's own
  // boxes, so the text is the page's size at any width.
  _bars(slots, hourName, words) {
    const most = Math.max(0.001, ...slots.map((s) => s.hour.held + s.hour.starting));
    const columns = slots.map((slot) => {
      const column = el("div", { class: "col", title: words(slot.h, slot.hour) });
      const held = el("div", { class: "held" });
      held.style.height = `${(slot.hour.held / most) * 100}%`;
      const starting = el("div", { class: "starting" });
      starting.style.height = `${(slot.hour.starting / most) * 100}%`;
      column.append(starting, held);
      return column;
    });
    const labels = slots.map((slot) => el("div", { class: "tick" }, slot.h % 3 === 0 ? hourName(slot.h) : ""));
    return el("div", { class: "chart", role: "img", "aria-label": "Time held up, hour by hour" },
      el("div", { class: "scale" }, fmtSeconds(most)),
      el("div", { class: "cols" }, ...columns),
      el("div", { class: "ticks" }, ...labels));
  }

  _grid(hours, firstDay, hourName, words) {
    const days = [];
    const most = Math.max(0.001, ...[...hours.values()].map((h) => h.held + h.starting));
    const start = new Date(`${firstDay}T12:00:00Z`);
    const count = this._today.period === "last_14_days" ? 14 : 7;
    for (let i = 0; i < count; i += 1) {
      const d = new Date(start.getTime() + i * 86400000);
      days.push(d.toISOString().slice(0, 10));
    }
    const head = el("tr", {}, el("th", {}, "Day"), ...Array.from({ length: 24 }, (_, h) =>
      el("th", { class: "hourhead" }, h % 3 === 0 ? hourName(h) : "")), el("th", { class: "num" }, "Held Up"));
    const body = days.map((day) => {
      let total = 0;
      const cells = Array.from({ length: 24 }, (_, h) => {
        const hour = hours.get(`${day}|${h}`);
        if (!hour) return el("td", { class: "cell" });
        total += hour.held;
        const share = Math.round(((hour.held + hour.starting) / most) * 100);
        const cell = el("td", { class: hour.held ? "cell on" : "cell on starting", title: words(h, hour) });
        cell.style.setProperty("--share", `${Math.max(share, 8)}%`);
        return cell;
      });
      const name = `${clockFormatter("en-US", { weekday: "short", timeZone: "UTC" }).format(new Date(`${day}T12:00:00Z`))}, ${fmtDay(new Date(`${day}T12:00:00Z`))}`;
      const open = el("a", { class: "cause", href: this._tabPath("When"), onclick: (ev) => {
        ev.preventDefault();
        this._goDay(day);
      } }, name);
      return el("tr", {}, el("td", { class: "dayname" }, open), ...cells, el("td", { class: "num" }, total ? fmtSeconds(total) : "None"));
    });
    return el("div", { class: "wide" }, el("table", { class: "grid" }, el("thead", {}, head), el("tbody", {}, body)));
  }

  // Automations (rule DASH-17): read when the view is opened, for the
  // period shown.
  async _loadAutos() {
    const key = this._periodKey();
    if (this._autosFor === key || !this._today) return;
    this._autosFor = key;
    this._autos = null;
    this._paintAutos();
    try {
      const [reply] = await Promise.all([
        this._call({ type: "latency_sentinel/automations", ...this._periodAsked() }), this._readTraced()]);
      if (this._autosFor !== key) return;
      this._autos = reply;
    } catch (err) {
      if (this._autosFor !== key) return;
      this._autos = { error: "The automations could not be read. Press Refresh to try again." };
    }
    this._autosShown = RUNS_AT_A_TIME;
    if (this._tab === "Automations") this._paintAutos();
  }

  _paintAutos() {
    const title = el("h2", {}, "Automations");
    const reply = this._autos;
    // Automations written in YAML with no id leave no trace, so they are
    // named here rather than missing without a word (rule DASH-23).
    const untimed = reply && reply.untimed && reply.untimed.length ? el("p", { class: "note untimed" },
      `${reply.untimed.length === 1 ? "1 automation can't" : `${thousands(reply.untimed.length)} automations can't`}`
      + ` be timed because ${reply.untimed.length === 1 ? "it has" : "they have"} no id: ${wordsList(reply.untimed)}. `,
      el("a", { href: WIKI_NO_ID, target: "_blank", rel: "noopener noreferrer" }, "How to give an automation an id")) : null;
    if (!reply) {
      this._autosBox.replaceChildren(title, el("p", { class: "muted" }, "Reading\u2026"));
      return;
    }
    if (reply.error) {
      this._autosBox.replaceChildren(title, el("p", { class: "muted" }, reply.error));
      return;
    }
    const period = periodFor(reply);
    if (!reply.automations.length) {
      this._autosBox.replaceChildren(title, el("p", { class: "muted" }, reply.automation_timing === "off"
        ? "Automation timing is off while monitoring is off." : `No automation or script ran ${period.none.replace(/^No stalls /, "").replace(/\.$/, "")}.`), ...(untimed ? [untimed] : []));
      return;
    }
    const summary = el("p", { class: "summary" },
      `${thousands(reply.runs_total)} runs, ${thousands(reply.stalled_runs)} held up by a stall or holding others up${
        reply.queued_runs ? `, ${thousands(reply.queued_runs)} held up by ${reply.queued_runs === 1 ? "its" : "their"} own previous run` : ""}.`);
    const notes = untimed ? [untimed] : [];
    if (reply.automation_timing === "paused" || reply.automation_timing === "stalled runs only") {
      notes.push(el("p", { class: "note" }, reply.automation_timing === "paused"
        ? "Automation timing is paused by the budget, so runs since are not timed."
        : "Only runs a stall touched are kept while the budget asks for less, so the counts are low."));
    }
    const name = (a) => this._traceLink(a.name, a.link);
    // Two automations of one name are told apart by their entity.
    const seen = new Set();
    const twice = new Set();
    for (const a of reply.automations) (seen.has(a.name) ? twice : seen).add(a.name);
    // Found by name or entity, in the order chosen (rules DASH-17, DASH-24).
    const words = this._autosFind;
    let automations = reply.automations.filter((a) => found(words, a.name, a.entity_id));
    if (this._autosSort.by && AUTOMATION_SORTS[this._autosSort.by]) {
      const [value] = AUTOMATION_SORTS[this._autosSort.by];
      const sign = this._autosSort.dir === "desc" ? -1 : 1;
      automations = [...automations].sort((a, b) => {
        const x = value(a);
        const y = value(b);
        return (x < y ? -1 : x > y ? 1 : 0) * sign || a.name.localeCompare(b.name);
      });
    }
    const runsFound = reply.runs.filter((run) => found(words, run.name, run.called_by));
    const refocus = this._placeFind(this._autosFindBox, words.trim()
      ? `${thousands(automations.length)} of ${thousands(reply.automations.length)} automations and scripts, ${thousands(runsFound.length)} of ${thousands(reply.runs.length)} runs` : "");
    const findBox = this._autosFindBox;
    const none = words.trim() && !automations.length
      ? el("p", { class: "muted" }, `No automation or script matches \u201c${words.trim()}\u201d.`) : null;
    const table = none || el("div", { class: "wide" }, el("table", {},
      el("thead", {}, el("tr", {}, this._autoSortHeading("name", "Automation", false), this._autoSortHeading("runs", "Runs", true),
        this._autoSortHeading("delayed", "Held Up", true), this._autoSortHeading("delaying", "Holding Others Up", true),
        this._autoSortHeading("usual", "Usual", true), this._autoSortHeading("slowest", "Slowest", true))),
      el("tbody", {}, automations.map((a) => el("tr", {},
        el("td", {}, name(a), a.kind === "script" ? el("span", { class: "tag" }, "script") : null,
          // A script another run called has its own line, with who called it.
          a.called ? el("span", { class: "tag" }, `called by ${a.called_by.join(", ")}`) : null,
          twice.has(a.name) ? el("span", { class: "tag" }, a.entity_id) : null),
        el("td", { class: "num" }, thousands(a.runs)),
        el("td", { class: "num" }, a.delayed ? thousands(a.delayed) : "None"),
        el("td", { class: "num" }, a.delaying ? thousands(a.delaying) : "None"),
        el("td", { class: "num" }, fmtRun(a.usual_seconds)),
        el("td", { class: "num" }, fmtRun(a.slowest_seconds)))))));
    const runsTitle = el("h2", {}, "Held-Up and Holding Runs");
    if (!runsFound.length) {
      this._autosBox.replaceChildren(title, summary, ...notes, findBox, table, runsTitle,
        el("p", { class: "muted" }, reply.runs.length ? `No held-up or holding run matches \u201c${words.trim()}\u201d.`
          : "No run was held up by a stall or held others up."));
      refocus();
      return;
    }
    const shown = runsFound.slice(0, this._autosShown);
    const withDay = !["today", "yesterday", "day"].includes(reply.period);
    const rows = [];
    for (const run of shown) {
      const open = this._autosOpen.has(run.started + run.name);
      const what = [
        run.delayed_by.length ? `held up by ${run.delayed_by.map((by) => (by === "Many sources" ? "many sources" : by)).join(", ")}` : "",
        run.delaying.length ? `holding up ${run.delaying.join(", ")}` : "",
        run.queued_seconds ? `waited ${fmtRun(run.queued_seconds)} for its own previous run` : "",
      ].filter(Boolean).join("; ");
      rows.push(el("tr", { class: open ? "run open" : "run" },
        el("td", { class: "time" }, el("button", { class: "opener", type: "button", "aria-expanded": String(open), onclick: () => {
          const key = run.started + run.name;
          if (this._autosOpen.has(key)) this._autosOpen.delete(key);
          else this._autosOpen.add(key);
          this._paintAutos();
        } }, `${open ? "\u25BE" : "\u25B8"} ${fmtWhen(new Date(run.started), withDay)}`)),
        el("td", {}, this._traceLink(run.name, run.link),
          run.called_by ? el("span", { class: "tag" }, `within ${run.called_by}`) : null,
          run.felt ? el("span", { class: `tag felt ${run.felt === "felt everywhere" ? "long" : "mid"}` }, run.felt) : null),
        // Twice its usual time and half a second more is yellow.
        el("td", { class: `num ${run.normal_seconds !== null && run.own_seconds >= run.normal_seconds * 2
          && run.own_seconds - run.normal_seconds >= 0.5 ? "mid" : ""}` }, fmtRun(run.own_seconds)),
        el("td", { class: "num" }, run.normal_seconds === null ? "Learning" : fmtRun(run.normal_seconds)),
        el("td", {}, what)));
      if (open) rows.push(el("tr", { class: "runparts" }, el("td", { colspan: "5" }, this._runParts(run))));
    }
    const more = [];
    if (runsFound.length > shown.length) {
      more.push(el("div", { class: "pager" },
        el("span", { class: "shown" }, `Showing ${thousands(shown.length)} of ${thousands(runsFound.length)} runs`),
        el("button", { class: "chip", type: "button", onclick: () => { this._autosShown += RUNS_AT_A_TIME; this._paintAutos(); } },
          `Show ${RUNS_AT_A_TIME} more`),
        el("button", { class: "chip", type: "button", onclick: () => { this._autosShown = Infinity; this._paintAutos(); } }, "Show all")));
    }
    this._autosBox.replaceChildren(title, summary, ...notes, findBox, table, runsTitle,
      el("p", { class: "summary" }, "Newest first. Press a run to see its stages and its three slowest steps."),
      el("div", { class: "wide" }, el("table", {},
        el("thead", {}, el("tr", {}, el("th", {}, "Started"), el("th", {}, "Automation"), el("th", { class: "num" }, "Took"),
          el("th", { class: "num" }, "Usual"), el("th", {}, "What Happened"))),
        el("tbody", {}, rows))), ...more);
    refocus();
  }

  // A run's stages and its slowest steps, the step inside a script
  // under the script that waited for it (rule DASH-17).
  _runParts(run) {
    const stage = (label, seconds, atMost = false) => (seconds === null || seconds === undefined ? null
      : el("div", { class: "stage" }, el("span", { class: "label" }, label),
        el("span", {}, `${atMost ? "at most " : ""}${fmtRun(seconds)}`)));
    // Each step on its own line; the step inside a script it waited for
    // on the line below, set in under it.
    const steps = (list, depth) => list.flatMap((step) => [
      el("div", { class: "step", style: `margin-left:${depth * 24}px` },
        el("span", { class: "steptime" }, `${step.at_most ? "at most " : ""}${fmtRun(step.seconds)}`),
        el("span", {}, step.kind === "step" ? "A step" : step.kind === "condition" ? "A condition"
          : step.kind === "queued" ? "Waiting for its own previous run" : step.kind),
        step.path ? el("span", { class: "tag" }, step.path) : null),
      ...(step.inside ? steps([step.inside], depth + 1) : []),
    ]);
    return el("div", { class: "parts" },
      el("div", { class: "stages" },
        // Known only as "at most" when Home Assistant's own timer could
        // not be read (rule AUTO-10).
        stage("Trigger to start", run.stages.trigger_to_start, run.stages.trigger_to_start_at_most),
        stage("Conditions", run.stages.conditions),
        stage("Actions", run.stages.actions), stage("Waiting on purpose", run.stages.waiting_on_purpose),
        run.stages.waiting_for_its_previous_run ? stage("Waiting for its own previous run", run.stages.waiting_for_its_previous_run) : null),
      run.slowest_steps.length ? el("div", { class: "steps" }, el("div", { class: "label" }, "Slowest Steps"), ...steps(run.slowest_steps, 0)) : null,
      // What set it off, and each stall that held it: at which step,
      // whose, on what and why (rule AUTO-11).
      (run.trigger || (run.held || []).length) ? el("div", { class: "steps" },
        run.trigger ? el("div", { class: "label" }, `Set off by ${run.trigger}`) : null,
        (run.held || []).length ? el("div", { class: "label" }, "Held By") : null,
        ...(run.held || []).map((h) => el("div", { class: "step" },
          el("span", { class: "steptime" }, fmtRun(h.seconds)),
          el("span", {}, [h.caused ? "its own step, " : "", h.by,
            h.working_on ? ` (on ${h.working_on})` : "", h.why ? `, ${h.why}` : ""].join("")),
          h.step ? el("span", { class: "tag" }, h.step) : null))) : null);
  }

  // Devices (rule DASH-20): Device Sentinel's answers to commands, by
  // integration and by device, read when the view is opened, for the
  // period shown.
  async _loadDevs() {
    const key = this._periodKey();
    if (this._devsFor === key || !this._today) return;
    this._devsFor = key;
    this._devs = null;
    this._devAnswers = null;
    this._paintDevs();
    try {
      const reply = await this._call({ type: "latency_sentinel/devices", ...this._periodAsked() });
      if (this._devsFor !== key) return;
      this._devs = reply;
    } catch (err) {
      if (this._devsFor !== key) return;
      this._devs = { error: "The devices could not be read. Press Refresh to try again." };
    }
    if (this._tab === "Devices") {
      this._paintDevs();
      if (this._devOpen && this._devs.devices && this._devs.devices.some((d) => d.device === this._devOpen)) {
        this._loadAnswers(this._devOpen);
      } else {
        this._devOpen = null;
      }
    }
  }

  // A device's answers, read when it is opened (rule DASH-02).
  async _loadAnswers(device) {
    const key = `${this._devsFor}|${device}`;
    this._devAnswers = { key, reply: null };
    this._paintDevs();
    let reply;
    try {
      reply = await this._call({ type: "latency_sentinel/device_answers", device, ...this._periodAsked() });
    } catch (err) {
      reply = { error: "This device's answers could not be read. Press Refresh to try again." };
    }
    if (!this._devAnswers || this._devAnswers.key !== key) return;
    this._devAnswers = { key, reply };
    if (this._tab === "Devices") this._paintDevs();
  }

  // A Find box (rule DASH-24): one input kept for the life of the
  // dashboard, so typing keeps its place while the view is drawn again.
  _findBox(label, read, changed) {
    const input = el("input", { type: "search", placeholder: label, "aria-label": label, autocomplete: "off", spellcheck: "false" });
    input.addEventListener("input", () => changed(input.value));
    const count = el("span", { class: "count", "aria-live": "polite" });
    const box = el("div", { class: "find", role: "search" }, input, count);
    box.read = read;
    box.input = input;
    box.count = count;
    return box;
  }

  // The Find box put back in a view drawn again, its words and focus kept.
  _placeFind(box, words) {
    const input = box.input;
    const focused = this.shadowRoot && this.shadowRoot.activeElement === input;
    const caret = focused ? input.selectionStart : null;
    if (input.value !== box.read()) input.value = box.read();
    box.count.textContent = words || "";
    return () => {
      if (focused) {
        input.focus();
        if (caret !== null) input.setSelectionRange(caret, caret);
      }
    };
  }

  _autoSortHeading(key, label, numeric) {
    const on = this._autosSort.by === key;
    const arrow = on ? (this._autosSort.dir === "desc" ? " \u2193" : " \u2191") : "";
    return el("th", { class: numeric ? "num" : "", "aria-sort": on ? (this._autosSort.dir === "desc" ? "descending" : "ascending") : "none" },
      el("button", { class: on ? "sort on" : "sort", type: "button", onclick: () => {
        this._autosSort = on ? { by: key, dir: this._autosSort.dir === "desc" ? "asc" : "desc" } : { by: key, dir: AUTOMATION_SORTS[key][1] };
        this._paintAutos();
      } }, label + arrow));
  }

  _devSortHeading(key, label, numeric) {
    const on = this._devsSort.by === key;
    const arrow = on ? (this._devsSort.dir === "desc" ? " ↓" : " ↑") : "";
    return el("th", { class: numeric ? "num" : "", "aria-sort": on ? (this._devsSort.dir === "desc" ? "descending" : "ascending") : "none" },
      el("button", { class: on ? "sort on" : "sort", type: "button", onclick: () => {
        this._devsSort = on ? { by: key, dir: this._devsSort.dir === "desc" ? "asc" : "desc" } : { by: key, dir: key === "name" ? "asc" : "desc" };
        this._paintDevs();
      } }, label + arrow));
  }

  // The Settings page (rule DASH-22): the settings screen's own settings
  // under headings, each closed until pressed, with Configure's words.
  async _loadSettings() {
    this._setPage = null;
    this._paintSettings();
    try {
      this._setPage = await this._call({ type: "latency_sentinel/settings", ...(this._hass && this._hass.language ? { language: this._hass.language } : {}) });
    } catch (err) {
      this._setPage = { error: "The settings could not be read. Press Refresh to try again." };
    }
    if (this._tab === "Settings") this._paintSettings();
  }

  async _saveSettings() {
    this._setSaving = true;
    this._setError = null;
    this._paintSettings();
    let reply;
    try {
      reply = await this._call({ type: "latency_sentinel/settings/save", changes: this._setDraft,
        ...(this._hass && this._hass.language ? { language: this._hass.language } : {}) });
    } catch (err) {
      reply = { saved: false, error: "The settings could not be saved. Try again." };
    }
    this._setSaving = false;
    if (reply.saved) {
      this._setDraft = {};
      // The reply carries the page as saved.
      if (reply.page) this._setPage = reply.page;
      this._say("Saved.");
    } else {
      this._setError = reply.error;
    }
    this._paintSettings();
  }

  _paintSettings() {
    const head = el("h2", {}, "Settings");
    const configure = el("p", { class: "note" }, "These are the settings in Configure. ",
      this._link("Open Latency Sentinel in Home Assistant's settings", SETTINGS_PATH));
    const page = this._setPage;
    if (!page) { this._setBox.replaceChildren(head, el("p", { class: "muted" }, "Reading\u2026")); return; }
    if (page.error) { this._setBox.replaceChildren(head, el("p", { class: "muted" }, page.error)); return; }
    const valueOf = (field) => (field.id in this._setDraft ? this._setDraft[field.id] : field.value);
    const change = (field, value) => {
      const same = JSON.stringify(value) === JSON.stringify(field.value);
      if (same) delete this._setDraft[field.id]; else this._setDraft[field.id] = value;
      this._paintSettings();
    };
    const control = (field) => {
      if (field.kind === "number") {
        const input = el("input", { type: "number", min: String(field.min), max: String(field.max), step: String(field.step || 1),
          value: String(valueOf(field)), "aria-label": field.name, onchange: (ev) => {
            const number = Number(ev.target.value);
            if (!(number >= field.min && number <= field.max)) { ev.target.value = String(valueOf(field)); return; }
            change(field, number);
          } });
        return el("span", { class: "say" }, input, field.unit, el("span", { class: "what" }, `${field.min} to ${field.max}`));
      }
      if (field.kind === "switch") {
        const box = el("input", { type: "checkbox", "aria-label": field.name, onchange: (ev) => change(field, ev.target.checked) });
        box.checked = Boolean(valueOf(field));
        return el("div", { class: "choices" }, el("label", {}, box, "On"));
      }
      return el("div", { class: "choices" }, ...field.choices.map((choice) => {
        const box = el("input", { type: "checkbox", "aria-label": choice.name, onchange: (ev) => {
          const now = valueOf(field).filter((v) => v !== choice.value);
          change(field, ev.target.checked ? [...now, choice.value] : now);
        } });
        box.checked = valueOf(field).includes(choice.value);
        return el("label", {}, box, choice.name);
      }));
    };
    const dirty = Object.keys(this._setDraft).length > 0;
    const headings = page.headings.map((heading) => {
      const open = this._setOpen.has(heading.id);
      const waiting = heading.fields.some((f) => f.id in this._setDraft);
      const toggle = el("button", { type: "button", class: "heading", "aria-expanded": String(open), onclick: () => {
        if (open) this._setOpen.delete(heading.id); else this._setOpen.add(heading.id);
        this._paintSettings();
      } }, `${open ? "\u25be" : "\u25b8"} ${heading.title}`, waiting ? el("span", { class: "waiting" }, "Not saved yet") : null);
      if (!open) return el("div", { class: "setting" }, toggle);
      return el("div", { class: "setting" }, toggle,
        SETTINGS_HELP[heading.id] ? el("p", { class: "help" }, wikiLink(SETTINGS_HELP[heading.id], "About these settings \u2197")) : null,
        ...heading.fields.map((field) => el("div", { class: "field" },
          el("div", { class: "name" }, field.name), field.help ? el("div", { class: "what" }, field.help) : null, control(field))));
    });
    // One Save for the page, greyed with nothing to save.
    const save = el("button", { type: "button", class: `pill${dirty ? " new" : ""}`, onclick: () => this._saveSettings() },
      this._setSaving ? "Saving\u2026" : "Save");
    save.disabled = !dirty || this._setSaving;
    const foot = el("div", { class: "foot" },
      this._setError ? el("p", { class: "refused" }, this._setError) : null,
      el("div", { class: "actions" }, save));
    this._setBox.replaceChildren(head, configure, ...headings, foot);
  }

  // Announcements (rule NOTE-02): what is told, as an event, spoken, or
  // both, each with its threshold, and how often each would have fired
  // yesterday. Kept a moment after the last change.
  async _loadAnnouncements() {
    this._ann = null;
    this._paintAnnouncements();
    try {
      this._ann = await this._call({ type: "latency_sentinel/announcements" });
    } catch (err) {
      this._ann = { error: "The alert settings could not be read. Press Refresh to try again." };
    }
    if (this._tab === "Alerts") this._paintAnnouncements();
  }

  _changeAnnouncements(change) {
    change(this._ann.settings);
    clearTimeout(this._annTimer);
    this._annTimer = setTimeout(() => this._saveAnnouncements(), ANNOUNCE_SAVE_MS);
  }

  async _testAnnouncement(button, result) {
    button.disabled = true;
    button.textContent = "Sending\u2026";
    try {
      if (this._annTimer) { clearTimeout(this._annTimer); this._annTimer = null; await this._saveAnnouncements(); }
      const reply = await this._call({ type: "latency_sentinel/announcements/test" });
      const words = testWords(reply);
      result.textContent = words;
      this._say(words);
    } catch (err) {
      result.textContent = "The test could not be sent. Press Refresh and try again.";
    }
    button.disabled = false;
    button.textContent = "Send Test Alert";
  }

  async _saveAnnouncements() {
    const asked = this._ann.settings;
    try {
      const reply = await this._call({ type: "latency_sentinel/announcements/save", settings: asked });
      if (this._ann.settings !== asked) return;
      this._ann.counts = reply.counts;
      this._ann.counted_day = reply.counted_day;
      this._paintAnnouncementCounts();
      this._say("Alerts saved");
    } catch (err) {
      this._say("The alerts could not be saved. Check the numbers and try again.");
    }
  }

  _paintAnnouncements() {
    const title = el("h2", {}, "Alerts");
    const reply = this._ann;
    if (!reply) {
      this._annBox.replaceChildren(title, el("p", { class: "muted" }, "Reading\u2026"));
      return;
    }
    if (reply.error) {
      this._annBox.replaceChildren(title, el("p", { class: "muted" }, reply.error));
      return;
    }
    const chosen = reply.settings;
    const box = (checked, change, label) => {
      const input = el("input", { type: "checkbox", "aria-label": label, onchange: (ev) => this._changeAnnouncements((s) => change(s, ev.target.checked)) });
      input.checked = checked;
      return input;
    };
    const seconds = (value, change, label) => el("input", {
      type: "number", min: "0.1", max: "300", step: "0.1", value: String(value), "aria-label": label,
      onchange: (ev) => {
        const number = Number(ev.target.value);
        if (!(number >= 0.1 && number <= 300)) { ev.target.value = String(value); return; }
        this._changeAnnouncements((s) => change(s, number));
      },
    });
    // A learned kind's box: a percentage of each one's alert floor, any
    // number; the floors are kept by Latency Sentinel (rule NOTE-04).
    const percent = (value, change, label) => {
      let last = value;
      return el("input", {
        type: "number", step: "1", value: String(value), "aria-label": label, class: "percent",
        onchange: (ev) => {
          const number = Number(ev.target.value);
          if (ev.target.value === "" || !Number.isFinite(number)) { ev.target.value = String(last); return; }
          last = number;
          this._changeAnnouncements((s) => change(s, number));
        },
      });
    };
    const clock = (value, change, label) => el("input", {
      type: "time", value, "aria-label": label, onchange: (ev) => { if (ev.target.value) this._changeAnnouncements((s) => change(s, ev.target.value)); },
    });
    // One box for each voice assistant, by its friendly name (rule NOTE-01).
    const voices = reply.voice_assistants.length
      ? reply.voice_assistants.map((one) => el("label", { class: "voice" },
          box(chosen.speakers.includes(one.entity_id), (s, on) => {
            s.speakers = on ? [...new Set([...s.speakers, one.entity_id])] : s.speakers.filter((id) => id !== one.entity_id);
          }, `Speak on ${one.name}`), one.name))
      : [el("span", { class: "muted" }, "No voice assistant or media player found")];
    // What a speaker that is not a voice assistant speaks with, and how
    // often each kind may be spoken (rule NOTE-06).
    const engineList = reply.speech_engines || [];
    const engines = engineList.length
      ? el("select", { "aria-label": "Speak with", onchange: (ev) => this._changeAnnouncements((s) => { s.speak_with = ev.target.value; }) },
        ...engineList.map((one, index) => {
          const option = el("option", { value: one.entity_id }, one.name);
          option.selected = chosen.speak_with ? chosen.speak_with === one.entity_id : index === 0;
          return option;
        }))
      : el("span", { class: "muted" }, "No text-to-speech engine found: only voice assistants can speak");
    let lastEvery = chosen.speak_every_minutes || 0;
    const minutes = el("input", {
      type: "number", min: "0", max: "1440", step: "1", value: String(lastEvery), "aria-label": "Speak each kind at most once every, in minutes",
      onchange: (ev) => {
        const number = Number(ev.target.value);
        if (ev.target.value === "" || !Number.isInteger(number) || number < 0 || number > 1440) { ev.target.value = String(lastEvery); return; }
        lastEvery = number;
        this._changeAnnouncements((s) => { s.speak_every_minutes = number; });
      },
    });
    // Send Test Alert (rule NOTE-07): what is chosen is kept first, then
    // said, and each speaker's result shown.
    const testResult = el("div", { class: "what testresult", "aria-live": "polite" });
    const testButton = el("button", { class: "pill testalert", onclick: () => this._testAnnouncement(testButton, testResult) },
      "Send Test Alert");
    const top = el("div", { class: "top" },
      el("label", {}, box(chosen.on, (s, on) => { s.on = on; }, "Alerts on"), "On"),
      el("div", { class: "group" }, el("div", { class: "what" }, "Speak On"), ...voices, testButton, testResult),
      el("div", { class: "group" }, el("div", { class: "what" }, "Speak With"), engines,
        el("label", { class: "every" }, "Speak each kind at most once every", minutes, "minutes"),
        el("div", { class: "what" }, "0 speaks every one.")),
      el("div", { class: "group" }, el("div", { class: "what" }, "Quiet Hours"),
        el("span", { class: "say" }, clock(chosen.quiet_from, (s, at) => { s.quiet_from = at; }, "Quiet from"),
          "to", clock(chosen.quiet_to, (s, at) => { s.quiet_to = at; }, "Quiet to"))),
      el("div", { class: "group" },
        el("label", {}, box(chosen.suppress_restarts, (s, on) => { s.suppress_restarts = on; }, "Suppress alerts while Home Assistant restarts"),
          "Suppress alerts while Home Assistant restarts"),
        el("label", {}, box(chosen.suppress_backups, (s, on) => { s.suppress_backups = on; }, "Suppress alerts while Home Assistant makes a backup"),
          "Suppress alerts while Home Assistant makes a backup")));
    this._annCounts = {};
    this._annNormals = {};
    this._annOpen = this._annOpen || new Set();
    const dsReady = Boolean(reply.device_sentinel && reply.device_sentinel.ready);
    const away = (words, href) => el("a", { href, target: "_blank", rel: "noopener noreferrer" }, words);
    const rows = reply.kinds.map((key) => {
      const kind = chosen.kinds[key];
      const [name, what] = ANNOUNCE_WORDS[key] || [key, ""];
      const needsDs = NEEDS_DEVICE_SENTINEL.has(key);
      const learned = (reply.learned || []).includes(key);
      const side = (part, label) => {
        const over = kind[`${part}_over`];
        const say = el("span", { class: "say" },
          box(kind[part], (s, on) => { s.kinds[key][part] = on; }, `${name}: ${label}`),
          learned
            ? ["alert floor", percent(kind[`${part}_percent`] ?? 0, (s, number) => { s.kinds[key][`${part}_percent`] = number; }, `${name}: ${label} alert floor, in percent`), "%"]
            : over === null ? (part === "voice" ? "when it starts" : "when it starts and ends")
              : ["over", seconds(over, (s, number) => { s.kinds[key][`${part}_over`] = number; }, `${name}: ${label} over, in seconds`), "s"]);
        // Without Device Sentinel there is nothing to time, so the row
        // stays but cannot be chosen.
        if (needsDs && !dsReady) say.querySelectorAll("input").forEach((input) => { input.disabled = true; });
        return el("td", { "data-label": label === "event" ? "Event" : "Voice" }, say);
      };
      const count = el("td", { class: "count", "data-label": "Yesterday" });
      this._annCounts[key] = count;
      // Yesterday's range and the alert floors (rule NOTE-04), filled
      // with the counts.
      const normal = learned ? el("div", { class: "what normal" }) : null;
      if (normal) this._annNormals[key] = normal;
      const timedBy = !needsDs ? null : dsReady
        ? el("div", { class: "what timedby" }, "Timed by Device Sentinel for the devices it can time. See the Response Event section of ",
          away("Device Sentinel's Automation Events wiki", DS_TIMES_URL), ".")
        : el("div", { class: "what timedby" }, "Needs Device Sentinel, which times how long each device takes to carry out a command. ",
          away("Get Device Sentinel", DS_GET_URL));
      return el("tr", needsDs && !dsReady ? { class: "unready" } : {},
        el("td", {}, name, el("div", { class: "what" }, what), timedBy, normal), side("event", "event"), side("voice", "voice"), count);
    });
    this._annBox.replaceChildren(title,
      el("p", { class: "muted" }, "Choose how Latency Sentinel sends its alerts: as an event your automations can use, spoken on a voice assistant, or both. Quiet hours apply to voice only."),
      top,
      el("div", { class: "wide" }, el("table", {},
        el("thead", {}, el("tr", {}, el("th", {}, "Kind"), el("th", {}, "Event"), el("th", {}, "Voice"), el("th", {}, "Yesterday"))),
        el("tbody", {}, rows))));
    this._paintAnnouncementCounts();
  }

  // Each kind's count yesterday at the thresholds chosen (rule NOTE-03).
  // A learned kind's count opens to list what stood out, and its row says
  // yesterday's range (rule NOTE-04).
  _paintAnnouncementCounts() {
    const counts = this._ann.counts || {};
    for (const [key, cell] of Object.entries(this._annCounts || {})) {
      const count = counts[key];
      const normal = (this._annNormals || {})[key];
      if (normal) normal.replaceChildren(...this._normalWords(key, count));
      if (!count) { cell.replaceChildren(el("span", { class: "muted" }, "Not counted")); continue; }
      // Said the same way on every row, a kind with no threshold too.
      // Out of the times judged, where there is a total (rule NOTE-03).
      const of = typeof count.of === "number" ? ` of ${count.of.toLocaleString()}` : "";
      const events = `${count.event}${of} as events`;
      const spoken = `${count.voice}${of} spoken`;
      if (!count.stood_out || !count.stood_out.length) {
        cell.replaceChildren(events, el("div", { class: "what" }, spoken));
        continue;
      }
      const open = this._annOpen.has(key);
      const list = open ? el("ul", { class: "stoodout" }, ...count.stood_out.map((item) =>
        el("li", {}, `${item.name}: ${fmtRun(item.seconds)}, alert floor ${fmtRun(item.alert_floor)}`))) : null;
      cell.replaceChildren(...[
        el("button", { class: "linkish", "aria-expanded": String(open), onclick: () => {
          if (this._annOpen.has(key)) this._annOpen.delete(key); else this._annOpen.add(key);
          this._paintAnnouncementCounts();
        } }, events),
        el("div", { class: "what" }, spoken), list].filter(Boolean));
    }
  }

  _normalWords(key, count) {
    const [took, each] = LEARNED_WORDS[key] || ["", ""];
    const range = count && count.range;
    const first = range
      ? `Yesterday ${took} ${fmtNumber(range[0])} to ${fmtNumber(range[1])} seconds. ${each}`
      : count && count.with_normal ? `Nothing was timed yesterday. ${each}`
      : "No alert floor yet: each needs 10 times in a day, or in seven days, before it can alert.";
    return [first, el("div", {}, LEARNED_HELP)];
  }

  _paintDevs() {
    const title = el("h2", {}, "Devices");
    const reply = this._devs;
    if (!reply) {
      this._devsBox.replaceChildren(title, el("p", { class: "muted" }, "Reading\u2026"));
      return;
    }
    if (reply.error) {
      this._devsBox.replaceChildren(title, el("p", { class: "muted" }, reply.error));
      return;
    }
    // Opened from a command's line: Find set to its device's name, or to
    // the entity when the device is not in this period (rule DASH-25).
    if (this._devsFindDevice && reply.devices && this._devsFor === this._periodKey()) {
      const wanted = this._devsFindDevice;
      const device = reply.devices.find((d) => d.device === wanted.device) || reply.devices.find((d) => d.entity_id === wanted.words);
      this._devsFind = device ? device.name : wanted.words;
      this._devOpen = device ? device.device : null;
      this._devsFindDevice = null;
    }
    const parts = [title];
    const ds = reply.device_sentinel;
    if (!ds.ready) {
      parts.push(el("p", { class: "note" },
        ds.version ? `Device Sentinel ${ds.version} is installed. ` : "Device Sentinel is not installed. ",
        `Device Sentinel ${ds.needed} or later tells Latency Sentinel how long each device takes to answer a command. `,
        el("a", { class: "cause", href: ds.url, target: "_blank", rel: "noopener noreferrer" }, "Get Device Sentinel")));
    }
    const period = periodFor(reply);
    if (!reply.totals.length && !reply.devices.length) {
      parts.push(el("p", { class: "muted" },
        `No device got a command ${period.none.replace(/^No stalls /, "").replace(/\.$/, "")}.`));
      this._devsBox.replaceChildren(...parts);
      return;
    }
    const ms = (value) => (value === null || value === undefined ? "None" : fmtRun(value / 1000));
    const count = (n) => (n ? thousands(n) : "None");
    // Found by device or integration name, or the device's entity ID
    // (rule DASH-24).
    const words = this._devsFind;
    const totals = reply.totals.filter((t) => found(words, t.name));
    const devicesFound = reply.devices.filter((d) => found(words, d.name, d.integration_name, d.entity_id));
    const refocus = this._placeFind(this._devsFindBox, words.trim()
      ? `${thousands(devicesFound.length)} of ${thousands(reply.devices.length)} devices, ${thousands(totals.length)} of ${thousands(reply.totals.length)} integrations` : "");
    parts.push(this._devsFindBox);
    if (words.trim() && !totals.length && !devicesFound.length) {
      parts.push(el("p", { class: "muted" }, `No device or integration matches \u201c${words.trim()}\u201d.`));
      this._devsBox.replaceChildren(...parts);
      refocus();
      return;
    }
    if (totals.length) {
      parts.push(el("h3", { class: "section" }, "By Integration"));
      if (reply.period === "last_24_hours") {
        parts.push(el("p", { class: "summary" }, `Device Sentinel's answers cover whole days, ${fmtDay(new Date(`${reply.totals_from}T12:00:00Z`))} and ${fmtDay(new Date(`${reply.totals_to}T12:00:00Z`))}.`));
      }
      const answered = (t, value) => (t.answers ? value : "Not timed");
      parts.push(el("div", { class: "wide" }, el("table", {},
        el("thead", {}, el("tr", {}, el("th", {}, "Integration"), el("th", { class: "num" }, "Commands"),
          el("th", { class: "num" }, "Home Assistant"), el("th", { class: "num" }, "Answers"),
          el("th", { class: "num" }, "Typical"), el("th", { class: "num" }, "No Answer"), el("th", { class: "num" }, "Failed"),
          el("th", { class: "num" }, "Held Under 0.5 s"), el("th", { class: "num" }, "Held 0.5 to 1 s"),
          el("th", { class: "num" }, "Held 1 s or More"))),
        el("tbody", {}, totals.map((t) => el("tr", {},
          el("td", {}, t.name), el("td", { class: "num" }, thousands(t.commands)),
          el("td", { class: "num" }, ms(t.home_typical_ms)),
          el("td", { class: "num" }, count(t.answers)), el("td", { class: "num" }, answered(t, ms(t.typical_ms))),
          el("td", { class: "num" }, answered(t, count(t.no_answer))), el("td", { class: "num" }, answered(t, count(t.failed))),
          el("td", { class: "num" }, answered(t, count(t.held_under_half_second))),
          el("td", { class: `num ${t.held_half_to_one_second ? "mid" : ""}` }, answered(t, count(t.held_half_to_one_second))),
          el("td", { class: `num ${t.held_one_second_or_more ? "long" : ""}` }, answered(t, count(t.held_one_second_or_more)))))))));
    }
    parts.push(el("h3", { class: "section" }, "Each Device"));
    if (!devicesFound.length) {
      parts.push(el("p", { class: "muted" }, reply.devices.length ? `No device matches \u201c${words.trim()}\u201d.`
        : "No answer in this period was kept for a device."));
      this._devsBox.replaceChildren(...parts);
      refocus();
      return;
    }
    parts.push(el("p", { class: "summary" }, "Press a device to see its commands, newest first."));
    const notTimed = () => el("span", { class: "muted", title: "Device Sentinel does not time this device's answers." }, "Not timed");
    const sortBy = DEVICE_SORTS[this._devsSort.by] || DEVICE_SORTS.typical;
    const sign = this._devsSort.dir === "desc" ? -1 : 1;
    const devices = [...devicesFound].sort((a, b) => {
      const x = sortBy(a);
      const y = sortBy(b);
      return (x < y ? -1 : x > y ? 1 : 0) * sign || a.name.localeCompare(b.name);
    });
    const rows = [];
    for (const d of devices) {
      const open = this._devOpen === d.device;
      rows.push(el("tr", { class: open ? "run open" : "run" },
        el("td", {}, el("button", { class: "opener", type: "button", "aria-expanded": String(open), onclick: () => {
          if (this._devOpen === d.device) {
            this._devOpen = null;
            this._devAnswers = null;
            this._paintDevs();
          } else {
            this._devOpen = d.device;
            this._loadAnswers(d.device);
          }
        } }, `${open ? "\u25BE" : "\u25B8"} ${d.name}`),
        el("span", { class: "tag" }, d.integration_name),
        d.link ? el("span", { class: "tag" }, this._link("Device page", d.link)) : null,
        // What Device Sentinel says of it now (rule LOOP-20).
        d.device_sentinel_now ? el("span", {
          class: `tag ds ${d.device_sentinel_now.stopped ? "long" : ""}`,
          title: "From Device Sentinel, now",
        }, `${d.device_sentinel_now.words} since ${fmtWhen(new Date(d.device_sentinel_now.since), true)}`) : null),
        el("td", { class: "num" }, thousands(d.commands)),
        el("td", { class: "num" }, d.answered ? ms(d.typical_ms) : notTimed()),
        el("td", { class: "num" }, d.answered ? ms(d.longest_ms) : notTimed()),
        el("td", { class: "num" }, ms(d.home_typical_ms)),
        el("td", { class: "num" }, count(d.held)),
        el("td", { class: "num" }, d.answered ? count(d.no_answer) : notTimed()),
        el("td", { class: "num" }, count(d.failed))));
      if (open) rows.push(el("tr", { class: "runparts" }, el("td", { colspan: "8" }, this._deviceAnswers(reply))));
    }
    parts.push(el("div", { class: "wide" }, el("table", {},
      el("thead", {}, el("tr", {}, this._devSortHeading("name", "Device", false), this._devSortHeading("commands", "Commands", true),
        this._devSortHeading("typical", "Typical", true), this._devSortHeading("longest", "Longest", true),
        this._devSortHeading("home", "Home Assistant", true), this._devSortHeading("held", "Held by a Stall", true),
        this._devSortHeading("no_answer", "No Answer", true), this._devSortHeading("failed", "Failed", true))),
      el("tbody", {}, rows))));
    parts.push(el("p", { class: "note" }, "Every device that got a command is listed, unless Find leaves it out. Typical and Longest are the device's own time to answer, timed by Device Sentinel for the devices it watches; the others show Not timed. Home Assistant is its typical part before the command left it. A device's commands are kept for 14 days."))
    this._devsBox.replaceChildren(...parts);
    refocus();
  }

  // One device's answers: when, who sent it, and a bar in three parts,
  // Home Assistant's own, a stall's hold and the device's, with its usual
  // time marked (rule DASH-20).
  _deviceAnswers(devs) {
    const shown = this._devAnswers && this._devAnswers.reply;
    if (!shown) return el("p", { class: "muted" }, "Reading\u2026");
    if (shown.error) return el("p", { class: "muted" }, shown.error);
    if (!shown.answers.length) return el("p", { class: "muted" }, "No command to this device is kept in this period.");
    const withDay = !["today", "yesterday", "day"].includes(devs.period);
    const total = (a) => a.home_ms + (a.stall_ms || 0) + (a.device_ms || 0);
    const most = Math.max(1, ...shown.answers.map((a) => Math.max(total(a), a.usual_ms ? a.home_ms + a.usual_ms : 0)));
    const sentBy = (a) => (a.who === "person" ? "A person"
      : a.who === "app" ? "An app"
      : !a.who ? "Not known"
        : !a.who_link ? (a.who_name || a.who)
          : a.who.startsWith("automation.") ? this._traceLink(a.who_name || a.who, a.who_link)
            : this._link(a.who_name || a.who, a.who_link));
    const rows = shown.answers.map((a) => {
      const bar = el("div", { class: "answerbar", role: "img" });
      const piece = (cls, value) => {
        if (!value) return;
        const part = el("div", { class: cls });
        part.style.width = `${(value / most) * 100}%`;
        bar.append(part);
      };
      piece("home", a.home_ms);
      piece("stall", a.stall_ms);
      piece("device", a.device_ms);
      if (a.usual_ms) {
        const usual = el("div", { class: "usual" });
        usual.style.left = `${((a.home_ms + (a.stall_ms || 0) + a.usual_ms) / most) * 100}%`;
        bar.append(usual);
      }
      const words = [`${fmtRun(a.home_ms / 1000)} in Home Assistant`];
      if (a.stall_ms) words.push(`${fmtRun(a.stall_ms / 1000)} held by ${a.held_by || "a stall"}`);
      else if (a.stall_ms === null && a.held_ms) words.push(`held by ${a.held_by || "a stall"} for ${fmtRun(a.held_ms / 1000)}`);
      if (a.failed) words.push("Home Assistant reported it failed");
      if (a.answered === false) words.push("not timed by Device Sentinel");
      else if (a.outcome === "no_response") words.push(`no answer${a.waited_ms !== null ? ` after ${fmtRun(a.waited_ms / 1000)}` : ""}`);
      else if (a.outcome === "failed") words.push("the device reported it failed");
      else if (a.device_ms !== null) words.push(`${fmtRun(a.device_ms / 1000)} for the device`);
      if (a.usual_ms) words.push(`usually ${fmtRun(a.usual_ms / 1000)}`);
      if (a.upstream_down) words.push(`while ${a.upstream_down} was down`);
      else if (a.device_state) words.push(`${a.device_state} (Device Sentinel)`);
      bar.setAttribute("aria-label", words.join(", "));
      return el("tr", {},
        el("td", { class: "time" }, fmtWhen(new Date(a.sent), withDay)),
        el("td", {}, sentBy(a), a.service ? el("span", { class: "tag" }, a.service) : null,
          // The step of the run that sent it (rule LOOP-19).
          // An automation with no id keeps no trace, so it names no step
          // (rules LOOP-19, DASH-23).
          a.step === STEP_NO_ID
            ? el("span", { class: "tag step" }, "no step, because the automation has no id. ",
              el("a", { class: "cause", href: WIKI_NO_ID, target: "_blank", rel: "noopener noreferrer" }, "How to give an automation an id"))
            : a.step ? el("span", { class: "tag step" }, `at ${a.step}`) : null),
        el("td", {}, bar, el("div", { class: "answerwords" }, words.join(", "),
          a.late && a.outcome !== "no_response" && a.outcome !== "failed"
            ? el("span", { class: "tag" }, "may include a press on the switch") : null)));
    });
    const out = [];
    if (shown.answers_total > shown.answers.length) {
      out.push(el("p", { class: "summary" }, `The newest ${thousands(shown.answers.length)} of ${thousands(shown.answers_total)} commands.`));
    }
    out.push(el("div", { class: "key answerkey" },
      el("span", { class: "k-home" }, "Home Assistant"), el("span", { class: "k-stall" }, "Held by a stall"),
      el("span", { class: "k-device" }, "The device"), el("span", { class: "k-usual" }, "Its usual time")));
    out.push(el("table", { class: "answers" },
      el("thead", {}, el("tr", {}, el("th", {}, "Sent"), el("th", {}, "Sent By"), el("th", {}, "Time Taken"))),
      el("tbody", {}, rows)));
    return el("div", {}, ...out);
  }

  // Details (rule DASH-18): one stall in full, the one asked for from the
  // Stalls list or the period's longest, and the budget's steps.
  _loadStall(ended) {
    return this._loadDetails(`${ended}`, { type: "latency_sentinel/stall", ended }, "stall");
  }

  // One coloured line in full (rule DASH-28).
  _loadLine(line) {
    const [at, kind] = line.split("|");
    return this._loadDetails(line, { type: "latency_sentinel/line", at, kind }, "line");
  }

  async _loadDetails(asked, message, what) {
    const key = `${asked}|${this._readAt ? this._readAt.getTime() : ""}`;
    if (this._stallFor === key) return;
    this._stallFor = key;
    this._stallShown = null;
    try {
      const reply = await this._call(message);
      if (this._stallFor !== key) return;
      this._stallShown = reply;
    } catch (err) {
      if (this._stallFor !== key) return;
      this._stallShown = { error: err && err.code === "not_found" ? `That ${what} is no longer kept.` : `The ${what} could not be read. Press Refresh to try again.` };
    }
    if (this._tab === "Details") this._paintDetails();
  }

  _paintDetails() {
    const today = this._today;
    if (!today) {
      this._details.replaceChildren();
      return;
    }
    const period = periodFor(today);
    if (this._lineAsked) {
      this._loadLine(this._lineAsked);
      const line = this._stallShown;
      const parts = !line || line.error
        ? [el("h2", {}, "Line"), el("p", { class: "muted" }, line ? line.error : "Reading\u2026")] : this._lineParts(line);
      this._details.replaceChildren(...parts, ...this._stepParts(today.budget_steps || [], period));
      return;
    }
    let ended = this._stallAsked;
    let why = "Asked for from the Stalls list.";
    if (!ended) {
      const running = today.list.filter((s) => !s.during_start_up);
      const longest = (running.length ? running : today.list).reduce((a, b) => (b.seconds > a.seconds ? b : a), today.list[0] || null);
      ended = longest ? longest.ended : null;
      why = "The longest stall of the period. Press a stall's time on Stalls to see it here.";
    }
    const parts = [];
    if (!ended) {
      parts.push(el("h2", {}, "Stall"), el("p", { class: "muted" }, period.none));
    } else {
      this._loadStall(ended);
      const stall = this._stallShown;
      if (!stall) parts.push(el("h2", {}, "Stall"), el("p", { class: "muted" }, "Reading\u2026"));
      else if (stall.error) parts.push(el("h2", {}, "Stall"), el("p", { class: "muted" }, stall.error));
      else parts.push(...this._stallParts(stall, why));
    }
    parts.push(...this._stepParts(today.budget_steps || [], period));
    this._details.replaceChildren(...parts);
  }

  // One coloured line: what it tells, how long it took, what it keeps,
  // the parts of its time as bars, and the stalls inside it (rule
  // DASH-28).
  _lineParts(line) {
    const at = new Date(line.at);
    const row = (label, ...value) => el("tr", {}, el("th", {}, label), el("td", {}, ...value));
    const rows = [
      row("What Happened", ...this._eventWords(line)),
      line.seconds !== null ? row("Length", fmtLasted(line.seconds)) : null,
      line.began ? row("From", `${fmtWhen(new Date(line.began), true)} to ${fmtWhen(at, true)}`) : null,
      ...line.facts.map(([label, value]) => row(label, value)),
    ].filter(Boolean);
    const parts = [
      el("h2", {}, `${line.title} at ${fmtWhen(at, true)}`),
      el("p", { class: "summary" }, "Asked for from the Stalls list."),
      el("table", { class: "kv" }, el("tbody", {}, rows)),
    ];
    if (line.bars.length) {
      const setUps = line.kind === "home_assistant_started";
      const most = Math.max(...line.bars.map(([, seconds]) => seconds), 0.001);
      parts.push(el("h3", { class: "section" }, setUps ? "Slowest to Set Up" : "Where the Time Went"));
      if (setUps) parts.push(el("p", { class: "note" }, "Home Assistant sets up many integrations at the same time, so these don't add up to the length of the start."));
      parts.push(el("table", { class: "linebars" }, el("tbody", {}, line.bars.map(([name, seconds]) => {
        const bar = el("div", { class: `linebar g-${line.group}` });
        bar.style.width = `${(seconds / most) * 100}%`;
        return el("tr", {}, el("th", {}, name), el("td", { class: "bar" }, bar),
          // Home Assistant's own times to set up are kept to a tenth.
          el("td", { class: "num" }, setUps ? `${seconds.toFixed(1)} s` : fmtSeconds(seconds)));
      }))));
    }
    if (line.began) {
      parts.push(el("h3", { class: "section" }, "Stalls During It"));
      if (!line.stalls.length) parts.push(el("p", { class: "muted" }, "None."));
      else {
        const more = line.stalls_total - line.stalls.length;
        parts.push(el("p", { class: "note" }, `${plural(line.stalls_total, "stall", "stalls")}, ${fmtSeconds(line.stalls_seconds)} held up in all, longest first.${more > 0 ? ` The longest ${thousands(line.stalls.length)} are listed.` : ""}`),
          el("table", { class: "stalls" },
            el("thead", {}, el("tr", {}, el("th", {}, "Ended"), el("th", { class: "num" }, "Length"), el("th", {}, "What Was Running"))),
            el("tbody", {}, line.stalls.map((stall) => el("tr", {},
              el("td", { class: "time" }, this._link(fmtWhen(new Date(stall.ended), true), this._stallPath(stall.ended))),
              el("td", { class: `num ${lengthBand(stall.seconds)}` }, fmtSeconds(stall.seconds)),
              el("td", {}, stall.cause))))));
      }
    }
    return parts;
  }

  _stallParts(stall, why) {
    // The listed stall it is, for what the list knows of it: whether a
    // backup was running (rule DASH-21).
    const endedAt = Date.parse(stall.ended);
    const listed = ((this._today && this._today.list) || []).find((s) => Math.abs(s.ended - endedAt) < 2);
    const at = new Date(stall.ended);
    const seen = {
      watchdog: "The watchdog found the loop busy with one piece of work at two looks or more.",
      held: "All of Python was held: the watchdog itself woke late.",
      check: "The check once a second ran late, between two of the watchdog's looks.",
      queue: "The watchdog found work still waiting its turn at two looks or more, with no one piece holding the loop.",
      workers: "The watchdog found jobs waiting for a worker thread at two looks or more, with every worker busy.",
    }[stall.seen_by] || stall.seen_by;
    const workers = stall.seen_by === "workers";
    const piled = stall.waiting_peak > 0 && !workers;
    const row = (label, ...value) => el("tr", {}, el("th", {}, label), el("td", {}, ...value));
    const length = el("tr", {}, el("th", {}, "Length"), el("td", { class: lengthBand(stall.seconds) }, fmtSeconds(stall.seconds)));
    const rows = [
      length,
      row(workers ? "Most Workers Busy With" : piled ? "Most Work Waiting From" : "What Was Running",
        stall.link ? this._link(stall.cause, stall.link) : stall.cause),
      piled ? row("Work Piling Up", `${stall.waiting_peak} pieces of work waiting their turn at most`) : null,
      workers ? row("Jobs Waiting", `${stall.waiting_peak} jobs waiting for a worker at most`) : null,
      stall.working_on ? row("Working On", stall.working_on.name,
        stall.working_on.id !== stall.working_on.name ? el("span", { class: "tag" }, stall.working_on.id) : null) : null,
      stall.why ? row("Why", stall.why) : null,
      stall.library ? row("Library", stall.library) : null,
      stall.during_start_up ? row("While Starting", "Yes: Home Assistant was starting") : null,
      listed && listed.backup ? row("During a Backup", "Yes: one of Home Assistant's own backups was running") : null,
      stall.came_upon ? row("Whose Code Was Running", stall.came_upon) : null,
      stall.cleared_seconds ? row("Garbage Collection Inside It", stall.kind === "python"
        ? `${fmtSeconds(stall.cleared_seconds)}, most of the stall, so it is the cause`
        : `${fmtSeconds(stall.cleared_seconds)}: Python collected garbage while this code ran`) : null,
      row("Seen By", seen),
      stall.look_seconds ? row("Watchdog's Look", `every ${stall.look_seconds} s`) : null,
      stall.snapshots ? row("Snapshots", String(stall.snapshots)) : null,
    ].filter(Boolean);
    if (workers) {
      // Whose jobs held the busy workers, most first (rule LOOP-13).
      const owners = stall.waiting_owners || [];
      return [
        el("h2", {}, `Workers Busy at ${fmtWhen(at, true)}`),
        el("p", { class: "summary" }, why),
        el("table", { class: "kv" }, el("tbody", {}, rows)),
        el("h3", { class: "section" }, "Whose Jobs Held the Workers"),
        el("p", { class: "note" }, "Home Assistant still responded, so this is not counted as a stall or as time held up. Every worker thread was busy and other jobs waited for one, so the integrations that asked for them ran late. Counted from the busy workers when the wait was first seen, and again whenever the line of waiting jobs had doubled, most first."),
        owners.length
          ? el("ol", { class: "owners" }, ...owners.map((o) => el("li", {}, `${o.name}: ${o.count}`)))
          : el("p", { class: "muted" }, "Whose jobs they were could not be read."),
      ];
    }
    if (piled) {
      // Whose work was waiting, most first (rule LOOP-12).
      const owners = stall.waiting_owners || [];
      return [
        el("h2", {}, `Stall at ${fmtWhen(at, true)}`),
        el("p", { class: "summary" }, why),
        el("table", { class: "kv" }, el("tbody", {}, rows)),
        el("h3", { class: "section" }, "Whose Work Was Waiting"),
        el("p", { class: "note" }, "No one piece of work held Home Assistant: many short ones queued faster than it could run them. Counted from up to 200 pieces at the front of the queue when the pile-up was first seen, and again whenever the queue had doubled, most first. \u201cNot counted\u201d joined the queue later or was further back."),
        owners.length
          ? el("ol", { class: "owners" }, ...owners.map((o) => el("li", {}, `${o.name}: ${o.count}`)))
          : el("p", { class: "muted" }, "Whose work it was could not be read."),
      ];
    }
    // What garbage collection is, and where to read how to shorten it
    // (rules CAUSE-08, DASH-18).
    const garbage = stall.kind === "python" ? [
      el("h3", { class: "section" }, "What Garbage Collection Is", " ", wikiLink(GARBAGE_HELP, "How to make it shorter \u2197")),
      el("p", { class: "note" }, "Python, which Home Assistant runs on, stops now and then to look through everything in memory for what nothing uses any more, and all of Home Assistant waits until it is done. How long that takes depends on how much Home Assistant keeps in memory, not on how much is cleared. Neither Python nor Home Assistant says which integration the memory belongs to."
        + (stall.came_upon ? ` It came while ${stall.came_upon} was running, which does not make it ${stall.came_upon}'s fault.` : "")),
    ] : [];
    const where = stall.where.length
      ? el("ol", { class: "where" }, ...stall.where.map((line) => el("li", {}, line)))
      : el("p", { class: "muted" }, "No code was caught: nothing to show.");
    return [
      el("h2", {}, `Stall at ${fmtWhen(at, true)}`),
      el("p", { class: "summary" }, why),
      el("table", { class: "kv" }, el("tbody", {}, rows)),
      ...garbage,
      ...this._outlineParts(stall),
      el("h3", { class: "section" }, "Where Home Assistant Was Held"),
      el("p", { class: "note" }, "Innermost first: the line Home Assistant was running, then what called it."),
      where,
    ];
  }

  // Each step inside a stall (rule CAUSE-11): the stall itself at the
  // top, each state saved and template rendered under what called it, the
  // cause's own code last; one dot a step, joined to its parent's dot by
  // a line, with its time and a bar against the whole stall.
  _outlineParts(stall) {
    const heading = el("h3", { class: "section" }, "Each Step Inside It", " ", wikiLink(OUTLINE_HELP, "What the rows mean \u2197"));
    const outline = stall.outline;
    if (!outline || !outline.steps || !outline.steps.length) {
      return [heading, el("p", { class: "muted" }, "No steps were recorded for this stall. Nothing inside it held Home Assistant for 1 ms or more in all by saving a state, rendering a template or running an automation or script step, or the outline was off, had given way to the budget, or was not yet kept when it happened.")];
    }
    const sampled = outline.mode === "sampled";
    const note = sampled
      ? "What Home Assistant was running was read every 10 ms while it was held, so each time is to within 10 ms. \u201cNot attributed\u201d is the time before the stall was first seen."
      : "Each state saved, template rendered, automation set off and script step that held Home Assistant for 1 ms or more, the 40 longest, in the order they ran, each under the step that called it. The rest are added up in the rows that say how many more. An automation's actions run on their own, so each script step is named with its automation, not drawn under it.";
    const rows = [{ depth: 0, kind: "root", label: [stall.cause], seconds: stall.seconds }];
    for (const step of outline.steps) {
      const id = step.id ? el("span", { class: "tag" }, step.id) : null;
      const name = step.name || "unknown";
      const label = {
        state: [`State saved: ${name}`, id],
        template: [step.name ? `Template rendered for ${step.name}` : "Template rendered", id],
        automation: [`Automation set off: ${name}`, id],
        "script step": [`Script step: ${name}`],
        "garbage collection": ["Python's garbage collection"],
        "not attributed": ["Not attributed"],
      }[step.kind] || [name, id];
      // The steps not listed one by one, by number and kind.
      const more = step.more ? [`${thousands(step.more)} more: ${{
        state: "states saved",
        template: "templates rendered",
        automation: "automations set off",
        "script step": "script steps",
        "garbage collection": "garbage collections",
      }[step.kind] || step.kind}`] : null;
      rows.push({ depth: step.depth + 1, kind: step.kind, label: more || label, seconds: step.seconds });
    }
    if (outline.own_seconds >= 0.001) rows.push({ depth: 1, kind: "own", label: [stall.came_upon ? `${stall.came_upon}'s own code` : stall.kind === "python" ? "Other code" : "Its own code"], seconds: outline.own_seconds });
    const part = { root: "root", state: "state", template: "template", automation: "automation", "script step": "automation", "garbage collection": "garbage", own: "own", "not attributed": "unseen" };
    const deepest = Math.max(...rows.map((row) => row.depth));
    const width = OUTLINE_LEFT + deepest * OUTLINE_INDENT + 8;
    const lines = svgEl("svg", { class: "lines", width: String(width), height: String(rows.length * OUTLINE_ROW), "aria-hidden": "true" });
    const parents = [];
    rows.forEach((row, i) => {
      const x = OUTLINE_LEFT + row.depth * OUTLINE_INDENT;
      const y = i * OUTLINE_ROW + OUTLINE_ROW / 2;
      parents[row.depth] = { x, y };
      parents.length = row.depth + 1;
      const parent = row.depth > 0 ? parents[row.depth - 1] : null;
      if (parent) lines.append(svgEl("path", { d: `M${parent.x} ${parent.y} V${y} H${x}` }));
    });
    rows.forEach((row, i) => {
      lines.append(svgEl("circle", {
        cx: String(OUTLINE_LEFT + row.depth * OUTLINE_INDENT), cy: String(i * OUTLINE_ROW + OUTLINE_ROW / 2),
        r: row.depth === 0 ? "5" : "4", class: row.kind === "not attributed" ? "unseen" : "",
      }));
    });
    const body = rows.map((row) => {
      const bar = el("div", { class: "obar" }, el("div", { class: `part-${part[row.kind] || "own"}` }));
      bar.firstChild.style.width = `${Math.min(stall.seconds > 0 ? (row.seconds / stall.seconds) * 100 : 0, 100)}%`;
      const label = el("span", { class: "olabel" }, ...row.label);
      label.style.paddingLeft = `${OUTLINE_LEFT + row.depth * OUTLINE_INDENT + 12}px`;
      return el("div", { class: `orow ${row.kind === "root" ? "root" : ""} ${row.kind === "not attributed" ? "unseen" : ""}`.trim() },
        label, el("span", { class: "num" }, fmtStep(row.seconds)), bar);
    });
    return [heading,
      el("p", { class: "note" }, el("strong", {}, sampled ? "Sampled." : "Each step timed."), " ", note),
      el("div", { class: "outline", role: "list", "aria-label": "Each step inside the stall" }, lines, ...body)];
  }

  _stepParts(steps, period) {
    const title = el("h2", {}, "Budget Steps");
    if (!steps.length) return [title, el("p", { class: "muted" }, `No budget steps: Latency Sentinel stayed within its budget ${period.none.replace(/^No stalls /, "").replace(/\.$/, "")}.`)];
    // Each step as the server records it (rules BUD-06, BUD-07).
    const words = {
      down: "Stepped down", up: "Stepped back up",
      "over at the last step": "Over the budget, nowhere left to step", over: "Over the budget, nowhere left to step",
      "full detail at start": "Back to full detail when Latency Sentinel started",
      "full detail after a settings change": "Back to full detail when Keep at Full Detail or Stall Outline changed",
    };
    // How the stall outline was kept at each step (rule BUD-11).
    const outlineWords = { timed: "Each step timed", sampled: "Sampled", off: "Off" };
    // A step back at start measured nothing: its cost is left blank.
    const measured = (step) => !["full detail at start", "full detail after a settings change"].includes(step.happened);
    const withDay = !["today", "yesterday", "day"].includes(period.key);
    return [title, el("div", { class: "wide" }, el("table", {},
      el("thead", {}, el("tr", {}, el("th", {}, "Time"), el("th", {}, "What Happened"), el("th", { class: "num" }, "Level"),
        el("th", { class: "num" }, "Look"), el("th", {}, "Recorder and Workers"), el("th", {}, "Stall Outline"),
        el("th", {}, "Automation Timing"),
        el("th", { class: "num" }, "Own Cost"),
        el("th", { class: "num" }, "Of the Budget"))),
      el("tbody", {}, steps.map((step) => el("tr", {},
        el("td", { class: "time" }, fmtWhen(new Date(step.at_utc), withDay)),
        el("td", {}, words[step.happened] || step.happened),
        el("td", { class: "num" }, String(step.level)),
        el("td", { class: "num" }, `${step.look_seconds} s`),
        el("td", {}, step.watching === "once a second while quiet" ? "Once a second while quiet" : "Every look"),
        el("td", {}, outlineWords[step.outline] || outlineWords.timed),
        el("td", {}, step.automation_timing),
        el("td", { class: "num" }, measured(step) ? `${step.seconds_per_hour.toFixed(2)} s/h` : ""),
        el("td", { class: "num" }, measured(step) ? `${Math.round(step.budget_used_percent)}%` : ""))))))];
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
      part(wikiLink(MONITORING_HELP, "Monitoring"), status.monitoring ? "var(--success-color, #43a047)" : "", status.monitoring ? "on" : "off"),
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
  // something the page has not read: a stall, something that happened, a
  // command, a device's answer or an automation run (rule DASH-10). The
  // page itself changes only when Refresh is pressed, or while it is live.
  _paintRefresh() {
    const fresh = this._latestMarker !== null && this._shownMarker !== null && this._latestMarker > this._shownMarker;
    this._refreshButton.classList.toggle("new", fresh && !this._live);
    this._refreshButton.classList.toggle("live", this._live);
    this._refreshButton.textContent = this._live ? "Live" : fresh ? "Refresh: new data" : "Refresh";
    this._refreshButton.title = this._live
      ? "Live: this page reads new figures as they come. Press to stop."
      : this._day ? "Press to read the figures again." : "Press twice to keep this page live.";
  }

  // One press reads the page again; a second within half a second turns
  // live on, and a press while live turns it off. A past day never
  // changes, so it is never live (rule DASH-10).
  _pressRefresh() {
    const now = Date.now();
    if (this._live) {
      this._setLive(false);
      return;
    }
    if (now - this._lastPress < LIVE_DOUBLE_PRESS_MS && !this._day) {
      this._lastPress = 0;
      this._setLive(true);
      return;
    }
    this._lastPress = now;
    this._refresh();
  }

  _setLive(on) {
    this._live = Boolean(on);
    if (this._liveTimer) {
      clearTimeout(this._liveTimer);
      this._liveTimer = null;
    }
    if (this._live) {
      this._liveReadAt = Date.now();
      this._liveRead();
    }
    if (this._refreshButton) this._paintRefresh();
  }

  // While live, the page reads again when the server has kept something
  // new, at most once every 5 seconds.
  _liveRead() {
    if (!this._live || this._liveTimer) return;
    if (this._latestMarker === null || this._shownMarker === null || this._latestMarker <= this._shownMarker) return;
    const wait = Math.max(0, LIVE_EVERY_MS - (Date.now() - this._liveReadAt));
    this._liveTimer = setTimeout(async () => {
      this._liveTimer = null;
      if (!this._live) return;
      this._liveReadAt = Date.now();
      await this._refresh();
      this._liveRead();
    }, wait);
  }

  async _call(message) {
    return this._hass.connection.sendMessagePromise(message);
  }

  // Which automations Home Assistant still keeps a trace of (rule
  // DASH-15). Home Assistant keeps a set number for each, and a restart
  // can lose them, so a run in the period may have none left. Not
  // readable leaves every name a link, as before.
  async _readTraced() {
    try {
      const kept = await this._call({ type: "trace/list", domain: "automation" });
      this._traced = new Set((kept || []).map((trace) => String(trace.item_id)));
    } catch (err) {
      this._traced = null;
    }
  }

  // An automation's name: a link to its traces when Home Assistant has one
  // to show, otherwise its name, with the reason when pointed at.
  _traceLink(words, path) {
    if (!path) return words;
    const id = path.split("/").pop();
    if (this._traced && !this._traced.has(id)) {
      return el("span", { class: "untraced", title: "Home Assistant has no trace of this automation to show." }, words);
    }
    return this._link(words, path);
  }

  async _refresh() {
    // Reading: greyed, but still pressable, so a second press can turn
    // live on (rule DASH-10).
    this._refreshButton.classList.add("reading");
    try {
      const [status, today, stored] = await Promise.all([
        this._call({ type: "latency_sentinel/status" }),
        this._call(this._period === "today" && this._day
          ? { type: "latency_sentinel/period", period: "day", day: this._day }
          : { type: "latency_sentinel/period", period: this._period }),
        // The viewer's time choices as Home Assistant stores them; none
        // saved, or none readable, leaves Home Assistant's own.
        this._call({ type: "frontend/get_user_data", key: "language" }).catch(() => null),
        this._readTraced(),
      ]);
      const chosen = stored && stored.value;
      CLOCK.locale = chosen && typeof chosen === "object" ? chosen : {};
      this._status = status;
      this._readAt = new Date();
      this._noteServed(status.panel);
      this._shownMarker = status.marker;
      if (this._latestMarker === null || this._latestMarker < status.marker) this._latestMarker = status.marker;
      this._paintHead();
      this._autosFor = null;
      this._devsFor = null;
      this._stallFor = null;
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
      this._refreshButton.classList.remove("reading");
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
            this._liveRead();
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

  _figure(label, value, sub, extra, band, press, pressed) {
    const parts = [
      el("span", { class: "label" }, label),
      el("span", { class: band ? `value ${band}` : "value" }, value),
      sub ? el("span", { class: "sub" }, sub) : null,
      extra || null,
    ];
    // A figure that opens what it counts is a button (rule DASH-26).
    if (press) {
      const attrs = { class: "card figure press", type: "button", title: press.title, onclick: press.go, "data-figure": press.kind };
      if (pressed !== undefined) attrs["aria-pressed"] = String(pressed);
      return el("button", attrs, ...parts);
    }
    return el("div", { class: "card figure" }, ...parts);
  }

  // What each figure opens (rule DASH-26): the count, the whole list;
  // the time held up, Causes; the longest, its Details; felt by someone,
  // the list narrowed to what someone may have felt.
  _figurePress(kind, today) {
    const list = () => {
      this._shownCount = this._pageSize || Infinity;
      this._remember();
      if (this._tab !== "Stalls") this._navigate(this._tabPath("Stalls"));
      else this._repaint();
    };
    if (kind === "count") {
      return { title: "Show every stall", go: () => {
        this._filters = { longer: 0, kind: "all", cause: "all", felt: false };
        list();
      } };
    }
    if (kind === "held") return { title: "See where the time went", go: () => this._navigate(this._tabPath("Causes")) };
    if (kind === "longest") {
      return today.longest_at ? { title: "Open the longest stall", go: () => this._navigate(this._stallPath(today.longest_at)) } : null;
    }
    const felt = today.felt || {};
    if (!(felt.at_a_switch || felt.everywhere)) return null;
    return { kind: "felt", title: "Show only what someone may have felt", go: () => {
      const on = !this._filters.felt;
      this._filters = on ? { longer: 0, kind: "all", cause: "all", felt: true } : { ...this._filters, felt: false };
      list();
    } };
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
    // What someone may have waited on that a stall held: commands and
    // runs set off by a person or a device (rule LOOP-18).
    const felt = today.felt || { at_a_switch: 0, everywhere: 0 };
    const feltCount = felt.at_a_switch + felt.everywhere;
    const feltFigure = this._figure("Felt by Someone", feltCount ? thousands(feltCount) : "None",
      feltCount ? `${thousands(felt.at_a_switch)} at a switch, ${thousands(felt.everywhere)} everywhere`
        : "No command or automation someone waited on was held", null, felt.everywhere ? "over" : felt.at_a_switch ? "near" : "",
      this._figurePress("felt", today), feltCount ? Boolean(this._filters.felt) : undefined);
    this._figures.replaceChildren(
      this._figure(period.count, thousands(today.stalls), startUp, null, "", this._figurePress("count", today)),
      this._figure("Time Held Up", fmtSeconds(today.held_seconds), "Home Assistant could not respond", null, "",
        today.stalls ? this._figurePress("held", today) : null),
      this._figure("Longest Stall", today.stalls ? fmtSeconds(today.longest_seconds) : "None", null, null, "",
        this._figurePress("longest", today)),
      feltFigure,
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
    // Only what someone may have felt, from the Felt by Someone figure
    // (rule DASH-26).
    if (skip !== "felt" && f.felt && (stall.workers || !this._today.feltStalls.has(stall.ended))) return false;
    if (skip !== "longer" && stall.seconds < f.longer) return false;
    if (skip !== "kind" && f.kind !== "all" && !KINDS.find((k) => k.key === f.kind).test(stall)) return false;
    // A wait for the workers is a line, listed only under its own kind
    // (rule LOOP-13).
    if (skip !== "kind" && f.kind !== "all" && f.kind !== "workers" && stall.workers) return false;
    if (skip !== "cause" && (f.cause.startsWith(GROUP_CHOICE) || (f.cause !== "all" && stall.workers))) {
      return stall.workers && f.cause === `${GROUP_CHOICE}workers`;
    }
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
  // the 14 days kept; from a span of days, which runs to now, Back goes to
  // yesterday and Forward has nothing after it.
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
    if (day) this._setLive(false);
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
      // A wait for the workers is counted with the lines, not as a cause.
      if (!stall.workers && this._matches(stall, "cause")) counts.set(stall.cause, (counts.get(stall.cause) || 0) + 1);
    }
    if (f.cause !== "all" && !f.cause.startsWith(GROUP_CHOICE) && !counts.has(f.cause)) counts.set(f.cause, 0);
    // Each group of lines can be listed alone (rule DASH-19).
    const lines = new Map();
    for (const event of this._today.events) lines.set(event.group, (lines.get(event.group) || 0) + 1);
    lines.set("workers", this._today.list.filter((s) => s.workers && this._matches(s, "cause")).length);
    const causes = [{ value: "all", label: "All", chosen: f.cause === "all", count: this._count("cause", () => true) },
      ...[...counts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
        .map(([cause, count]) => ({ value: cause, label: cause, chosen: f.cause === cause, count })),
      ...GROUPS.filter((g) => lines.get(g.key) || f.cause === `${GROUP_CHOICE}${g.key}`).map((g) => ({
        value: `${GROUP_CHOICE}${g.key}`, label: `Lines: ${g.label}`, chosen: f.cause === `${GROUP_CHOICE}${g.key}`,
        count: lines.get(g.key) || 0,
      }))];
    const kindLabel = f.kind === "all" ? "Kind" : KINDS.find((k) => k.key === f.kind).label;
    return [
      this._chip("longer", f.longer ? `Longer Than ${f.longer} s` : "Any Length", longer),
      this._chip("kind", kindLabel, kinds),
      this._chip("cause", f.cause === "all" ? "What Was Running"
        : f.cause.startsWith(GROUP_CHOICE) ? `Lines: ${groupOf(f.cause.slice(GROUP_CHOICE.length)).label}` : f.cause, causes),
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
    const total = today.stalls + today.start_up_stalls + (today.workers_busy || 0);
    const title = el("h2", {}, total > today.list.length
      ? `${period.title}: the newest ${thousands(today.list.length)} of ${thousands(total)}` : period.title);
    if (!today.list.length && !today.events.length) {
      const words = period.key === "today" && today.monitoring
        ? "No stalls today. Home Assistant has not been held up since midnight." : period.none;
      this._list.replaceChildren(title, el("p", { class: "muted" }, words));
      return;
    }
    const f = this._filters;
    const feltFigure = this._figures && this._figures.querySelector('[data-figure="felt"]');
    if (feltFigure) feltFigure.setAttribute("aria-pressed", String(Boolean(f.felt)));
    const filtering = f.longer !== 0 || f.kind !== "all" || f.cause !== "all" || Boolean(f.felt);
    const shown = today.list.filter((stall) => this._matches(stall));
    const chips = el("div", { class: "chips" }, this._chips(),
      this._chip("size", sizeWords(this._pageSize),
        PAGE_SIZES.map((size) => ({ value: size, label: sizeWords(size), chosen: this._pageSize === size }))));
    if (f.felt) {
      chips.append(el("button", { class: "chip set felt-chip", type: "button", "aria-label": "Show everything, not only what someone may have felt",
        onclick: () => {
          this._filters = { ...this._filters, felt: false };
          this._shownCount = this._pageSize || Infinity;
          this._repaint();
        } }, el("span", {}, "Felt by Someone"), " \u2715"));
    }
    if (filtering) {
      chips.append(el("button", { class: "chip", type: "button", onclick: () => {
          this._filters = { longer: 0, kind: "all", cause: "all", felt: false };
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
    // A wait for the workers is a line, not a stall: sorted by length it
    // has no place (rule LOOP-13).
    const rows = shown.filter((stall) => byTime || !stall.workers).map((stall) => ({ at: stall.ended, stall }));
    // While a chip is set the list shows only what was asked for (rule
    // DASH-06); a group of lines chosen shows only those lines (DASH-19).
    const lineGroup = f.cause.startsWith(GROUP_CHOICE) ? f.cause.slice(GROUP_CHOICE.length) : null;
    const eventsShown = !filtering || (lineGroup && f.longer === 0 && f.kind === "all") || (f.felt && f.longer === 0 && f.kind === "all");
    if (byTime && eventsShown) {
      for (const event of today.events) {
        if (f.felt ? event.felt : !lineGroup || event.group === lineGroup) rows.push({ at: Date.parse(event.at), event });
      }
      // A run someone may have felt is on Automations; with Felt by
      // Someone set it is a line here too, its name opening it there
      // (rule DASH-26).
      if (f.felt) {
        for (const run of (today.felt && today.felt.runs) || []) {
          const words = `${run.name} held ${fmtSeconds(run.held_seconds)}; ${run.felt}`;
          const links = run.entity_id ? [{ words: run.name, view: "automations", find: run.entity_id }] : [];
          rows.push({ at: Date.parse(run.at), event: { words, links, group: "commands", felt: run.felt, seconds: run.held_seconds } });
        }
      }
    }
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
        // What took time has its length, and its time opens it in full;
        // a line that tells of one moment has neither (rule DASH-28).
        el("td", { class: "time" }, row.event.opens
          ? this._link(fmtWhen(new Date(row.at), withDay), this._linePath(row.event)) : fmtWhen(new Date(row.at), withDay)),
        el("td", { class: "num" }, typeof row.event.seconds === "number" ? fmtLasted(row.event.seconds) : null),
        el("td", { class: `what g-${row.event.group || "home_assistant"}` }, this._eventWords(row.event)))
      : row.stall.workers
      ? el("tr", { class: "event" },
        el("td", { class: "time" }, this._link(fmtWhen(new Date(row.at), withDay), this._stallPath(row.at))),
        el("td", { class: "num" }, fmtSeconds(row.stall.seconds)),
        el("td", { class: "what g-workers" }, this._link(workersWords(row.stall), this._stallPath(row.at))))
      : el("tr", {},
        el("td", { class: "time" }, this._link(fmtWhen(new Date(row.at), withDay), this._stallPath(row.at)),
          row.stall.during_start_up ? el("span", { class: "tag" }, "while starting") : null,
          row.stall.backup ? el("span", { class: "tag backup" }, "during a backup") : null),
        el("td", { class: `num ${lengthBand(row.stall.seconds)}` }, fmtSeconds(row.stall.seconds)),
        el("td", {}, row.stall.link ? this._link(row.stall.cause, row.stall.link) : row.stall.cause,
          row.stall.doing ? el("span", { class: "doing" }, row.stall.doing) : null,
          row.stall.working ? el("span", { class: "tag working", title: row.stall.working.id }, `on ${row.stall.working.name}`) : null,
          // A pile-up's tag already says many things were waiting.
          row.stall.why && !row.stall.waiting ? el("span", { class: "why" }, row.stall.why) : null,
          row.stall.library ? el("span", { class: "tag" }, row.stall.library) : null,
          row.stall.came_upon ? el("span", { class: "tag" }, `while ${row.stall.came_upon} was running`) : null,
          // A stall named for garbage collection already says it.
          row.stall.cleared && row.stall.kind !== "python" ? el("span", { class: "tag" }, `garbage collection ${fmtSeconds(row.stall.cleared)}`) : null,
          row.stall.workers ? el("span", { class: "tag" }, `workers busy, ${row.stall.waiting} jobs waiting`)
            : row.stall.waiting ? el("span", { class: "tag" }, `work piling up, ${row.stall.waiting} waiting`) : null,
          // The first few runs are named, the rest counted, so a stall
          // while Home Assistant starts stays one line (rule DASH-03).
          row.stall.automations.length ? el("span", { class: "tag" }, "during ",
            ...row.stall.automations.slice(0, RUNS_NAMED_IN_A_ROW).flatMap((name, i) => [i ? ", " : "",
              this._traceLink(name, row.stall.traces[i])]),
            row.stall.automations.length > RUNS_NAMED_IN_A_ROW
              ? ` and ${row.stall.automations.length - RUNS_NAMED_IN_A_ROW} more` : "") : null)));
    // The key names the colour of each group of lines shown (rule DASH-19).
    const present = new Set(visible.filter((row) => row.event || row.stall.workers)
      .map((row) => (row.event ? row.event.group || "home_assistant" : "workers")));
    const key = present.size
      ? el("p", { class: "key", "aria-label": "What the colours of the lines mean" },
        ...GROUPS.filter((g) => present.has(g.key)).map((g) => el("span", { class: `g-${g.key}` }, g.label)))
      : null;
    const table = visible.length || !filtering
      ? el("table", { class: "stalls" },
        el("thead", {}, el("tr", {}, this._sortHeading("ended", "Ended", false),
          this._sortHeading("seconds", "Length", true), el("th", {}, "What Was Running"))),
        el("tbody", {}, body))
      : el("p", { class: "muted" }, "No stalls match. Press Clear to see them all.");
    const more = [];
    const stallRowsTotal = rows.filter((row) => row.stall).length;
    const left = stallRowsTotal - stallsShown;
    if (left > 0) {
      const next = Math.min(this._pageSize || left, left);
      more.push(el("div", { class: "pager" },
        el("span", { class: "shown" }, `Showing ${thousands(stallsShown)} of ${thousands(stallRowsTotal)} stalls`),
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
    // The stalls while Home Assistant started are counted in the list, so
    // the line says how many, beside the card that counts them apart.
    const starting = (filtering ? shown : today.list).filter((s) => s.during_start_up && !s.workers).length;
    // Waits for the workers are listed but are not stalls (rule LOOP-13).
    const busy = (filtering ? shown : today.list).filter((s) => s.workers).length;
    const stallsListed = today.list.length - today.list.filter((s) => s.workers).length;
    const listed = busy || today.list.length !== stallsListed
      ? `${thousands(today.list.length)} listed` : `${thousands(stallsListed)} ${stallsListed === 1 ? "stall" : "stalls"}`;
    const summary = el("p", { class: "summary" }, `${filtering ? `${thousands(shown.length)} of ` : ""}${listed}, `
      + `${busy ? `${plural(busy, "wait", "waits")} for busy workers, ` : ""}`
      + `${starting ? `${thousands(starting)} while Home Assistant started, ` : ""}${order[this._sort.by][this._sort.dir]}.`);
    this._list.replaceChildren(title, chips, summary, ...notes, ...(key ? [key] : []), table, ...more);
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
