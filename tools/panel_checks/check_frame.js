// File: tools/panel_checks/check_frame.js, Version: 0.1.5 (2026-12-27)
// Panel checks: the frame Device Sentinel's users know. The bar with
// print and the ⋮ menu whose Settings opens the Settings page, the
// release at the foot, a view for each tab at its own address (rule
// DASH-12); Refresh lit as "Refresh: new data" when the server has kept
// something new (rule DASH-10); Monitoring turned off after a question
// and on at once, through its switch (rule DASH-11); event rows lined up
// under What Was Running; and the page kept, and heard again, when it is
// left and opened again.
// Run with: node check_frame.js [path/to/panel.js]
const { check, open, text, rows, stallRows, settle, finish, payloads } = require("./panel_harness");

const refresh = (root) => root.querySelector(".actions button.pill.refresh");
const monitor = (root) => [...root.querySelectorAll(".actions button.pill")].find((b) => text(b).includes("Monitoring"));
const tile = (root, label) => {
  const part = [...root.querySelectorAll(".part")].find((node) => text(node.querySelector(".label")) === label);
  return part ? part.querySelector(".state") : null;
};
const selected = (root) => [...root.querySelectorAll(".tab")].filter((tab) => tab.getAttribute("aria-selected") === "true").map((tab) => text(tab));

