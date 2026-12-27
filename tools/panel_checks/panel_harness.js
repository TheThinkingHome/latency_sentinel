// File: tools/panel_checks/panel_harness.js, Version: 0.1.5 (2026-12-27)
// What every panel check shares: the page loaded into a simulated browser
// (jsdom) at the address Home Assistant serves it from, its WebSocket
// calls answered from payloads.json, and the ok/FAIL count.
const fs = require("fs");
const path = require("path");
const crypto = require("crypto");
const { JSDOM, VirtualConsole } = require("jsdom");

const PANEL = process.argv[2] || path.join(__dirname, "..", "..", "custom_components", "latency_sentinel", "frontend", "panel.js");
const SOURCE = fs.readFileSync(PANEL, "utf8");
// The hash Home Assistant puts in the page's address (rule DASH-05).
const DIGEST = crypto.createHash("sha256").update(fs.readFileSync(PANEL)).digest("hex").slice(0, 12);
const payloads = JSON.parse(fs.readFileSync(path.join(__dirname, "payloads.json"), "utf8"));

let passed = 0;
let failed = 0;
function check(label, ok, detail) {
  if (ok) {
    passed += 1;
    console.log(`  ok    ${label}`);
  } else {
    failed += 1;
    console.log(`  FAIL  ${label}${detail !== undefined ? `\n        got: ${JSON.stringify(detail)}` : ""}`);
  }
}
const settle = () => new Promise((resolve) => setTimeout(resolve, 30));

// The page is a module, and jsdom runs classic scripts: the one word a
// classic script cannot hold, import.meta.url, is given as the address
// the module would have been loaded from.
function moduleSource(digest) {
  return SOURCE.split("import.meta.url").join(JSON.stringify(`http://ha.test/latency_sentinel_panel/panel.${digest}.js`));
}

function newWindow() {
  const virtualConsole = new VirtualConsole();
  const errors = [];
  virtualConsole.on("jsdomError", (err) => {
    if (!String(err.message).includes("Not implemented")) errors.push(err.message);
  });
  virtualConsole.on("error", (message) => errors.push(String(message)));
  const dom = new JSDOM("<!DOCTYPE html><html><body></body></html>", {
    runScripts: "outside-only", url: "http://ha.test/latency-sentinel", virtualConsole,
  });
  const { window } = dom;
  window.customElements.define("ha-menu-button", class extends window.HTMLElement {});
  window.eval(moduleSource(DIGEST));
  return { window, errors };
}

