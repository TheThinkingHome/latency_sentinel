// File: tools/panel_checks/check_remembered.js, Version: 0.0.5 (2026-12-08)
// Panel checks: the chips and the sort are remembered in the browser, so
// the page opens the way it was left; a remembered choice that no longer
// exists is let go; a browser that refuses to store anything changes
// nothing else (rule DASH-06).
// Run with: node check_remembered.js [path/to/panel.js]
const { check, open, newWindow, text, stallRows, chip, choose, settle, finish, periodOf } = require("./panel_harness");

const KEY = "latency_sentinel.today";

(async () => {
  console.log("Remembered");
  const tab = newWindow();
  let { root } = await open("full", tab);
  await choose(root, "Any Length", "Longer Than 0.5 s");
  await choose(root, "Kind", "Integration");
  [...root.querySelectorAll("button.sort")].find((b) => text(b).startsWith("Length")).click();
  await settle();
  const kept = JSON.parse(tab.window.localStorage.getItem(KEY));
  check("Stored under one key", kept && kept.filters.longer === 0.5 && kept.filters.kind === "integration" && kept.sort.by === "seconds", kept);
  tab.window.document.body.replaceChildren();
  ({ root } = await open("full", tab));
  check("Opened again: Longer Than 0.5 s", chip(root, "Longer Than 0.5 s") !== undefined);
  check("Opened again: Integration", chip(root, "Integration") !== undefined);
  check("Opened again: by length", [...root.querySelectorAll("button.sort.on")].map((b) => text(b)).join() === "Length ↓");
  chip(root, "Clear").click();
  await settle();
  check("Clear is remembered too", JSON.parse(tab.window.localStorage.getItem(KEY)).filters.kind === "all");

  console.log("A remembered choice that no longer exists");
  const odd = newWindow();
  odd.window.localStorage.setItem(KEY, JSON.stringify({ filters: { longer: 0.2, kind: "retired_kind", cause: 7 }, sort: { by: "name", dir: "up" } }));
  ({ root } = await open("full", odd));
  check("Unknown length let go", chip(root, "Any Length") !== undefined);
  check("Unknown kind let go", chip(root, "Kind") !== undefined);
  check("A cause that is not a name let go", chip(root, "What Was Running") !== undefined);
  check("Unknown sort let go: newest first", [...root.querySelectorAll("button.sort.on")].map((b) => text(b)).join() === "Ended ↓");
  const junk = newWindow();
  junk.window.localStorage.setItem(KEY, "{not json");
  ({ root } = await open("full", junk));
  check("Unreadable storage: every stall listed", stallRows(root).length === periodOf("full").list.length, stallRows(root).length);

  console.log("A browser that stores nothing");
  const refusing = newWindow();
  Object.defineProperty(refusing.window, "localStorage", { get() { throw new Error("SecurityError"); } });
  ({ root } = await open("full", refusing));
  check("The page draws", stallRows(root).length === periodOf("full").list.length, stallRows(root).length);
  await choose(root, "Kind", "Integration");
  check("A chip still works", stallRows(root).length > 0 && chip(root, "Integration") !== undefined);
  check("No error from storage", refusing.errors.length === 0, refusing.errors);

  finish();
})();
