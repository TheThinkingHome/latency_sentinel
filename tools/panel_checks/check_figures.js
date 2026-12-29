// Copyright (C) 2026 James Lander, The Thinking Home
// Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
// Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
//   Repository: https://github.com/TheThinkingHome/latency_sentinel
// File: tools/panel_checks/check_figures.js, Version: 1.5.1 (2026-12-29)
// Panel checks: the figures at the top of Stalls open what they count
// (rule DASH-26). The count shows the whole list, Time Held Up opens
// Causes, Longest Stall opens that stall's Details, and Felt by Someone
// narrows the list to what someone may have felt, with a chip to clear it.
// Run with: LC_ALL=en_US.UTF-8 node check_figures.js [path/to/panel.js]
const { check, open, text, stallRows, settle, finish, payloads } = require("./panel_harness");

const figure = (root, label) => [...root.querySelectorAll(".figure")].find((f) => text(f.querySelector(".label")) === label);
const lines = (root) => [...root.querySelectorAll("tr.event td.what")].map((td) => text(td));

(async () => {
  const today = payloads.full.periods.today;

  console.log("Which figures are buttons");
  let opened = await open("full");
  let { root } = opened;
  await settle();
  const labels = [...root.querySelectorAll(".figure")].map((f) => [text(f.querySelector(".label")), f.tagName]);
  check("Four figures are buttons, the cost is not", labels.map(([, tag]) => tag).join() === "BUTTON,BUTTON,BUTTON,BUTTON,DIV", labels);
  check("Felt by Someone says it is not pressed", figure(root, "Felt by Someone").getAttribute("aria-pressed") === "false");

  console.log("Longest Stall");
  figure(root, "Longest Stall").click();
  await settle();
  await settle();
  check("Opens that stall's Details", opened.window.location.pathname.endsWith("/details")
    && opened.window.location.search === `?stall=${today.longest_at}`, opened.window.location.href);
  check("The 1.42 s stall", text(root.querySelector(".details")).includes("1.42 s"));

  console.log("Time Held Up");
  opened = await open("full");
  ({ root } = opened);
  await settle();
  figure(root, "Time Held Up").click();
  await settle();
  check("Opens Causes", opened.window.location.pathname.endsWith("/causes") && root.querySelector(".causes") !== null);

  console.log("Felt by Someone");
  opened = await open("full");
  ({ root } = opened);
  await settle();
  const allStalls = stallRows(root).length;
  figure(root, "Felt by Someone").click();
  await settle();
  const felt = stallRows(root).map((r) => text(r.children[1]));
  check("Only the stalls that held what someone felt", felt.join() === "0.35 s,0.21 s,0.18 s" && allStalls > felt.length, felt);
  const said = lines(root);
  check("The felt command's line, and no other line", said.filter((l) => l.startsWith("Command to")).length === 1
    && said.some((l) => l.startsWith("Command to light.porch") && l.endsWith("felt everywhere")), said);
  check("The felt run's length, how long it was held", [...root.querySelectorAll("tr.event")]
    .some((tr) => text(tr).includes("Porch lights held 0.35 s") && text(tr.children[1]) === "0.35 s"));
  check("The felt run as a line, its name a link", said.includes("Porch lights held 0.35 s; felt at a switch")
    && [...root.querySelectorAll("tr.event td.what a")].some((a) => text(a) === "Porch lights"), said);
  check("The figure shows it is pressed", figure(root, "Felt by Someone").getAttribute("aria-pressed") === "true");
  const chip = root.querySelector(".felt-chip");
  check("A chip to clear it", chip && text(chip) === "Felt by Someone \u2715");
  chip.click();
  await settle();
  check("Cleared: every stall back", stallRows(root).length === allStalls && !root.querySelector(".felt-chip")
    && figure(root, "Felt by Someone").getAttribute("aria-pressed") === "false");
  figure(root, "Felt by Someone").click();
  await settle();
  figure(root, "Felt by Someone").click();
  await settle();
  check("Pressed again: cleared", stallRows(root).length === allStalls);

  console.log("The count");
  figure(root, "Felt by Someone").click();
  await settle();
  const count = [...root.querySelectorAll(".figure")][0];
  count.click();
  await settle();
  check("Shows every stall, every chip cleared", stallRows(root).length === allStalls && !root.querySelector(".felt-chip"));

  console.log("A felt run opens on Automations");
  figure(root, "Felt by Someone").click();
  await settle();
  [...root.querySelectorAll("tr.event td.what a")].find((a) => text(a) === "Porch lights").click();
  await settle();
  await settle();
  const autos = root.querySelector(".autos");
  check("Automations, found by the run's entity ID", autos && autos.querySelector(".find input").value === "automation.porch_lights");
  check("Nothing raised", opened.errors.length === 0, opened.errors);

  console.log("A house with nothing to open");
  opened = await open("empty");
  ({ root } = opened);
  await settle();
  check("No stalls: only the count is a button",
    [...root.querySelectorAll(".figure")].map((f) => f.tagName).join() === "BUTTON,DIV,DIV,DIV,DIV",
    [...root.querySelectorAll(".figure")].map((f) => f.tagName));
  check("Nothing raised", opened.errors.length === 0, opened.errors);

  finish();
})();
