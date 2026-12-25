// Copyright (C) 2026 James Lander, The Thinking Home
// Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
// Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
//   Repository: https://github.com/TheThinkingHome/latency_sentinel
// File: tools/panel_checks/check_wiki_links.js, Version: 0.1.1 (2026-12-25)
// Panel checks: the dashboard's links to the wiki (rule DASH-27). Each
// view says how to read it, each Settings heading what its settings do,
// the outline what its rows mean, and Monitoring opens its own page; each
// in a new tab, each to a page the wiki has.
// Run with: LC_ALL=en_US.UTF-8 node check_wiki_links.js [path/to/panel.js]
const { check, open, text, settle, finish, stallRows } = require("./panel_harness");

const WIKI = "https://github.com/TheThinkingHome/latency_sentinel/wiki/";
// The wiki's pages and the sections linked to, as the wiki has them.
const PAGES = new Set(["Stalls-and-Why-They-Happen", "How-Latency-Sentinel-Works#how-a-cause-is-named", "Looking-Up-a-Slow-Moment",
  "Late-Automations", "Slow-Devices", "Alerts", "How-Long-History-Is-Kept", "Processor-Budget",
  "Alerts#each-device-gets-its-own-alert-floor", "Each-Step-Inside-a-Stall", "Garbage-Collection", "The-Monitoring-Switch"]);
const at = (path) => ({ prefix: "/latency-sentinel", path });
const helpOf = (root) => root.querySelector(".pane .help a.wiki");
const good = (a) => a && a.getAttribute("target") === "_blank" && a.getAttribute("rel").includes("noopener")
  && a.getAttribute("href").startsWith(WIKI) && PAGES.has(a.getAttribute("href").slice(WIKI.length));

(async () => {
  console.log("Each view");
  const views = [["/", "Stalls-and-Why-They-Happen"], ["/causes", "How-Latency-Sentinel-Works#how-a-cause-is-named"],
    ["/when", "Looking-Up-a-Slow-Moment"], ["/automations", "Late-Automations"], ["/devices", "Slow-Devices"],
    ["/alerts", "Alerts"]];
  for (const [path, page] of views) {
    const { root } = await open("full", { route: at(path) });
    await settle();
    const a = helpOf(root);
    check(`${path}: how to read it, in a new tab`, good(a) && a.getAttribute("href") === `${WIKI}${page}`
      && text(a) === "How to read this tab \u2197", a && a.getAttribute("href"));
  }

  console.log("Details and its outline");
  let opened = await open("full");
  let { root } = opened;
  await settle();
  stallRows(root).find((r) => text(r.children[1]) === "1.42 s").querySelector("td.time a").click();
  await settle();
  await settle();
  check("Details: how to read it", good(helpOf(root)) && helpOf(root).getAttribute("href") === `${WIKI}Looking-Up-a-Slow-Moment`);
  const outline = [...root.querySelectorAll(".details h3 a.wiki")];
  check("The outline: what its rows mean", outline.length === 1 && good(outline[0])
    && outline[0].getAttribute("href") === `${WIKI}Each-Step-Inside-a-Stall`);

  console.log("Monitoring");
  const monitoring = [...root.querySelectorAll(".part .label a.wiki")];
  check("Monitoring opens its own page", monitoring.length === 1 && good(monitoring[0]) && text(monitoring[0]) === "Monitoring"
    && monitoring[0].getAttribute("href") === `${WIKI}The-Monitoring-Switch`);

  console.log("Settings");
  ({ root } = await open("full", { route: at("/settings") }));
  await settle();
  check("No link on a closed heading", !root.querySelector(".settingspage a.wiki"));
  for (const button of [...root.querySelectorAll(".settingspage button.heading")]) {
    button.click();
    await settle();
  }
  const links = [...root.querySelectorAll(".settingspage .help a.wiki")].map((a) => a.getAttribute("href").slice(WIKI.length));
  check("Each open heading: what its settings do", links.join("|") === "How-Long-History-Is-Kept|Processor-Budget|Alerts#each-device-gets-its-own-alert-floor", links);
  check("Each in a new tab", [...root.querySelectorAll(".settingspage a.wiki")].every(good));
  check("Nothing raised", opened.errors.length === 0, opened.errors);

  finish();
})();
