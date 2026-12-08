// File: tools/panel_checks/check_periods.js, Version: 0.0.5 (2026-12-08)
// Panel checks: the period chip (rule DASH-09). Today, Last 24 hours,
// Yesterday, Last 7 days and Last 14 days; the chip beside Refresh, there
// even on a day with nothing to list; a choice asks the server for that
// period and changes the figures, the title, the list and its counts; a
// period over more than today shows each stall's day as the profile
// orders day and month; the period is remembered.
// Run with: LC_ALL=en_US.UTF-8 node check_periods.js [path/to/panel.js]
const { check, open, newWindow, text, stallRows, chip, menuItems, choose, settle, finish, periodOf } = require("./panel_harness");

const figure = (root, words) => [...root.querySelectorAll(".figure")].find((node) => text(node.querySelector(".label")).startsWith(words));

(async () => {
  console.log("The chip");
  let opened = await open("full");
  let { root } = opened;
  check("Beside Refresh, named for the period", chip(root, "Today") && chip(root, "Today").closest(".actions") !== null);
  check("Today is asked for first", opened.periods.join() === "today", opened.periods);
  chip(root, "Today").click();
  await settle();
  const items = menuItems(root);
  check("Five periods, in order", items.map((item) => item.label).join("|") === "Today|Last 24 hours|Yesterday|Last 7 days|Last 14 days", items.map((item) => item.label));
  check("No counts on the periods", items.every((item) => Number.isNaN(item.count) || item.count === 0) && root.querySelectorAll(".menu .count").length === 0);
  check("None greyed", items.every((item) => !item.disabled));
  check("Today is the choice", items[0].chosen);
  ({ root } = await open("empty"));
  check("There on a day with nothing to list", chip(root, "Today") !== undefined);

  console.log("Choosing a period");
  opened = await open("full");
  ({ root } = opened);
  await choose(root, "Today", "Last 7 days");
  const week = periodOf("full", "last_7_days");
  check("The server is asked for it", opened.periods.at(-1) === "last_7_days", opened.periods);
  check("The chip names it", chip(root, "Last 7 days") !== undefined);
  check("The title names it", text(root.querySelector("h2")) === "Stalls in the Last 7 Days", text(root.querySelector("h2")));
  check("The figure names it", text(figure(root, "Stalls").querySelector(".label")) === "Stalls in the last 7 days");
  check("The figure counts the period", text(figure(root, "Stalls").querySelector(".value")) === String(week.stalls), text(figure(root, "Stalls")));
  check("Every stall of the period listed", stallRows(root).length === week.list.length, stallRows(root).length);
  chip(root, "Kind").click();
  await settle();
  check("The chips count the period", menuItems(root)[0].count === week.list.length, menuItems(root)[0].count);
  chip(root, "Kind").click();
  await settle();

  console.log("The day on each row");
  const when = stallRows(root).map((row) => text(row.children[0]).replace(/\s*while starting$/, ""));
  check("Over more than today: the day, month first in English", when.every((w) => /^[A-Z][a-z]{2} \d{1,2}, \d{1,2}:\d{2}:\d{2} [AP]M$/.test(w)), when.slice(0, 3));
  ({ root } = await open("full", { stored: { language: "en", time_format: "24", date_format: "DMY" } }));
  await choose(root, "Today", "Last 14 days");
  const dayFirst = stallRows(root).map((row) => text(row.children[0]).replace(/\s*while starting$/, ""));
  check("Day before month as the profile chose", dayFirst.every((w) => /^\d{1,2} [A-Z][a-z]{2}, \d{2}:\d{2}:\d{2}$/.test(w)), dayFirst.slice(0, 3));
  await choose(root, "Last 14 days", "Today");
  const todayOnly = stallRows(root).map((row) => text(row.children[0]).replace(/\s*while starting$/, ""));
  check("Today: the time alone", todayOnly.every((w) => /^\d{2}:\d{2}:\d{2}$/.test(w)), todayOnly.slice(0, 3));

  console.log("Yesterday");
  ({ root } = await open("full"));
  await choose(root, "Today", "Yesterday");
  check("Its own title", text(root.querySelector("h2")) === "Yesterday's Stalls");
  check("No 'since midnight' under its count", !text(figure(root, "Stalls")).includes("since midnight"), text(figure(root, "Stalls")));
  ({ root } = await open("full", { change: { period: (reply) => { reply.rows = []; reply.events = []; reply.stalls = 0; reply.start_up_stalls = 0; } } }));
  await choose(root, "Today", "Yesterday");
  check("Nothing that day, said for that day", text(root.querySelector(".list")).includes("No stalls yesterday."), text(root.querySelector(".list")));

  console.log("Remembered");
  const tab = newWindow();
  opened = await open("full", tab);
  await choose(opened.root, "Today", "Last 24 hours");
  tab.window.document.body.replaceChildren();
  opened = await open("full", tab);
  check("Opened again on the same period", opened.periods[0] === "last_24_hours" && chip(opened.root, "Last 24 hours") !== undefined, opened.periods);
  const odd = newWindow();
  odd.window.localStorage.setItem("latency_sentinel.today", JSON.stringify({ period: "last_year" }));
  opened = await open("full", odd);
  check("A period that does not exist: today", opened.periods[0] === "today", opened.periods);

  finish();
})();