(async () => {
  console.log("The bar");
  let opened = await open("full");
  let { root, window } = opened;
  check("Titled Latency Sentinel", text(root.querySelector(".toolbar")).startsWith("Latency Sentinel"));
  check("A print button", root.querySelector(".toolbar button.print") !== null);
  const dots = root.querySelector(".toolbar button.dots");
  const menu = root.querySelector(".more .menu");
  check("A ⋮ button, its menu shut", dots !== null && menu.hidden && dots.getAttribute("aria-expanded") === "false");
  dots.click();
  await settle();
  check("Pressed: Settings shows", !menu.hidden && text(menu) === "Settings" && dots.getAttribute("aria-expanded") === "true");
  window.document.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
  await settle();
  check("Escape shuts it", menu.hidden);
  dots.click();
  await settle();
  window.document.body.click();
  await settle();
  check("A press elsewhere shuts it", menu.hidden);
  dots.click();
  await settle();
  menu.querySelector("button").click();
  await settle();
  check("Settings opens the Settings page (rule DASH-22)", opened.navigated.at(-1) === "/latency-sentinel/settings", opened.navigated);
  check("And shuts the menu", menu.hidden);

  console.log("The head");
  ({ root } = await open("full"));
  check("Monitoring on", text(tile(root, "Monitoring")) === "on");
  check("Automation timing full", text(tile(root, "Automation Timing")) === "full");
  check("As of, the hour and minute and the date in words", /^As of \d{1,2}:\d{2}\s?[AP]M, [A-Z][a-z]+ \d{1,2}, \d{4}$/.test(text(root.querySelector(".asof"))), text(root.querySelector(".asof")));
  check("The period chip first in the view", root.querySelector(".pane > .chips.period:first-child .chip-box button.chip") !== null
    && root.querySelector(".actions .chip-box") === null);
  ({ root } = await open("paused"));
  check("Paused timing said", text(tile(root, "Automation Timing")) === "paused");
  ({ root } = await open("off"));
  check("Monitoring off", text(tile(root, "Monitoring")) === "off" && text(tile(root, "Automation Timing")) === "off");

  console.log("The foot");
  ({ root } = await open("full"));
  let release = root.querySelector(".release a");
  check("The release, linked to its notes", release !== null && text(release) === `Latency Sentinel ${payloads.full.status.version}`
    && release.href === `https://github.com/TheThinkingHome/latency_sentinel/releases/tag/${payloads.full.status.version}` && release.rel.includes("noopener"));
  ({ root } = await open("full", { change: { status: (reply) => { reply.release = { words: "Latency Sentinel 0.0.5-dev", url: null }; } } }));
  check("No release tag: words, no link", text(root.querySelector(".release")) === "Latency Sentinel 0.0.5-dev" && root.querySelector(".release a") === null);
  ({ root } = await open("full", { change: { status: (reply) => { reply.release.url = "https://example.com/x"; } } }));
  check("A link elsewhere is not drawn", root.querySelector(".release a") === null && text(root.querySelector(".release")) === `Latency Sentinel ${payloads.full.status.version}`);

  console.log("Refresh");
  opened = await open("full");
  ({ root } = opened);
  check("Nothing new: Refresh", text(refresh(root)) === "Refresh" && !refresh(root).classList.contains("new"));
  opened.subscriptions[0].callback({ marker: 100 });
  await settle();
  check("The same marker: still Refresh", text(refresh(root)) === "Refresh");
  const listed = stallRows(root).length;
  opened.subscriptions[0].callback({ marker: 103 });
  await settle();
  check("Something kept: Refresh: new data", text(refresh(root)) === "Refresh: new data" && refresh(root).classList.contains("new"));
  check("The list waits for Refresh", stallRows(root).length === listed);
  opened.subscriptions[0].callback({ marker: 103, panel: undefined });
  opened.subscriptions[0].callback({});
  await settle();
  check("A message with no marker changes nothing", text(refresh(root)) === "Refresh: new data");
  // The server says 100 again; the page has now read everything up to it,
  // and 103 is still to read.
  refresh(root).click();
  await settle();
  check("Pressed, still behind: lit", text(refresh(root)) === "Refresh: new data");
  opened = await open("full", { marker: 100 });
  ({ root } = opened);
  opened.subscriptions[0].callback({ marker: 101 });
  await settle();
  opened.panel._latestMarker = 100;
  refresh(root).click();
  await settle();
  check("Pressed, caught up: Refresh", text(refresh(root)) === "Refresh" && !refresh(root).classList.contains("new"));
  check("Ready again once read", !refresh(root).disabled);

  console.log("Live");
  opened = await open("full", { marker: 100 });
  ({ root } = opened);
  const periodReads = () => opened.asked.filter((type) => type === "latency_sentinel/period").length;
  check("Refresh says a double press keeps the page live", refresh(root).title === "Press twice to keep this page live.");
  check("Off at the start", text(refresh(root)) === "Refresh" && !refresh(root).classList.contains("live"));
  let readBefore = periodReads();
  refresh(root).click();
  refresh(root).click();
  await settle();
  check("A double press: Live, read once", text(refresh(root)) === "Live" && refresh(root).classList.contains("live")
    && periodReads() === readBefore + 1, `${text(refresh(root))} ${periodReads() - readBefore}`);
  check("Live says how to stop", refresh(root).title === "Live: this page reads new figures as they come. Press to stop.");
  readBefore = periodReads();
  opened.panel._liveReadAt = 0;
  opened.subscriptions[0].callback({ marker: 101 });
  await settle();
  await new Promise((resolve) => setTimeout(resolve, 20));
  await settle();
  check("Something kept: read again by itself, still Live", periodReads() === readBefore + 1 && text(refresh(root)) === "Live",
    `${periodReads() - readBefore} ${text(refresh(root))}`);
  readBefore = periodReads();
  opened.subscriptions[0].callback({ marker: 102 });
  await settle();
  check("Within 5 seconds: waits, no second read", periodReads() === readBefore);
  refresh(root).click();
  await settle();
  check("One press while live: off", text(refresh(root)) === "Refresh: new data" && !refresh(root).classList.contains("live"));
  await new Promise((resolve) => setTimeout(resolve, 20));
  check("Off: the waiting read is dropped", periodReads() === readBefore && opened.panel._liveTimer === null);
  opened.panel._lastPress = 0;
  refresh(root).click();
  refresh(root).click();
  await settle();
  opened.panel._goDay(Object.keys(payloads.full.periods).filter((key) => key.startsWith("day:"))[1].slice(4));
  await settle();
  check("A past day: live goes off", !opened.panel._live && text(refresh(root)) !== "Live");
  refresh(root).click();
  refresh(root).click();
  await settle();
  check("A past day never goes live", !opened.panel._live && refresh(root).title === "Press to read the figures again.");

  console.log("Monitoring");
  opened = await open("off");
  ({ root } = opened);
  check("Off: Turn On Monitoring", text(monitor(root)) === "Turn On Monitoring");
  check("Off: the line says what to press", text(root.querySelector(".notice.warn:not([hidden])")) === "Monitoring is off. Press Turn On Monitoring to record stalls.");
  monitor(root).click();
  await settle();
  check("Turned on at once, through its switch", opened.services.length === 1 && opened.services[0].domain === "switch"
    && opened.services[0].service === "turn_on" && opened.services[0].data.entity_id === "switch.latency_sentinel_monitoring", opened.services);
  opened = await open("full");
  ({ root } = opened);
  check("On: Turn Off Monitoring", text(monitor(root)) === "Turn Off Monitoring");
  monitor(root).click();
  await settle();
  const confirm = root.querySelector(".confirm");
  check("Off asks first", !confirm.hidden && text(confirm).startsWith("Turn off monitoring? No stalls are recorded while it is off.") && opened.services.length === 0);
  [...confirm.querySelectorAll("button")].find((b) => text(b) === "Cancel").click();
  await settle();
  check("Cancel: nothing changed", confirm.hidden && opened.services.length === 0);
  monitor(root).click();
  await settle();
  [...confirm.querySelectorAll("button")].find((b) => text(b) === "Turn Off").click();
  await settle();
  check("Turn Off: through its switch", opened.services.length === 1 && opened.services[0].service === "turn_off" && confirm.hidden, opened.services);
  opened = await open("off", { refuse: Object.assign(new Error("Unauthorized"), { code: "unauthorized" }) });
  ({ root } = opened);
  monitor(root).click();
  await settle();
  check("Refused: the reason beside the button, and the button back", text(root.querySelector(".actions .refused")).startsWith("Not changed: Unauthorized") && !monitor(root).disabled
    && text(root.querySelector(".toolbar .note")) === "");
  ({ root } = await open("full", { change: { status: (reply) => { reply.monitoring_entity = null; } } }));
  check("No switch: no button", monitor(root).hidden);

  console.log("Tabs");
  opened = await open("full");
  ({ root } = opened);
  check("Seven views, Stalls first", [...root.querySelectorAll(".tab")].map((tab) => text(tab)).join("|") === "Stalls|Causes|When|Automations|Devices|Details|Alerts");
  check("Stalls at the bare address", selected(root).join() === "Stalls" && root.querySelector(".pane .list") !== null);
  [...root.querySelectorAll(".tab")][1].click();
  await settle();
  check("A tab goes to its address", opened.navigated.at(-1) === "/latency-sentinel/causes", opened.navigated);
  check("And shows its view", selected(root).join() === "Causes" && root.querySelector(".pane .causes") !== null && root.querySelector(".pane .list") === null);
  check("Its period chip in the same place", root.querySelector(".pane > .chips.period:first-child .chip-box button.chip") !== null);
  ({ root } = await open("full", { route: { prefix: "/latency-sentinel", path: "/causes" } }));
  check("Opened at a view's address: that view", selected(root).join() === "Causes" && root.querySelectorAll(".pane .causes tbody tr").length > 0);
  ({ root } = await open("full", { route: { prefix: "/latency-sentinel", path: "/no-such-view" } }));
  check("An unknown address: Stalls", selected(root).join() === "Stalls");

  console.log("Event rows");
  ({ root } = await open("full"));
  const events = rows(root).filter((row) => row.classList.contains("event"));
  check("Each event in three cells, as a stall", events.length > 0 && events.every((row) => row.children.length === 3) && stallRows(root).every((row) => row.children.length === 3));
  check("Its words under What Was Running", events.every((row) => row.children[2].classList.contains("what")));

  console.log("Print");
  opened = await open("full");
  ({ root, window } = opened);
  root.querySelector(".toolbar button.print").click();
  await settle();
  const frame = window.document.querySelector("iframe");
  const printed = frame && frame.contentDocument;
  check("Printed from a frame off the screen", frame !== null && frame.style.left === "-10000px");
  check("Titled with the view", printed && printed.title === "Latency Sentinel: Today's Stalls" && text(printed.querySelector(".printhead h1")) === "Latency Sentinel: Today's Stalls");
  check("With when it was read and printed", /^Data as of .+\. Printed .+\.$/.test(text(printed.querySelector(".printhead p"))));
  check("Only the view", printed.querySelector(".list table") !== null && printed.querySelector(".toolbar") === null && printed.querySelector(".head") === null);
  check("The tab keeps its title", window.document.title === "");
  check("Nothing raised printing", opened.errors.length === 0, opened.errors);

  console.log("Leaving and coming back");
  opened = await open("full");
  ({ root } = opened);
  const before = stallRows(root).length;
  opened.panel.remove();
  await settle();
  check("Left: no longer heard", opened.subscriptions[0].ended);
  opened.window.document.body.append(opened.panel);
  await settle();
  check("Back: what was on screen stays", stallRows(opened.panel.shadowRoot).length === before && opened.panel.shadowRoot.querySelectorAll("style").length === 1);
  check("Back: heard again", opened.subscriptions.length === 2 && !opened.subscriptions[1].ended);
  const reads = opened.periods.length;
  opened.panel.hass = { ...opened.panel._hass, locale: { language: "en", time_format: "24" } };
  await settle();
  check("Time choices changed: read again", opened.periods.length === reads + 1);
  opened.panel.hass = { ...opened.panel._hass };
  await settle();
  check("The same choices: not read again", opened.periods.length === reads + 1);

  finish();
})();
