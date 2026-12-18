// Copyright (C) 2026 James Lander, The Thinking Home
// Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
// Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
//   Repository: https://github.com/TheThinkingHome/latency_sentinel
// File: tools/panel_checks/check_announcements.js, Version: 0.0.8 (2026-12-17)
// Panel checks: the Announcements view (rules NOTE-02, NOTE-03): every
// kind with its event and voice choices, all off, the counts beside
// them, a change kept a moment later and the counts redrawn, and the
// view never redrawn by a live refresh.
// Run with: LC_ALL=en_US.UTF-8 node check_announcements.js [path/to/panel.js]
const { check, open, text, settle, finish, payloads } = require("./panel_harness");

const at = (path) => ({ prefix: "/latency-sentinel", path });
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

(async () => {
  console.log("Announcements");
  const opened = await open("full", { route: at("/announcements") });
  const { root } = opened;
  await settle();
  const view = root.querySelector(".pane .announce");
  check("Opened from its own address", Boolean(view), text(root.querySelector(".pane")));
  check("Its tab is the open one", text(root.querySelector('.tab[aria-selected="true"]')) === "Announcements");
  check("No period chip on a view of settings", !root.querySelector(".pane .chips.period"));
  const rows = [...view.querySelectorAll("tbody tr")];
  check("A row for each kind, in the server's order", rows.length === payloads.full.announcements.kinds.length, rows.length);
  check("The slow device first, by name", text(rows[0].children[0]).startsWith("Slow device answer"), text(rows[0].children[0]));
  const boxes = [...view.querySelectorAll('input[type="checkbox"]')];
  check("Everything off to begin with", boxes.length === 1 + rows.length * 2 && boxes.every((b) => !b.checked), boxes.map((b) => b.checked));
  const stalled = rows.find((r) => text(r.children[0]).startsWith("Home Assistant stalled"));
  const [eventOver, voiceOver] = stalled.querySelectorAll('input[type="number"]');
  check("Separate thresholds for event and voice", eventOver.value === "1" && voiceOver.value === "3", [eventOver.value, voiceOver.value]);
  check("Yesterday's counts beside each", text(stalled.children[3]) === "1 as events0 spoken", text(stalled.children[3]));
  const failing = rows.find((r) => text(r.children[0]).startsWith("Updates failing"));
  check("A kind with no threshold says when", text(failing.children[1]).includes("when it starts") && !failing.querySelector('input[type="number"]'));
  const speaker = view.querySelector("select");
  check("Voice assistants to choose from, none chosen", speaker.value === "" && [...speaker.options].map((o) => o.textContent).join("|") === "None chosen|Hall voice|Kitchen speaker", [...speaker.options].map((o) => o.textContent));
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
  const kept = opened.saves[0] && opened.saves[0].kinds.stalled;
  check("What was chosen is what is kept", kept && kept.event === true && kept.event_over === 0.5, kept);
  check("Said in the bar", text(root.querySelector(".toolbar .note")) === "Announcements saved", text(root.querySelector(".toolbar .note")));
  voiceOver.value = "0";
  voiceOver.dispatchEvent(new opened.window.Event("change"));
  await wait(700);
  check("A threshold out of range is put back, not kept", voiceOver.value === "3" && opened.saves.length === 1, [voiceOver.value, opened.saves.length]);

  const before = view.querySelector('tbody input[type="number"]');
  opened.subscriptions[0].callback({ marker: 200 });
  await settle();
  check("A live refresh leaves the boxes as they are", view.querySelector('tbody input[type="number"]') === before && root.querySelector(".pane .announce") === view);
  finish();
})();
