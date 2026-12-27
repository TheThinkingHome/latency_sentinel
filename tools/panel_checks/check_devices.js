// File: tools/panel_checks/check_devices.js, Version: 0.1.4 (2026-12-27)
// Panel checks: Devices (rules DASH-20, LOOP-19). Every command to a
// device, with Device Sentinel's answer where it sent one, by integration
// and by device, read each time the view opens; a device Device Sentinel
// does not time listed as Not timed; a device opening to its commands,
// newest first, who sent each by name and the action, each a bar in Home
// Assistant's part, a stall's hold and the device's time, with its usual
// time marked; an answer more than 5 s after the command marked as
// perhaps a press on the switch; sorting; and Device Sentinel missing or
// too old said, with a link to it.
// Run with: node check_devices.js [path/to/panel.js]
const { check, open, text, choose, settle, finish, payloads } = require("./panel_harness");

const AT = { prefix: "/latency-sentinel", path: "/devices" };
const box = (root) => root.querySelector(".devs");
const tables = (root) => [...box(root).children].filter((node) => node.classList.contains("wide")).map((node) => node.querySelector("table"));
const deviceRows = (root) => (tables(root)[1] ? [...tables(root)[1].querySelectorAll("tbody > tr.run")] : []);
const deviceName = (row) => text(row.querySelector("button.opener")).replace(/^[▸▾] /, "");
const selected = (root) => [...root.querySelectorAll(".tab")].filter((tab) => tab.getAttribute("aria-selected") === "true").map((tab) => text(tab));

