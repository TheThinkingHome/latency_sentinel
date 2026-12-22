// Copyright (C) 2026 James Lander, The Thinking Home
// Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
// Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
//   Repository: https://github.com/TheThinkingHome/latency_sentinel
// File: tools/panel_checks/check_find.js, Version: 0.0.9 (2026-12-22)
// Panel checks: Find and sort on the Automations and Devices views
// (rules DASH-17, DASH-20, DASH-24, DASH-25). A Find box narrows each view as it
// is typed in, case and accents set aside, says how many are shown, and
// keeps its place; the Automations table sorts by any heading; a heading
// not sorted on shows that it can be.
// Run with: LC_ALL=en_US.UTF-8 node check_find.js [path/to/panel.js]
const { check, open, text, settle, finish } = require("./panel_harness");

const at = (path) => ({ prefix: "/latency-sentinel", path });
const type = async (opened, input, words) => {
  input.focus();
  input.value = words;
  input.setSelectionRange(words.length, words.length);
  input.dispatchEvent(new opened.window.Event("input"));
  await settle();
};

(async () => {
  console.log("Automations: Find");
  let opened = await open("full", { route: at("/automations") });
  let { root } = opened;
  await settle();
  const autos = () => root.querySelector(".autos");
  const autoRows = () => [...autos().querySelectorAll("table")[0].querySelectorAll("tbody tr")].map((r) => text(r.children[0]));
  const runRows = () => [...autos().querySelectorAll("tr.run")];
  let input = autos().querySelector(".find input");
  check("A Find box above the table", input && input.getAttribute("placeholder") === "Find an automation or script"
    && autos().querySelector(".find").nextElementSibling.classList.contains("wide"));
  check("Both listed to begin with, no count", autoRows().length === 2 && text(autos().querySelector(".find .count")) === "");
  await type(opened, input, "PÓRCH");
  check("Narrowed as typed, case and accents set aside", autoRows().join() === "Porch lights", autoRows());
  check("The runs narrowed too", runRows().length === 1 && text(runRows()[0]).includes("Porch lights"));
  check("How many are shown, said", text(autos().querySelector(".find .count")) === "1 of 2 automations and scripts, 1 of 1 runs",
    text(autos().querySelector(".find .count")));
  check("The same box, still focused, its place kept", autos().querySelector(".find input") === input
    && root.activeElement === input && input.selectionStart === 5);
  await type(opened, input, "hall");
  check("By another name", autoRows().join() === "Hall");
  check("No run of it: said", text(autos()).includes("No held-up or holding run matches \u201chall\u201d."));
  await type(opened, input, "automation.hall");
  check("By its entity ID", autoRows().join() === "Hall");
  await type(opened, input, "garage");
  check("Nothing found: said in words, no empty table",
    text(autos()).includes("No automation or script matches \u201cgarage\u201d.") && autos().querySelectorAll("table").length === 0);
  await type(opened, input, "");
  check("Cleared: every one back", autoRows().length === 2 && runRows().length === 1);

  console.log("Automations: sort");
  const heading = (words) => [...autos().querySelectorAll("button.sort")].find((b) => text(b).startsWith(words));
  check("Every heading sorts", autos().querySelectorAll("table")[0].querySelectorAll("th button.sort").length === 6);
  check("In the server's order until pressed", autoRows().join() === "Porch lights,Hall" && !autos().querySelector("button.sort.on"));
  heading("Runs").click();
  await settle();
  check("Runs: most first", autoRows().join() === "Hall,Porch lights" && text(heading("Runs")) === "Runs \u2193");
  heading("Runs").click();
  await settle();
  check("Pressed again: fewest first", autoRows().join() === "Porch lights,Hall" && text(heading("Runs")) === "Runs \u2191"
    && heading("Runs").closest("th").getAttribute("aria-sort") === "ascending");
  heading("Automation").click();
  await settle();
  check("By name: A to Z first", autoRows().join() === "Hall,Porch lights");
  heading("Slowest").click();
  await settle();
  check("Slowest: slowest first", autoRows().join() === "Porch lights,Hall");
  input = autos().querySelector(".find input");
  await type(opened, input, "h");
  check("Find and sort together", autoRows().join() === "Porch lights,Hall" && text(heading("Slowest")) === "Slowest \u2193");
  const css = [...root.querySelectorAll("style")].map((s) => s.textContent).join("\n");
  check("A heading not sorted on shows that it sorts", /\.sort:not\(\.on\)::after\s*\{\s*content: " \u2195"/.test(css));
  check("Nothing raised", opened.errors.length === 0, opened.errors);

  console.log("Devices: Find");
  opened = await open("full", { route: at("/devices") });
  ({ root } = opened);
  await settle();
  const devs = () => root.querySelector(".devs");
  const tables = () => [...devs().children].filter((node) => node.classList.contains("wide")).map((node) => node.querySelector("table"));
  const deviceNames = () => (tables().at(-1) ? [...tables().at(-1).querySelectorAll("tbody > tr.run")].map((r) => text(r.querySelector("button.opener")).replace(/^[▸▾] /, "")) : []);
  const integrations = () => [...tables()[0].querySelectorAll("tbody tr")].map((r) => text(r.children[0]));
  input = devs().querySelector(".find input");
  check("A Find box", input && input.getAttribute("placeholder") === "Find a device or integration");
  check("Everything to begin with", deviceNames().length === 3 && integrations().length === 3);
  await type(opened, input, "kitchen");
  check("A device by its name", deviceNames().join() === "Kitchen plug" && tables().length === 1, deviceNames());
  check("How many are shown, said", text(devs().querySelector(".find .count")) === "1 of 3 devices, 0 of 3 integrations");
  await type(opened, input, "esphome");
  check("By its integration: the integration's line and its devices", integrations().join() === "ESPHome" && deviceNames().join() === "Attic fan");
  check("Still focused", root.activeElement === input);
  await type(opened, input, "garage");
  check("Nothing found: said in words", text(devs()).includes("No device or integration matches \u201cgarage\u201d.") && tables().length === 0);
  await type(opened, input, "");
  check("Cleared: everything back", deviceNames().length === 3);
  check("Nothing raised", opened.errors.length === 0, opened.errors);

  console.log("A command's line opens its device and its automation");
  // Rule DASH-25.
  const commandLine = async () => {
    const o = await open("full");
    await settle();
    const line = [...o.root.querySelectorAll("tr.event td.what")].find((td) => text(td).startsWith("Command to light.porch"));
    return { o, line };
  };
  let { o, line } = await commandLine();
  const links = line ? [...line.querySelectorAll("a")] : [];
  check("The entity and the automation are links, the words unchanged", links.map((a) => text(a)).join() === "light.porch,automation.porch_lights"
    && text(line).startsWith("Command to light.porch from automation.porch_lights took 2.30 s"), text(line));
  links[0].click();
  await settle();
  await settle();
  await settle();
  const devsNow = o.root.querySelector(".devs");
  check("The entity opens Devices, found by its device's name", devsNow && devsNow.querySelector(".find input").value === "Porch light",
    devsNow && devsNow.querySelector(".find input").value);
  const rowsNow = devsNow ? [...devsNow.querySelectorAll("tr.run")] : [];
  check("Only that device, opened", rowsNow.length === 1 && text(rowsNow[0]).includes("Porch light")
    && text(rowsNow[0].querySelector("button.opener")).startsWith("\u25be"), rowsNow.map((r) => text(r).slice(0, 40)));
  ({ o, line } = await commandLine());
  [...line.querySelectorAll("a")][1].click();
  await settle();
  await settle();
  const autosNow = o.root.querySelector(".autos");
  check("The automation opens Automations, found by its entity ID", autosNow && autosNow.querySelector(".find input").value === "automation.porch_lights"
    && [...autosNow.querySelectorAll("table")[0].querySelectorAll("tbody tr")].map((r) => text(r.children[0])).join() === "Porch lights");
  check("Nothing raised", o.errors.length === 0, o.errors);

  finish();
})();
