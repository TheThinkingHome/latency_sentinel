// Copyright (C) 2026 James Lander, The Thinking Home
// Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
// Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
//   Repository: https://github.com/TheThinkingHome/latency_sentinel
// File: tools/panel_checks/check_lines.js, Version: 0.1.5 (2026-12-27)
// Panel checks: a coloured line that took time shows its length and opens
// on Details, one that tells of a moment does neither (rule DASH-28).
// Run with: LC_ALL=en_US.UTF-8 node check_lines.js [path/to/panel.js]
const { check, open, text, rows, settle, finish, payloads } = require("./panel_harness");

const at = (path) => ({ prefix: "/latency-sentinel", path });
const lineRow = (root, words) => rows(root).find((row) => row.classList.contains("event") && text(row.children[2]).startsWith(words));
const facts = (root) => Object.fromEntries([...root.querySelectorAll(".details table.kv tr")].map((tr) => [text(tr.children[0]), text(tr.children[1])]));

// A line opened from the list, as a person does.
const openLine = async (event, change) => {
  const opened = await open("full", { change });
  rows(opened.root).map((row) => row.querySelector("td.time a"))
    .find((a) => a && a.getAttribute("href").includes(`line=${encodeURIComponent(event.at)}&kind=${event.kind}`)).click();
  await settle();
  return opened;
};

(async () => {
  console.log("The list");
  let opened = await open("full");
  let { root } = opened;
  const events = payloads.full.periods.today.events;
  const shown = rows(root).filter((row) => row.classList.contains("event") && !row.querySelector("td.g-workers"));
  const lasting = shown.filter((row) => text(row.children[1]) !== "");
  check("Each line that took time has its length", lasting.length === events.filter((e) => e.seconds !== undefined).length && lasting.length >= 8, lasting.length);
  check("Its time opens it, and no other line's does", shown.every((row) => (row.querySelector("td.time a") !== null) === (text(row.children[1]) !== "")));
  check("A start, from stopping to started", text(lineRow(root, "Home Assistant started").children[1]) === "33.2 s", text(lineRow(root, "Home Assistant started")));
  check("History behind, for how long", text(lineRow(root, "History").children[1]) === "1 min 10 s", text(lineRow(root, "History")));
  check("An hour or more in hours", text(rows(root).find((row) => text(row).includes("after 144 failures")).children[1]) === "23 h 50 min");
  check("A moment has neither", ["Home Assistant stopping", "Backup started", "Zigbee2MQTT bridge down"].every((words) => {
    const row = lineRow(root, words);
    return row && text(row.children[1]) === "" && row.querySelector("td.time a") === null;
  }));
  check("No length coloured as a stall's", lasting.every((row) => row.children[1].className.trim() === "num"));
  const busy = rows(root).find((row) => row.querySelector("td.what.g-workers"));
  check("A wait for the workers the same", text(busy.children[1]) === "0.80 s" && busy.querySelector("td.time a").getAttribute("href").includes("/details?stall="));

  console.log("A start in full");
  const link = lineRow(root, "Home Assistant started").querySelector("td.time a");
  const started = events.find((e) => e.kind === "home_assistant_started");
  check("Its own address", link.getAttribute("href") === `/latency-sentinel/details?line=${encodeURIComponent(started.at)}&kind=home_assistant_started`, link.getAttribute("href"));
  link.click();
  await settle();
  check("Read when it is opened", opened.asked.filter((asked) => asked.startsWith("line:")).join() === `line:${started.at}|home_assistant_started`, opened.asked);
  check("Titled with when", text(root.querySelector(".details h2")).startsWith("Home Assistant Started at "), text(root.querySelector(".details h2")));
  check("Its length and from when", facts(root).Length === "33.2 s" && facts(root).From.includes(" to "), JSON.stringify(facts(root)));
  const bars = [...root.querySelectorAll(".details table.linebars tr")];
  check("Every integration slow to set up, slowest first", bars.map((tr) => text(tr.children[2])).join() === "19.6 s,7.1 s,6.6 s,2.5 s,1.1 s", bars.map((tr) => text(tr)).join("; "));
  check("Each a bar against the slowest", bars[0].querySelector(".linebar").style.width === "100%" && parseFloat(bars[4].querySelector(".linebar").style.width) < 6);
  check("Said that they do not add up", [...root.querySelectorAll(".details .note")].some((p) => text(p).includes("at the same time")));
  check("The stalls during it", [...root.querySelectorAll(".details h3")].some((h) => text(h) === "Stalls During It"));

  console.log("Each kind in full");
  for (const event of events.filter((e) => e.opens)) {
    ({ root } = await openLine(event));
    const said = facts(root);
    check(`${event.kind}: its words, length and labels`, said["What Happened"] === event.words && Boolean(said.Length)
      && !text(root.querySelector(".details")).match(/undefined|NaN|null|\[object/), JSON.stringify(said));
  }

  console.log("A stall inside one");
  const slow = events.find((e) => e.opens && payloads.full.lines[`${e.at}|${e.kind}`].stalls.length);
  ({ root } = await openLine(slow));
  const inside = root.querySelector(".details table.stalls tbody tr");
  check("Listed with its length and cause", inside && /^[\d.]+ s$/.test(text(inside.children[1])) && text(inside.children[2]) !== "", inside && text(inside));
  inside.querySelector("a").click();
  await settle();
  check("Its time opens the stall", text(root.querySelector(".details h2")).startsWith("Stall at "), text(root.querySelector(".details h2")));

  console.log("No longer kept");
  ({ root } = await openLine(slow, { line: () => { throw Object.assign(new Error("not kept"), { code: "not_found" }); } }));
  check("Said", text(root.querySelector(".details .muted")) === "That line is no longer kept.", text(root.querySelector(".details")));
  ({ root } = await open("full", { route: at("/details") }));
  await settle();
  check("Asked for nothing: the longest stall, as before", text(root.querySelector(".details h2")).startsWith("Stall at "));

  finish();
})();