(async () => {
  const today = payloads.full.devices.today;

  console.log("Read when it opens");
  let opened = await open("full");
  check("Not read on another view", !opened.asked.some((a) => a.startsWith("devices:")), opened.asked);
  opened = await open("full", { route: AT });
  let { root } = opened;
  check("The Devices view at its address", selected(root).join() === "Devices" && text(box(root).querySelector("h2")) === "Devices");
  check("Read once for today", opened.asked.filter((a) => a === "devices:today").length === 1, opened.asked);
  [...root.querySelectorAll(".tab")][0].click();
  await settle();
  [...root.querySelectorAll(".tab")].find((tab) => text(tab) === "Devices").click();
  await settle();
  check("Opened again: read again, never an older read", opened.asked.filter((a) => a === "devices:today").length === 2, opened.asked);
  check("No device's answers read until one is opened", !opened.asked.some((a) => a.startsWith("device_answers:")));

  console.log("By integration");
  const totals = [...tables(root)[0].querySelectorAll("tbody tr")];
  check("Headed for the totals", [...tables(root)[0].querySelectorAll("th")].map(text).join("|")
    === "Integration|Commands|Home Assistant|Answers|Typical|No Answer|Failed|Held Under 0.5 s|Held 0.5 to 1 s|Held 1 s or More");
  check("A row for each integration, most commands first", totals.length === today.totals.length && totals.length === 3
    && totals.every((row, i) => text(row.children[0]) === today.totals[i].name), totals.map((r) => text(r.children[0])));
  check("Its commands, Home Assistant's part, answers and typical time", text(totals[0].children[1]) === "7"
    && text(totals[0].children[2]) === "0.03 s" && text(totals[0].children[3]) === String(today.totals[0].answers)
    && text(totals[0].children[4]) === "0.41 s", text(totals[0]));
  const plugTotal = totals.find((row) => text(row.children[0]) === "MQTT");
  check("None in place of a zero", text(plugTotal.children[5]) === "None" && text(plugTotal.children[6]) === "None");
  const fanTotal = totals.find((row) => text(row.children[0]) === "ESPHome");
  check("An integration Device Sentinel does not time: its commands, and Not timed", text(fanTotal.children[1]) === "2"
    && text(fanTotal.children[3]) === "None" && text(fanTotal.children[4]) === "Not timed", fanTotal && text(fanTotal));
  check("A hold of half a second to a second in yellow", totals[0].children[8].classList.contains("mid"));
  check("No whole-day note on one day", !text(box(root)).includes("cover whole days"));
  check("No Device Sentinel note when it is ready", !text(box(root)).includes("Get Device Sentinel"));

  console.log("Each device");
  check("Headed for each device", [...tables(root)[1].querySelectorAll("thead th")].map(text).join("|")
    === "Device|Commands|Typical ↓|Longest|Home Assistant|Held by a Stall|No Answer|Failed",
  [...tables(root)[1].querySelectorAll("thead th")].map(text));
  let list = deviceRows(root);
  check("A row for each device that got a command, slowest first, those not timed last", list.length === 3
    && deviceName(list[0]) === "Porch light" && deviceName(list[1]) === "Kitchen plug" && deviceName(list[2]) === "Attic fan",
  list.map(deviceName));
  const fan = list[2].children;
  check("A device Device Sentinel does not time: Not timed, with Home Assistant's part and its failure",
    text(fan[1]) === "2" && text(fan[2]) === "Not timed" && text(fan[3]) === "Not timed" && text(fan[4]) === "0.03 s"
    && text(fan[6]) === "Not timed" && text(fan[7]) === "1", [...fan].map(text));
  const porch = list[0].children;
  check("By the name Home Assistant shows, with its integration", text(list[0].querySelector(".tag")) === "Zigbee Home Automation");
  check("A device set up in Home Assistant opens its page",
    list[0].querySelector("a.cause") !== null && list[0].querySelector("a.cause").getAttribute("href").startsWith("/config/devices/device/"));
  check("One known by its entity alone has no page", list[1].querySelector("a.cause") === null && deviceName(list[1]) === "Kitchen plug");
  check("Its commands, typical, longest and Home Assistant's part", text(porch[1]) === "7" && text(porch[2]) === "0.41 s"
    && text(porch[3]) === "8.20 s" && text(porch[4]) === "0.03 s", [...porch].map(text));
  check("Held by a stall, no answer and failed", text(porch[5]) === "2" && text(porch[6]) === "1" && text(porch[7]) === "1");

  console.log("Sorted");
  const heading = (words) => [...tables(root)[1].querySelectorAll("thead button.sort")].find((b) => text(b).startsWith(words));
  heading("Typical").click();
  await settle();
  list = deviceRows(root);
  check("Typical again: fastest first, Not timed first", deviceName(list[0]) === "Attic fan" && deviceName(list[1]) === "Kitchen plug"
    && text(heading("Typical")).endsWith("↑"), list.map(deviceName));
  heading("Device").click();
  await settle();
  list = deviceRows(root);
  check("Device: A to Z", deviceName(list[0]) === "Attic fan"
    && heading("Device").closest("th").getAttribute("aria-sort") === "ascending", list.map(deviceName));
  heading("Commands").click();
  await settle();
  check("Commands: most first", deviceName(deviceRows(root)[0]) === "Porch light");
  check("Sorting reads nothing again", opened.asked.filter((a) => a.startsWith("devices:")).length === 2);

  // What Device Sentinel says of a device now (rule LOOP-20).
  const said = list.find((row) => deviceName(row) === "Attic fan").querySelector(".tag.ds");
  check("Device Sentinel's word beside a device that stopped reporting", said && /^stopped reporting since /.test(text(said))
    && said.classList.contains("long"), said && text(said));
  check("Nothing beside a device it says nothing of", list.find((row) => deviceName(row) === "Kitchen plug").querySelector(".tag.ds") === null);

  console.log("A device's commands");
  opened = await open("full", { route: AT });
  ({ root } = opened);
  deviceRows(root)[0].querySelector("button.opener").click();
  await settle();
  const porchId = today.devices[0].device;
  check("Read when it is opened", opened.asked.includes(`device_answers:today|${porchId}`), opened.asked);
  const answers = [...box(root).querySelectorAll("table.answers tbody tr")];
  const kept = payloads.full.device_answers[`today|${porchId}`].answers;
  check("Each command, newest first", answers.length === kept.length && answers.length === 7
    && kept.every((a, i) => i === 0 || kept[i - 1].sent > a.sent), answers.length);
  const sender = (row) => text(row.children[1].firstChild);
  check("Who sent it, in words", sender(answers[0]) === "A person" && sender(answers[6]) === "Not known"
    && answers.some((row) => sender(row) === "Porch lights"), answers.map(sender));
  {
    // An integration that sent a command itself (rule LOOP-19).
    const sent = await open("full", { route: AT, change: { device_answers: (r) => {
      Object.assign(r.answers[0], { who: "hue", who_name: "Philips Hue", who_link: "/config/integrations/integration/hue" });
      Object.assign(r.answers[2], { who: "app", who_name: null, who_link: null });
      Object.assign(r.answers[1], { who: "generic_thermostat", who_name: "Generic Thermostat", who_link: null });
    } } });
    deviceRows(sent.root)[0].querySelector("button.opener").click();
    await settle();
    const [linked, plain, app] = [...box(sent.root).querySelectorAll("table.answers tbody tr")].map((row) => row.children[1]);
    check("An integration by its name, opening its page", text(linked.querySelector("a")) === "Philips Hue"
      && linked.querySelector("a").getAttribute("href") === "/config/integrations/integration/hue", linked.innerHTML);
    check("One with no page by its name alone", sender({ children: [null, plain] }) === "Generic Thermostat" && !plain.querySelector("a"), plain.innerHTML);
    check("One an app sent says so", sender({ children: [null, app] }) === "An app" && !app.querySelector("a"), app.innerHTML);
  }
  const byRun = answers.find((row) => row.children[1].querySelector("a"));
  check("An automation by its name, opening its traces", byRun && text(byRun.children[1].querySelector("a")) === "Porch lights"
    && byRun.children[1].querySelector("a").getAttribute("href").startsWith("/config/automation/trace/"), byRun && byRun.children[1].innerHTML);
  check("The action asked for", text(answers[0].children[1].querySelector(".tag")) === "light.turn_off");
  check("A command Device Sentinel did not time says so", text(answers[0].querySelector(".answerwords")).endsWith("not timed by Device Sentinel")
    && answers[0].querySelector(".answerbar .device") === null, text(answers[0]));
  check("A key to the bar", text(box(root).querySelector(".answerkey")) === "Home AssistantHeld by a stallThe deviceIts usual time");
  const held = answers.find((row) => text(row).includes("held by Philips Hue"));
  check("A stall's hold named, as its own part of the bar", held && held.querySelector(".answerbar .stall") !== null
    && text(held.querySelector(".answerwords")).startsWith("0.04 s in Home Assistant, 0.32 s held by Philips Hue, 0.52 s for the device, usually 0.31 s"),
  held && text(held));
  check("The three parts in order", held && [...held.querySelector(".answerbar").children].map((p) => p.className).join() === "home,stall,device,usual");
  check("The usual time marked", held && held.querySelector(".answerbar .usual").style.left !== "");
  check("The bar read aloud as its words", held && held.querySelector(".answerbar").getAttribute("aria-label") === text(held.querySelector(".answerwords")));
  const late = answers.find((row) => text(row).includes("8.20 s for the device"));
  check("Over 5 s: perhaps a press on the switch", late && text(late.querySelector(".answerwords .tag")) === "may include a press on the switch");
  check("No answer, with how long it was waited for", answers.some((row) => text(row).includes("no answer after 10.0 s")));
  check("Failed, in words", answers.some((row) => text(row).includes("the device reported it failed")));
  const before = answers.find((row) => text(row).includes("held by Philips Hue for"));
  check("Kept before where a stall held it was known: told in words, no part of its own",
    before && text(before.querySelector(".answerwords")).includes("held by Philips Hue for 0.21 s") && before.querySelector(".answerbar .stall") === null,
    before && text(before));
  check("The step of the run that sent it", answers.some((row) => text(row.children[1]).includes("at action/1 light.turn_on")));
  // An automation with no id names no step, and says how to give it one
  // (rule LOOP-19).
  const noId = await open("full", { route: AT, change: { device_answers: (reply) => {
    reply.answers[0] = { ...reply.answers[0], who: "automation.gate_clock", who_name: "Gate Clock", who_link: null, step: "no id" };
  } } });
  deviceRows(noId.root)[0].querySelector("button.opener").click();
  await settle();
  const noIdRow = box(noId.root).querySelector("table.answers tbody tr");
  check("No step, because the automation has no id, with how to give it one",
    text(noIdRow.children[1]).includes("Gate Clock") && text(noIdRow.querySelector(".tag.step")) === "no step, because the automation has no id. How to give an automation an id"
    && noIdRow.querySelector(".tag.step a").getAttribute("href").endsWith("/wiki/Late-Automations#an-automation-is-missing"), text(noIdRow.children[1]));
  deviceRows(root)[0].querySelector("button.opener").click();
  await settle();
  check("Closes again", box(root).querySelector("table.answers") === null);

  console.log("The period");
  opened = await open("full", { route: AT });
  ({ root } = opened);
  await choose(root, "One Day", "Last 24 Hours");
  check("The chip reads it again", opened.asked.includes("devices:last_24_hours"), opened.asked);
  check("Over the last 24 hours, the answers' whole days said", text(box(root)).includes("Device Sentinel's answers cover whole days"), text(box(root)));
  check("Still on this view", selected(root).join() === "Devices");

  console.log("Without Device Sentinel");
  ({ root } = await open("empty", { route: AT }));
  const note = box(root).querySelector(".note");
  check("Said, with the version needed", note && text(note).startsWith("Device Sentinel is not installed. Device Sentinel 0.31.6 or later"), note && text(note));
  check("Linked to Device Sentinel", note && note.querySelector("a").getAttribute("href") === "https://github.com/TheThinkingHome/device_sentinel"
    && note.querySelector("a").getAttribute("rel").includes("noopener"));
  check("Nothing sent: said", text(box(root)).includes("No device got a command today."), text(box(root)));
  ({ root } = await open("full", { route: AT, change: { devices: (r) => { r.device_sentinel = { ...r.device_sentinel, version: "0.31.2", ready: false }; } } }));
  check("Too old: its version said, and what is kept still shown", text(box(root).querySelector(".note")).startsWith("Device Sentinel 0.31.2 is installed.")
    && deviceRows(root).length === 3);

  console.log("Unreadable");
  ({ root } = await open("full", { route: AT, change: { devices: () => { throw new Error("broken"); } } }));
  check("Said, with what to do", text(box(root)).includes("The devices could not be read. Press Refresh to try again."));

  console.log("Printed");
  opened = await open("full", { route: AT });
  opened.root.querySelector(".toolbar button.print").click();
  await settle();
  const printed = opened.window.document.querySelector("iframe").contentDocument;
  check("Titled with the view", printed.title === "Latency Sentinel: Devices" && printed.querySelector(".devs table") !== null);
  check("Nothing raised", opened.errors.length === 0, opened.errors);

  finish();
})();
