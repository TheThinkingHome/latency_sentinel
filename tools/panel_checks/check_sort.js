// File: tools/panel_checks/check_sort.js, Version: 0.0.6 (2026-12-10)
// Panel checks: sorting today's list by "Ended" or "Length", and what
// happened in Home Assistant shown between the stalls by time, left out
// by length (rule DASH-06).
// Run with: node check_sort.js [path/to/panel.js]
const { check, open, text, rows, stallRows, settle, finish, payloads, periodOf } = require("./panel_harness");

const list = periodOf("full").list;
const seconds = (root) => stallRows(root).map((row) => text(row.children[1]));
const heading = (root, words) => [...root.querySelectorAll("button.sort")].find((button) => text(button).startsWith(words));
const kinds = (root) => rows(root).map((row) => (row.classList.contains("event") ? "event" : "stall"));

(async () => {
  console.log("By time");
  let { root } = await open("full");
  check("Newest first at the start", heading(root, "Ended").classList.contains("on") && text(heading(root, "Ended")).endsWith("↓"));
  check("Its column marked as sorted", heading(root, "Ended").parentElement.getAttribute("aria-sort") === "descending");
  // The happenings, and the waits for the workers drawn as lines (rule
  // LOOP-13), go between the stalls.
  check("Events between the stalls", kinds(root).filter((kind) => kind === "event").length
    === periodOf("full").events.length + periodOf("full").list.filter((s) => s.workers).length, kinds(root));
  const words = rows(root).filter((row) => row.classList.contains("event")).map((row) => text(row.querySelector("td.what")));
  check("Events in plain words", words.includes("Automation reloaded") && words.includes("Home Assistant updated, 2026.11.3 to 2026.12.0"), words);
  const stamps = rows(root).map((row) => row.children[0].textContent);
  check("Every row has its time", stamps.every((stamp) => /\d{1,2}:\d{2}:\d{2}/.test(stamp)), stamps);
  const order = rows(root).map((row) => text(row.children[1]) || text(row.children[2]));
  const reload = order.indexOf("Automation reloaded");
  const update = order.findIndex((entry) => entry.startsWith("Home Assistant updated"));
  check("A newer event above an older one", reload < update, order);
  heading(root, "Ended").click();
  await settle();
  check("Pressed again: oldest first", text(heading(root, "Ended")).endsWith("↑") && heading(root, "Ended").parentElement.getAttribute("aria-sort") === "ascending");
  const flipped = rows(root).map((row) => text(row.children[1]) || text(row.children[2]));
  check("The whole list turned round", flipped.indexOf("Automation reloaded") > flipped.findIndex((entry) => entry.startsWith("Home Assistant updated")), flipped);

  console.log("By length");
  heading(root, "Length").click();
  await settle();
  // A wait for the workers is not a stall: by length it is left out.
  const longest = [...list].filter((s) => !s.workers).map((s) => s.seconds).sort((a, b) => b - a);
  check("Longest first", seconds(root)[0] === "1.42 s" && seconds(root)[1] === "1.00 s", seconds(root));
  check("In order all the way", stallRows(root).length === longest.length
    && seconds(root).every((value, i, all) => i === 0 || parseFloat(all[i - 1]) >= parseFloat(value)), seconds(root));
  check("No events by length", kinds(root).every((kind) => kind === "stall"));
  check("Ended no longer marked", !heading(root, "Ended").classList.contains("on") && heading(root, "Ended").parentElement.getAttribute("aria-sort") === "none");
  heading(root, "Length").click();
  await settle();
  check("Pressed again: shortest first", parseFloat(seconds(root)[0]) <= parseFloat(seconds(root).at(-1)), seconds(root));
  heading(root, "Ended").click();
  await settle();
  check("Back to Ended: newest first", text(heading(root, "Ended")).endsWith("↓") && kinds(root).includes("event"));

  console.log("Sorting with a chip set");
  ({ root } = await open("full"));
  const { choose } = require("./panel_harness");
  await choose(root, "Any Length", "Longer Than 0.5 s");
  heading(root, "Length").click();
  await settle();
  check("Only the chosen, longest first", seconds(root).join("|") === "1.42 s|1.00 s|0.71 s|0.62 s|0.50 s", seconds(root));

  finish();
})();