// Opens the page in a window, answering its calls: `house` names a set of
// replies in payloads.json; `change` may alter a copy of a reply;
// `stored` is the viewer's time choices as Home Assistant stores them
// (undefined for none saved); `served` the hash the server says it serves.
// `pushed` is the page hash the server sends a tab that subscribes, and
// `marker` the change marker it sends with it (the status says 100), as
// Home Assistant's frontend subscribes again on each reconnect;
// `subscriptions` collects each one so a check can push more or see it
// ended. `route` is the address Home Assistant gives the panel; `services`
// collects each service the page calls.
async function open(house = "full", {
  window, errors, change, stored, served, pushed, marker = 100, locale, language = "en", fail, route, refuse, traced,
} = {}) {
  if (!window) ({ window, errors } = newWindow());
  const panel = window.document.createElement("latency-sentinel-panel");
  panel.narrow = false;
  window.document.body.append(panel);
  const asked = [];
  const periods = [];
  const subscriptions = [];
  const services = [];
  const saves = [];
  const tests = [];
  panel.route = route || { prefix: "/latency-sentinel", path: "" };
  panel.hass = {
    callService: async (domain, service, data) => {
      services.push({ domain, service, data });
      if (refuse) throw refuse;
    },
    config: { time_zone: "America/Guayaquil", language },
    // What the browser says; the page must not follow it (rule DASH-08).
    locale: locale || { language: "en", time_format: "12" },
    connection: {
      subscribeMessage: async (callback, message) => {
        asked.push(message.type);
        if (fail) throw fail;
        const subscription = { callback, message, ended: false };
        subscriptions.push(subscription);
        callback({ panel: pushed === undefined ? DIGEST : pushed, marker });
        return () => { subscription.ended = true; };
      },
      sendMessagePromise: async (message) => {
        asked.push(message.type);
        if (fail) throw fail;
        // Home Assistant's kept traces: the ids given, or, with none given,
        // a command this Home Assistant does not answer.
        if (message.type === "trace/list") {
          if (!traced) throw new Error("unknown command");
          return traced.map((id, i) => ({ item_id: id, run_id: `run_${i}`, domain: "automation" }));
        }
                if (message.type === "frontend/get_user_data") {
          if (stored === "refuse") throw new Error("refused");
          return { value: stored === undefined ? null : stored };
        }
        const kind = message.type.replace("latency_sentinel/", "");
        // The Announcements view's settings and counts, and each save, with
        // the settings sent (rule NOTE-02).
        // The Settings page and each save, with the changes sent (rule DASH-22).
        if (kind === "settings") {
          const source = payloads[house].settings;
          if (!source) throw Object.assign(new Error("not loaded"), { code: "not_loaded" });
          return JSON.parse(JSON.stringify(source));
        }
        if (kind === "settings/save") {
          saves.push({ settings: JSON.parse(JSON.stringify(message.changes)) });
          const answer = change && change.settingsSave;
          if (answer) return answer(message.changes);
          // The page as saved, as the server sends it back.
          const page = JSON.parse(JSON.stringify(payloads[house].settings));
          for (const heading of page.headings) {
            for (const field of heading.fields) if (field.id in message.changes) field.value = message.changes[field.id];
          }
          return { saved: true, page };
        }
        // Send Test Alert (rule NOTE-07): each speaker kept, said or not.
        if (kind === "announcements/test") {
          tests.push(true);
          const answer = change && change.announcementsTest;
          if (answer) return answer();
          return { engine: "", speakers: [] };
        }
        if (kind === "announcements" || kind === "announcements/save") {
          if (kind === "announcements/save") saves.push(JSON.parse(JSON.stringify(message.settings)));
          const source = payloads[house].announcements;
          if (!source) throw Object.assign(new Error("not loaded"), { code: "not_loaded" });
          const reply = JSON.parse(JSON.stringify(source));
          if (kind === "announcements/save") reply.settings = message.settings;
          const changing = change && change.announcements;
          return changing ? changing(reply) || reply : reply;
        }
        // The Automations view's reply, and one stall in full (rules
        // DASH-17, DASH-18), from the captures.
        // One coloured line in full (rule DASH-28).
        if (kind === "line") {
          asked.push(`line:${message.at}|${message.kind}`);
          const source = (payloads[house].lines || {})[`${message.at}|${message.kind}`];
          if (!source) throw Object.assign(new Error("not kept"), { code: "not_found" });
          const reply = JSON.parse(JSON.stringify(source));
          const changing = change && change.line;
          return changing ? changing(reply) || reply : reply;
        }
        if (kind === "automations" || kind === "stall") {
          asked.push(`${kind}:${message.period === "day" ? `day:${message.day}` : message.period || message.ended}`);
          const source = kind === "automations"
            ? (payloads[house].automations || {})[message.period === "day" ? `day:${message.day}` : message.period]
            : (payloads[house].stalls || {})[String(message.ended)];
          if (!source) throw Object.assign(new Error("not kept"), { code: kind === "stall" ? "not_found" : "not_kept" });
          const reply = JSON.parse(JSON.stringify(source));
          const changing = change && change[kind];
          return changing ? changing(reply) || reply : reply;
        }
        // The Devices view's reply, and one device's answers (rule
        // DASH-20), from the captures; a period with no capture of its own
        // is answered from today's.
        if (kind === "devices" || kind === "device_answers") {
          const period = message.period === "day" ? `day:${message.day}` : message.period;
          asked.push(`${kind}:${period}${kind === "device_answers" ? `|${message.device}` : ""}`);
          const kept = payloads[house][kind] || {};
          const source = kind === "devices"
            ? kept[period] || kept.today
            : kept[`${period}|${message.device}`] || kept[`today|${message.device}`];
          if (!source) throw Object.assign(new Error("not kept"), { code: "not_kept" });
          const reply = JSON.parse(JSON.stringify(source));
          const changing = change && change[kind];
          return changing ? changing(reply) || reply : reply;
        }
        // One day is answered from its own capture, and a day not kept is
        // refused, as the server refuses it (rule DASH-14).
        const key = message.period === "day" ? `day:${message.day}` : message.period;
        if (kind === "period") periods.push(key);
        if (kind === "period" && message.period === "day" && !payloads[house].periods[key]) {
          throw Object.assign(new Error("That day is no longer kept."), { code: "not_kept" });
        }
        const source = kind === "period"
          ? payloads[house].periods[key] || payloads[house].periods.today
          : payloads[house][kind];
        const reply = JSON.parse(JSON.stringify(source));
        if (kind === "status") {
          reply.panel = served === undefined ? DIGEST : served;
          reply.marker = 100;
        }
        // A check changes a period's reply by the name the page used for
        // it before periods: "today".
        const changing = change && (change[kind] || (kind === "period" && change.today));
        return changing ? changing(reply) || reply : reply;
      },
    },
  };
  // Home Assistant's router, as far as the page needs it: an address
  // under the panel becomes its route, and every address is collected.
  const navigated = [];
  window.addEventListener("location-changed", () => {
    const where = window.location.pathname;
    navigated.push(where);
    const prefix = panel.route.prefix;
    if (where === prefix || where.startsWith(`${prefix}/`)) panel.route = { prefix, path: where.slice(prefix.length) };
  });
  await settle();
  return { window, panel, root: panel.shadowRoot, errors, asked, subscriptions, periods, services, navigated, saves, tests };
}

