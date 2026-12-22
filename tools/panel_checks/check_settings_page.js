// Copyright (C) 2026 James Lander, The Thinking Home
// Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
// Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
//   Repository: https://github.com/TheThinkingHome/latency_sentinel
// File: tools/panel_checks/check_settings_page.js, Version: 0.0.9 (2026-12-22)
// Panel checks: the Settings page (rule DASH-22). Opened from the ⋮
// menu at its own address and not on the row of views; each heading
// closed until pressed, with Configure's names and help; a change shown
// as not saved yet, Save greyed with nothing to save, only the changes
// sent, a refusal said in words; never redrawn by a live refresh.
// Run with: LC_ALL=en_US.UTF-8 node check_settings_page.js [path/to/panel.js]
const { check, open, text, settle, finish, payloads } = require("./panel_harness");

const at = (path) => ({ prefix: "/latency-sentinel", path });

(async () => {
  console.log("Settings page");
  const first = await open("full");
  await settle();
  first.root.querySelector(".dots").click();
  first.root.querySelector(".menu .settings").click();
  check("Settings in the ⋮ menu opens the Settings page", first.navigated.at(-1) === "/latency-sentinel/settings", first.navigated);

  const opened = await open("full", { route: at("/settings") });
  const { root } = opened;
  await settle();
  const page = root.querySelector(".pane .settingspage");
  check("Opened from its own address", Boolean(page), text(root.querySelector(".pane")));
  check("Not on the row of views", ![...root.querySelectorAll(".tab")].some((t) => text(t) === "Settings"));
  check("No view on the row is open", !root.querySelector('.tab[aria-selected="true"]'));
  check("Asked for in the person's language", opened.asked.includes("latency_sentinel/settings"));
  const headings = [...page.querySelectorAll("button.heading")];
  check("A heading for each group, in order", headings.map((h) => text(h).slice(2)).join("|") === "Storage|Processor Budget|Alert Floors", headings.map((h) => text(h)));
  check("Every heading closed to begin with", headings.every((h) => h.getAttribute("aria-expanded") === "false") && !page.querySelector(".field"));
  check("A link to Configure", Boolean(page.querySelector('a[href="/config/integrations/integration/latency_sentinel"]')));

  // The alert floors' deltas, in seconds, in steps as fine as Configure's
  // sliders (rule CFG-08).
  headings[2].click();
  const deltas = [...page.querySelectorAll(".field")];
  check("The four deltas under Alert Floors", deltas.map((f) => text(f.querySelector(".name"))).join("|")
    === "Automations Delta Low (Fast-Automation Grace, Seconds)|Automations Delta High (Slow-Automation Grace, Seconds)"
    + "|Devices Delta Low (Fast-Device Grace, Seconds)|Devices Delta High (Slow-Device Grace, Seconds)",
    deltas.map((f) => text(f.querySelector(".name"))));
  const low = deltas[0].querySelector('input[type="number"]');
  check("At its default, in tenths of a second", low.value === "0.5" && low.getAttribute("step") === "0.1"
    && text(deltas[0]).includes("s") && text(deltas[0]).includes("0.1 to 2"), [low.value, low.getAttribute("step"), text(deltas[0])]);

  headings[1].click();
  const fields = [...page.querySelectorAll(".field")].slice(0, 3);
  const names = fields.map((f) => text(f.querySelector(".name")));
  check("Configure's names under the heading", names.join("|") === "Processor Time Budget|Keep at Full Detail|Stall Outline", names);
  check("Configure's help under each name", text(fields[0].querySelector(".what")) === payloads.full.settings.headings[1].fields[0].help);
  const budget = fields[0].querySelector('input[type="number"]');
  check("The value Configure shows", budget.value === "20", budget.value);
  const kept = [...fields[1].querySelectorAll('input[type="checkbox"]')];
  check("A choice for each kind, with Configure's names, as kept", kept.length === 3
    && kept.map((b) => b.checked).join() === "true,true,false", kept.map((b) => b.checked));
  check("Stall outline the third choice, unticked at first", text(fields[1]).includes("Stall outline"), text(fields[1]));
  let save = page.querySelector(".pill");
  check("Save greyed with nothing to save", save && save.disabled);

  budget.value = "30";
  budget.dispatchEvent(new opened.window.Event("change"));
  const open1 = page.querySelector('button.heading[aria-expanded="true"]');
  check("A heading with a change says so", text(open1.querySelector(".waiting")) === "Not saved yet", text(open1));
  save = page.querySelector(".pill");
  check("Save ready once something changed", !save.disabled);
  check("Nothing sent until Save", opened.saves.length === 0);

  const before = page.querySelector('input[type="number"]');
  opened.subscriptions[0].callback({ marker: 200 });
  await settle();
  check("A live refresh leaves the page as it is", page.querySelector('input[type="number"]') === before && before.value === "30");

  page.querySelector('input[type="number"]').value = "999";
  page.querySelector('input[type="number"]').dispatchEvent(new opened.window.Event("change"));
  check("A value out of range is put back", page.querySelector('input[type="number"]').value === "30");

  page.querySelector(".pill").click();
  await settle();
  check("Only the changes are sent", opened.saves.length === 1 && JSON.stringify(opened.saves[0].settings) === JSON.stringify({ budget_seconds_per_hour: 30 }), opened.saves[0]);
  check("Saved, said in the bar", text(root.querySelector(".toolbar .note")) === "Saved.", text(root.querySelector(".toolbar .note")));
  check("Nothing left waiting after a save", !page.querySelector(".waiting"));
  check("The page shows what was saved", page.querySelector('input[type="number"]').value === "30" && page.querySelector(".pill").disabled);

  const refused = await open("full", { route: at("/settings"), change: {
    settingsSave: () => ({ saved: false, error: "A setting has a value that is not allowed, so nothing was saved." }),
  } });
  await settle();
  const other = refused.root.querySelector(".pane .settingspage");
  other.querySelector("button.heading").click();
  const box = other.querySelector('input[type="number"]');
  box.value = "10";
  box.dispatchEvent(new refused.window.Event("change"));
  other.querySelector(".pill").click();
  await settle();
  check("A refusal is said in words, never a code", text(other.querySelector(".refused")) === "A setting has a value that is not allowed, so nothing was saved.", text(other.querySelector(".refused")));
  check("The change still waits after a refusal", text(other.querySelector(".waiting")) === "Not saved yet");

  // Stall Outline: one box under Processor Budget, below Keep at Full
  // Detail (rule CFG-07).
  const third = await open("full", { route: at("/settings") });
  await settle();
  const outlinePage = third.root.querySelector(".pane .settingspage");
  outlinePage.querySelectorAll("button.heading")[1].click();
  const outlineField = outlinePage.querySelectorAll(".field")[2];
  check("Stall Outline by Configure's name", text(outlineField.querySelector(".name")) === "Stall Outline", text(outlineField));
  const outlineBox = outlineField.querySelectorAll('input[type="checkbox"]');
  check("One box, ticked as kept", outlineBox.length === 1 && outlineBox[0].checked, outlineBox.length);
  outlineBox[0].checked = false;
  outlineBox[0].dispatchEvent(new third.window.Event("change"));
  outlinePage.querySelector(".pill").click();
  await settle();
  check("Switching it off sends only it", third.saves.length === 1 && JSON.stringify(third.saves[0].settings) === JSON.stringify({ stall_outline: false }), third.saves[0]);
  finish();
})();
