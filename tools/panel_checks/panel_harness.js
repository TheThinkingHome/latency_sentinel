// File: tools/panel_checks/panel_harness.js, Version: 0.0.5 (2026-12-08)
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
async function open(house = "full", { window, errors, change, stored, served, locale, language = "en", fail } = {}) {
  if (!window) ({ window, errors } = newWindow());
  const panel = window.document.createElement("latency-sentinel-panel");
  panel.narrow = false;
  window.document.body.append(panel);
  const asked = [];
  panel.hass = {
    config: { time_zone: "America/Guayaquil", language },
    // What the browser says; the page must not follow it (rule DASH-08).
    locale: locale || { language: "en", time_format: "12" },
    connection: {
      sendMessagePromise: async (message) => {
        asked.push(message.type);
        if (fail) throw fail;
        if (message.type === "frontend/get_user_data") {
          if (stored === "refuse") throw new Error("refused");
          return { value: stored === undefined ? null : stored };
        }
        const kind = message.type.replace("latency_sentinel/", "");
        const reply = JSON.parse(JSON.stringify(payloads[house][kind]));
        if (kind === "status") reply.panel = served === undefined ? DIGEST : served;
        return change && change[kind] ? change[kind](reply) || reply : reply;
      },
    },
  };
  await settle();
  return { window, panel, root: panel.shadowRoot, errors, asked };
}

function text(node) {
  return node ? node.textContent.replace(/\s+/g, " ").trim() : "";
}
function rows(root) {
  return [...root.querySelectorAll("tbody tr")];
}
function stallRows(root) {
  return rows(root).filter((row) => !row.classList.contains("event"));
}
function chip(root, words) {
  return [...root.querySelectorAll("button.chip")].find((button) => text(button).startsWith(words));
}
function menuItems(root) {
  return [...root.querySelectorAll(".menu button")].map((button) => ({
    button,
    label: text(button.firstChild),
    count: Number(text(button.lastChild).replace(/[()]/g, "")),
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
  DIGEST, SOURCE, payloads, check, settle, newWindow, moduleSource, open, text, rows, stallRows, chip, menuItems, choose, finish,
};