// A period's reply with its rows written out by name, as the page does.
function periodOf(house, period = "today") {
  const reply = JSON.parse(JSON.stringify(payloads[house].periods[period]));
  reply.list = reply.rows.map((row) => ({
    ended: row[0],
    seconds: row[1],
    during_start_up: row[2] === 1,
    cause: reply.causes[row[3]].name,
    kind: reply.causes[row[3]].kind,
    library: row[4] >= 0 ? reply.libraries[row[4]] : null,
    automations: row[5].map((i) => reply.automations[i]),
    waiting: row[7] || 0,
    workers: row[8] === 1,
  }));
  return reply;
}
// A change to a reply's rows, written as a change to the list by name.
function changeList(edit) {
  return (reply) => {
    const keep = new Set(edit(reply.rows.map((row, i) => ({ i, seconds: row[1] }))).map((row) => row.i));
    reply.rows = reply.rows.filter((row, i) => keep.has(i));
  };
}

function text(node) {
  return node ? node.textContent.replace(/\s+/g, " ").trim() : "";
}
function rows(root) {
  return [...root.querySelectorAll("tbody tr")];
}
// The listed items the list pages through: the stalls, and the waits for
// the worker threads, which are drawn as lines (rule LOOP-13).
function stallRows(root) {
  return rows(root).filter((row) => !row.classList.contains("event") || row.querySelector("td.g-workers"));
}
function chip(root, words) {
  return [...root.querySelectorAll("button.chip")].find((button) => text(button).startsWith(words));
}
function menuItems(root) {
  return [...root.querySelectorAll(".chips .menu button, .chip-box .menu button")].map((button) => ({
    button,
    label: text(button.firstChild),
    count: Number(text(button.lastChild).replace(/[(),]/g, "")),
    chosen: button.classList.contains("chosen"),
    disabled: button.disabled,
  }));
}
async function choose(root, chipWords, itemLabel) {
  chip(root, chipWords).click();
  await settle();
  const item = menuItems(root).find((entry) => entry.label === itemLabel);
  if (!item) throw new Error(`no "${itemLabel}" under "${chipWords}"`);
  item.button.click();
  await settle();
}

function finish() {
  console.log(`\n${passed} passed, ${failed} failed`);
  process.exit(failed ? 1 : 0);
}

module.exports = {
  DIGEST, SOURCE, payloads, periodOf, changeList, check, settle, newWindow, moduleSource, open, text, rows, stallRows, chip, menuItems, choose, finish,
};
