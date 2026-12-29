// Copyright (C) 2026 James Lander, The Thinking Home
// Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
// Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
//   Repository: https://github.com/TheThinkingHome/latency_sentinel
// File: tools/panel_checks/check_announcements.js, Version: 1.5.1 (2026-12-29)
// Panel checks: the Alerts view (rules NOTE-02, NOTE-03, NOTE-04, NOTE-06, NOTE-07): every kind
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
  check("Yesterday's counts beside each, out of the times judged", /^1 of \d[\d,]* as events0 of \d[\d,]* spoken$/.test(text(stalled.children[3])), text(stalled.children[3]));
  const failing = rows.find((r) => text(r.children[0]).startsWith("Slow Updates"));
  check("Slow Updates: what makes one slow", text(failing.children[0]).includes("takes longer than the time between its updates"), text(failing.children[0]));
  check("A kind with no threshold counts in the same words, with no total", /^\d+ as events\d+ spoken$/.test(text(rows[rows.length - 1].children[3])), text(rows[rows.length - 1].children[3]));
  check("A kind with no threshold says when", text(failing.children[1]).includes("when it starts and ends") && !failing.querySelector('input[type="number"]'));
  // Back to the usual pace is an event, never said aloud (rule NOTE-08).
  check("Its voice says only when it starts", text(failing.children[2]).includes("when it starts") && !text(failing.children[2]).includes("ends"), text(failing.children[2]));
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

  // What a speaker speaks with, and how often a kind may be spoken (rule
  // NOTE-06).
  const engine = view.querySelector('.top select[aria-label="Speak with"]');
  check("Speak With lists the engines by name, the first chosen to begin with",
    engine && [...engine.options].map((o) => o.textContent).join("|") === "Cloud speech|Piper" && engine.value === "tts.cloud_say",
    engine && [...engine.options].map((o) => o.textContent));
  const every = view.querySelector('.top input[aria-label="Speak each kind at most once every, in minutes"]');
  check("No limit on speaking to begin with", every && every.value === "0" && text(every.parentElement).includes("Speak each kind at most once every"));
  const savesBefore = opened.saves.length;
  engine.value = "tts.piper";
  engine.dispatchEvent(new opened.window.Event("change"));
  every.value = "10";
  every.dispatchEvent(new opened.window.Event("change"));
  await wait(700);
  const spoken = opened.saves[opened.saves.length - 1];
  check("Both kept as chosen", opened.saves.length === savesBefore + 1 && spoken.speak_with === "tts.piper" && spoken.speak_every_minutes === 10, spoken);
  every.value = "-1";
  every.dispatchEvent(new opened.window.Event("change"));
  await wait(700);
  check("Minutes below 0 are put back, not kept", every.value === "10" && opened.saves.length === savesBefore + 1, every.value);
  check("Delayed says how it is judged", text(rowOf("Automations & Scripts Delayed").querySelector(".what")) === "Latency caused when an automation or script takes longer than its usual time.");

  // Send Test Alert (rule NOTE-07).
  const testButton = view.querySelector(".top button.testalert");
  check("A Send Test Alert button under Speak On", testButton && text(testButton) === "Send Test Alert");
  testButton.click();
  await settle();
  await wait(50);
  check("With no speaker ticked, it says so", text(view.querySelector(".testresult")) === "Test event sent. No speaker is ticked under Speak On."
    && opened.tests.length === 1, text(view.querySelector(".testresult")));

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

  // Each one's own alert floor (rule NOTE-04): a percentage for the
  // learned kinds, 0 % to begin with, and the row says yesterday's range.
  const percents = [...dsRow.querySelectorAll('input[type="number"]')];
  check("A learned kind takes a percentage of each alert floor, 0 to begin with",
    percents.length === 2 && percents.every((i) => i.value === "0" && i.classList.contains("percent"))
    && text(dsRow.children[1]).endsWith("alert floor%"), [percents.map((i) => i.value), text(dsRow.children[1])]);
  check("With no normal yet, the row says what it waits for",
    text(dsRow.querySelector(".normal")) === "No alert floor yet: each needs 10 times in a day, or in seven days, before it can alert.Be conservative. 0% already filters out normal latency.",
    text(dsRow.querySelector(".normal")));
  check("A kind judged in seconds has no such line", !rowOf("Command Latency").querySelector(".normal"));
  const learned = await open("full", { route: at("/alerts"), change: {
    announcements: (reply) => {
      reply.device_sentinel = { ready: true, version: "0.31.9" };
      reply.counts.device_latency = { event: 2, voice: 2, of: 194, range: [0.06, 2.31], with_normal: 40, stood_out: [
        { key: "light.sink", name: "Sink light", seconds: 9.43, alert_floor: 0.55 },
        { key: "light.sink", name: "Sink light", seconds: 3.85, alert_floor: 0.55 }] };
      reply.counts.automations_delayed = { event: 0, voice: 0, range: [0.001, 26], with_normal: 59, stood_out: [] };
      reply.counts.combined_latency = { event: 1, voice: 1, range: [0.0002, 2.31], with_normal: 40, stood_out: [
        { key: "light.sink", name: "Sink light", seconds: 9.43, alert_floor: 0.55 }] };
      return reply;
    } } });
  await settle();
  const lView = learned.root.querySelector(".pane .announce");
  const lRow = (title) => [...lView.querySelectorAll("tbody tr")].find((tr) => text(tr.children[0]).startsWith(title));
  check("James's words for the range and the floors",
    text(lRow("Device Latency").querySelector(".normal")) === "Yesterday your devices took 0.06 to 2.31 seconds. Each device is assigned its own alert floor based on its individual statistics.Be conservative. 0% already filters out normal latency.",
    text(lRow("Device Latency").querySelector(".normal")));
  check("No stray words in a count", [...lView.querySelectorAll("td.count")].every((td) => !/null|undefined/.test(text(td))),
    [...lView.querySelectorAll("td.count")].map((td) => text(td)));
  check("Automations in their own words, a quick one in thousandths",
    text(lRow("Automations & Scripts Delayed").querySelector(".normal")).startsWith("Yesterday your automations and scripts took 0.001 to 26.0 seconds. Each automation and script is assigned its own alert floor based on its individual statistics."),
    text(lRow("Automations & Scripts Delayed").querySelector(".normal")));
  check("A range under a thousandth says so", text(lRow("Combined Latency").querySelector(".normal")).startsWith("Yesterday your devices took under 0.001 to 2.31 seconds."),
    text(lRow("Combined Latency").querySelector(".normal")));
  const opener = lRow("Device Latency").querySelector("td.count button.linkish");
  check("What stood out opens from the count", opener && text(opener) === "2 of 194 as events" && opener.getAttribute("aria-expanded") === "false"
    && !lRow("Device Latency").querySelector("ul.stoodout"), text(lRow("Device Latency").children[3]));
  opener.click();
  await settle();
  const listed = [...lRow("Device Latency").querySelectorAll("ul.stoodout li")].map((li) => text(li));
  check("A learned kind's count is out of the times judged", text(lRow("Device Latency").querySelector("td.count button")) === "2 of 194 as events",
    text(lRow("Device Latency").querySelector("td.count button")));
  check("Listed by name, with its time and alert floor", listed.join("|") === "Sink light: 9.43 s, alert floor 0.55 s|Sink light: 3.85 s, alert floor 0.55 s", listed);
  const lPercent = lRow("Device Latency").querySelector('input[type="number"]');
  lPercent.value = "-10";
  lPercent.dispatchEvent(new learned.window.Event("change"));
  await wait(700);
  await settle();
  const lKept = learned.saves[0] && learned.saves[0].kinds.device_latency;
  check("A percentage below zero is kept as asked", lKept && lKept.event_percent === -10 && lKept.event_over === null, lKept);
  lPercent.value = "";
  lPercent.dispatchEvent(new learned.window.Event("change"));
  await wait(700);
  check("An empty box is put back, not kept", lPercent.value === "-10" && learned.saves.length === 1, [lPercent.value, learned.saves.length]);

  // Alert floors, but nothing timed yesterday (rule NOTE-04).
  const idle = await open("full", { route: at("/alerts"), change: { announcements: (reply) => {
    reply.device_sentinel = { ready: true, version: "0.31.9" };
    reply.counts.device_latency = { event: 0, voice: 0, of: 0, range: null, with_normal: 3, stood_out: [] };
    return reply;
  } } });
  await settle();
  const idleRow = [...idle.root.querySelectorAll(".pane .announce tbody tr")].find((tr) => text(tr.children[0]).startsWith("Device Latency"));
  check("Alert floors with nothing timed yesterday say so", text(idleRow.querySelector(".normal")).startsWith("Nothing was timed yesterday. Each device is assigned"),
    text(idleRow.querySelector(".normal")));

  // A test with speakers: what was chosen is kept first, then each
  // speaker's result shown, in the bar too.
  const tested = await open("full", { route: at("/alerts"), change: { announcementsTest: () => ({ engine: "tts.piper", speakers: [
    { entity_id: "assist_satellite.hall_voice", name: "Hall voice", spoke: true, why: null },
    { entity_id: "media_player.kitchen_speaker", name: "Kitchen speaker", spoke: false, why: "no answer in 30 seconds" }] }) } });
  await settle();
  const tView = tested.root.querySelector(".pane .announce");
  const hall = tView.querySelector('.top label.voice input');
  hall.checked = true;
  hall.dispatchEvent(new tested.window.Event("change"));
  tView.querySelector(".top button.testalert").click();
  await settle();
  await wait(50);
  check("A change waiting to be kept is kept before the test", tested.saves.length === 1 && tested.tests.length === 1, [tested.saves.length, tested.tests.length]);
  const said = "Test sent: Hall voice spoke, Kitchen speaker could not speak (no answer in 30 seconds).";
  check("Each speaker's result, by name", text(tView.querySelector(".testresult")) === said, text(tView.querySelector(".testresult")));
  check("And in the bar", text(tested.root.querySelector(".toolbar .note")) === said, text(tested.root.querySelector(".toolbar .note")));
  check("The button is ready again", !tView.querySelector(".top button.testalert").disabled);
  finish();
})();
