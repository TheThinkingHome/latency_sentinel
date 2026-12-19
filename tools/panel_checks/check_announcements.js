// Copyright (C) 2026 James Lander, The Thinking Home
// Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
// Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
//   Repository: https://github.com/TheThinkingHome/latency_sentinel
// File: tools/panel_checks/check_announcements.js, Version: 0.0.8 (2026-12-19)
// Panel checks: the Alerts view (rules NOTE-02, NOTE-03): every kind
// with its title and detail, its event and voice choices, all off, the
// counts beside them; the voice assistants by friendly name, restarts
// and backups left out; a change kept a moment later, and the view
// never redrawn by a live refresh.
// Run with: LC_ALL=en_US.UTF-8 node check_announcements.js [path/to/panel.js]
const { check, open, text, settle, finish, payloads } = require("./panel_harness");

const at = (path) => ({ prefix: "/latency-sentinel", path });
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

(async () => {
  console.log("Alerts");
  const opened = await open("full", { route: at("/alerts") });
  const { root } = opened;
  await settle();
  const view = root.querySelector(".pane .announce");
  check("Opened from its own address", Boolean(view), text(root.querySelector(".pane")));
  check("Its tab is the open one", text(root.querySelector('.tab[aria-selected="true"]')) === "Alerts");
  check("No period chip on a view of settings", !root.querySelector(".pane .chips.period"));
  const rows = [...view.querySelectorAll("tbody tr")];
  check("A row for each kind, in the server's order", rows.length === payloads.full.announcements.kinds.length, rows.length);
  const titles = rows.map((r) => r.children[0].firstChild.textContent);
  check("James's titles, in his order", titles.join("|") === "Device Latency|Command Latency|Combined Latency|Home Assistant Latency|Automations & Scripts Delayed|Automations & Scripts Delaying Others|Slow Updates", titles);
  check("Each with its detail", text(rows[0].querySelector(".what")) === "Latency caused by the device or its network.", text(rows[0].querySelector(".what")));
  const kindBoxes = [...view.querySelectorAll('tbody input[type="checkbox"]')];
  check("Every kind off to begin with", kindBoxes.length === rows.length * 2 && kindBoxes.every((b) => !b.checked));
  const onBox = view.querySelector('.top input[aria-label="Alerts on"]');
  check("Off at the top to begin with", onBox && !onBox.checked);
  const restarts = view.querySelector('.top input[aria-label="Suppress alerts while Home Assistant restarts"]');
  const backups = view.querySelector('.top input[aria-label="Suppress alerts while Home Assistant makes a backup"]');
  check("Restarts and backups left out to begin with", restarts && restarts.checked && backups && backups.checked);
  const stalled = rows.find((r) => text(r.children[0]).startsWith("Home Assistant Latency"));
  const [eventOver, voiceOver] = stalled.querySelectorAll('input[type="number"]');
  check("Separate thresholds for event and voice", eventOver.value === "1" && voiceOver.value === "3", [eventOver.value, voiceOver.value]);
  check("Yesterday's counts beside each", text(stalled.children[3]) === "1 as events0 spoken", text(stalled.children[3]));
  const failing = rows.find((r) => text(r.children[0]).startsWith("Slow Updates"));
  check("A kind with no threshold counts in the same words", /^\d+ as events\d+ spoken$/.test(text(rows[rows.length - 1].children[3])), text(rows[rows.length - 1].children[3]));
  check("A kind with no threshold says when", text(failing.children[1]).includes("when it starts") && !failing.querySelector('input[type="number"]'));
  const voices = [...view.querySelectorAll(".top label.voice")];
  // Device and Combined Latency need Device Sentinel (rule NOTE-02).
  const rowOf = (title) => [...view.querySelectorAll("tbody tr")].find((tr) => text(tr.children[0]).startsWith(title));
  const device = rowOf("Device Latency");
  check("Without Device Sentinel, its rows stay but cannot be chosen",
    device && [...device.querySelectorAll("input")].every((i) => i.disabled)
    && [...rowOf("Combined Latency").querySelectorAll("input")].every((i) => i.disabled)
    && [...rowOf("Command Latency").querySelectorAll("input")].every((i) => !i.disabled));
  check("And say Device Sentinel is needed, with where to get it",
    text(device.querySelector(".timedby")) === "Needs Device Sentinel, which times how long each device takes to carry out a command. Get Device Sentinel"
    && device.querySelector(".timedby a").getAttribute("href").includes("repository=device_sentinel"), text(device.querySelector(".timedby")));
  check("Rows Device Sentinel doesn't time say nothing of it", !rowOf("Command Latency").querySelector(".timedby"));
  check("Each voice assistant by its friendly name, none chosen", voices.map((v) => text(v)).join("|") === "Hall voice|Kitchen speaker" && voices.every((v) => !v.querySelector("input").checked), voices.map((v) => text(v)));
  check("One set of quiet hours", view.querySelectorAll('.top input[type="time"]').length === 2 && view.querySelectorAll('tbody input[type="time"]').length === 0);

  const eventBox = stalled.querySelector('input[type="checkbox"]');
  eventBox.checked = true;
  eventBox.dispatchEvent(new opened.window.Event("change"));
  eventOver.value = "0.5";
  eventOver.dispatchEvent(new opened.window.Event("change"));
  check("Nothing kept at once", opened.saves.length === 0);
  await wait(700);
  await settle();
  check("Kept once, a moment after the last change", opened.saves.length === 1, opened.saves.length);
  const kept = opened.saves[0] && opened.saves[0].kinds.home_assistant_latency;
  check("What was chosen is what is kept", kept && kept.event === true && kept.event_over === 0.5, kept);
  check("Said in the bar", text(root.querySelector(".toolbar .note")) === "Alerts saved", text(root.querySelector(".toolbar .note")));
  voices[1].querySelector("input").checked = true;
  voices[1].querySelector("input").dispatchEvent(new opened.window.Event("change"));
  voices[0].querySelector("input").checked = true;
  voices[0].querySelector("input").dispatchEvent(new opened.window.Event("change"));
  await wait(700);
  check("More than one voice assistant kept", opened.saves.length === 2 && opened.saves[1].speakers.join("|") === "media_player.kitchen_speaker|assist_satellite.hall_voice", opened.saves[1] && opened.saves[1].speakers);
  voiceOver.value = "0";
  voiceOver.dispatchEvent(new opened.window.Event("change"));
  await wait(700);
  check("A threshold out of range is put back, not kept", voiceOver.value === "3" && opened.saves.length === 2, [voiceOver.value, opened.saves.length]);

  const before = view.querySelector('tbody input[type="number"]');
  opened.subscriptions[0].callback({ marker: 200 });
  await settle();
  check("A live refresh leaves the boxes as they are", view.querySelector('tbody input[type="number"]') === before && root.querySelector(".pane .announce") === view);

  // With Device Sentinel set up: chosen as any other, with which devices
  // it times.
  const withDs = await open("full", { route: { prefix: "/latency-sentinel", path: "/alerts" }, change: {
    announcements: (reply) => { reply.device_sentinel = { ready: true, version: "0.31.9" }; return reply; } } });
  await settle();
  const dsView = withDs.root.querySelector(".pane .announce");
  const dsRow = [...dsView.querySelectorAll("tbody tr")].find((tr) => text(tr.children[0]).startsWith("Device Latency"));
  check("With Device Sentinel, its rows can be chosen", [...dsRow.querySelectorAll("input")].every((i) => !i.disabled));
  check("And say which devices it times", text(dsRow.querySelector(".timedby")) === "Timed by Device Sentinel for the devices it can time. See the Response Event section of Device Sentinel's Automation Events wiki."
    && dsRow.querySelector(".timedby a").getAttribute("href").endsWith("/wiki/Automation-Events#response-event"), text(dsRow.querySelector(".timedby")));
  finish();
})();
