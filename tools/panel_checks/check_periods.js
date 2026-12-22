// File: tools/panel_checks/check_periods.js, Version: 0.0.9 (2026-12-22)
// Panel checks: the period row at the top of every view, as Device
// Sentinel's Daily Brief (rules DASH-09, DASH-14). "‹ Back", the day,
// "Forward ›" and "Today", then the period chip (One Day, Last 24 Hours,
// Last 7 Days, Last 14 Days) and what the period covers. Back and Forward
// step a day at a time through the 14 days kept and are greyed where there
// is no day to go to, and over a span of days; a day no longer kept is
// said. A choice asks the server for that period and changes the figures,
// the title, the list and its counts; a period over more than one day
// shows each stall's day as the profile orders day and month; the span is
// remembered, the day is not.
// Run with: LC_ALL=en_US.UTF-8 node check_periods.js [path/to/panel.js]
const { check, open, newWindow, text, stallRows, chip, menuItems, choose, settle, finish, periodOf, payloads } = require("./panel_harness");

const figure = (root, words) => [...root.querySelectorAll(".figure")].find((node) => text(node.querySelector(".label")).startsWith(words));
const row = (root) => root.querySelector(".pane > .chips.period:first-child");
const button = (root, words) => [...row(root).querySelectorAll("button")].find((b) => text(b).startsWith(words));
const greyed = (b) => b.getAttribute("aria-disabled") === "true";
const dayName = (root) => text(row(root).querySelector(".dayname"));
const covers = (root) => text(row(root).querySelector(".covers"));
const TODAY = payloads.full.periods.today.day;
const daysBack = (n) => {
  const d = new Date(`${TODAY}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() - n);
  return d.toISOString().slice(0, 10);
};

(async () => {
  console.log("The row");
  let opened = await open("full");
  let { root } = opened;
  check("At the top of the view", row(root) !== null);
  check("In order: Back, the day, Forward, Today, the period", [...row(root).querySelector(".chip-box").children].map((node) => text(node).replace("▾", "")).slice(0, 5).join("|")
    === `‹ Back|Today, ${text(row(root).querySelector(".dayname")).replace("Today, ", "")}|Forward ›|Today|One Day`, [...row(root).querySelector(".chip-box").children].map((node) => text(node)));
  check("Today named with its date", /^Today, [A-Z][a-z]{2} \d{1,2}$/.test(dayName(root)), dayName(root));
  check("What it covers", /^Midnight to \d{1,2}:\d{2}\s?[AP]M, still running\.$/.test(covers(root)), covers(root));
  check("Forward greyed on today", greyed(button(root, "Forward")) && !greyed(button(root, "‹ Back")));
  check("Today pressed", button(root, "Today").getAttribute("aria-pressed") === "true");
  check("Today is asked for first", opened.periods.join() === "today", opened.periods);
  chip(root, "One Day").click();
  await settle();
  const items = menuItems(root);
  check("Four periods, in order", items.map((item) => item.label).join("|") === "One Day|Last 24 Hours|Last 7 Days|Last 14 Days", items.map((item) => item.label));
  check("No counts on the periods", items.every((item) => Number.isNaN(item.count) || item.count === 0) && root.querySelectorAll(".menu .count").length === 0);
  check("One Day is the choice", items[0].chosen);
  ({ root } = await open("empty"));
  check("There on a day with nothing to list", row(root) !== null && chip(root, "One Day") !== undefined);
  ({ root } = await open("full", { route: { prefix: "/latency-sentinel", path: "/causes" } }));
  // The view comes after the period row, below the wiki link for the view
  // (rule DASH-27).
  const after = row(root) && row(root).nextElementSibling;
  check("In the same place on Causes", after !== null && after.classList.contains("help")
    && after.nextElementSibling.classList.contains("causes"));

  console.log("Back and Forward");
  opened = await open("full");
  ({ root } = opened);
  button(root, "‹ Back").click();
  await settle();
  check("Back asks for the day before", opened.periods.at(-1) === `day:${daysBack(1)}`, opened.periods);
  check("Named by its weekday and date", /^[A-Z][a-z]+day, [A-Z][a-z]{2} \d{1,2}$/.test(dayName(root)), dayName(root));
  check("Midnight to midnight", covers(root) === "Midnight to midnight.");
  check("Today no longer pressed; Forward live", button(root, "Today").getAttribute("aria-pressed") === "false" && !greyed(button(root, "Forward")));
  const yesterday = periodOf("full", `day:${daysBack(1)}`);
  check("That day's stalls only", stallRows(root).length === yesterday.list.length, [stallRows(root).length, yesterday.list.length]);
  check("Its title", text(root.querySelector(".list h2")) === `Stalls on ${dayName(root)}`, text(root.querySelector(".list h2")));
  const times = stallRows(root).map((r) => text(r.children[0]).replace(/(\s*(while starting|during a backup))+$/, ""));
  check("One Day: the time alone on each row", times.every((w) => /^\d{1,2}:\d{2}:\d{2} [AP]M$/.test(w)), times.slice(0, 3));
  button(root, "Forward").click();
  await settle();
  check("Forward comes back to today", opened.periods.at(-1) === `day:${TODAY}` || opened.periods.at(-1) === "today", opened.periods);
  for (let i = 0; i < 13; i += 1) {
    button(root, "‹ Back").click();
    await settle();
  }
  check("Thirteen days back: the oldest kept", opened.periods.at(-1) === `day:${daysBack(13)}` && greyed(button(root, "‹ Back")), opened.periods.at(-1));
  button(root, "‹ Back").click();
  await settle();
  check("Back greyed: no further", opened.periods.at(-1) === `day:${daysBack(13)}`);
  button(root, "Today").click();
  await settle();
  check("Today goes straight back", opened.periods.at(-1) === "today" && button(root, "Today").getAttribute("aria-pressed") === "true");
  opened = await open("full", { change: { status: (reply) => reply } });
  ({ root } = opened);
  opened.panel._goDay(daysBack(20));
  await settle();
  check("A day no longer kept: said", text(root.querySelector(".notice.warn:not([hidden])")).startsWith("That day is no longer kept."));

  console.log("Back from a span");
  for (const span of ["Last 24 Hours", "Last 14 Days"]) {
    opened = await open("full");
    ({ root } = opened);
    await choose(root, "One Day", span);
    check(`${span}: Back live, Forward greyed`, !greyed(button(root, "‹ Back")) && greyed(button(root, "Forward")));
    button(root, "‹ Back").click();
    await settle();
    check(`${span}: Back opens yesterday as one day`, opened.periods.at(-1) === `day:${daysBack(1)}` && chip(root, "One Day") !== undefined,
      opened.periods.at(-1));
  }

  console.log("Choosing a period");
  opened = await open("full");
  ({ root } = opened);
  await choose(root, "One Day", "Last 7 Days");
  const week = periodOf("full", "last_7_days");
  check("The server is asked for it", opened.periods.at(-1) === "last_7_days", opened.periods);
  check("The chip names it", chip(root, "Last 7 Days") !== undefined);
  check("Over several days: the row names the span", dayName(root) === "Last 7 Days" && /^Midnight, [A-Z][a-z]{2} \d{1,2}, to now\.$/.test(covers(root)), [dayName(root), covers(root)]);
  // A span runs to now: nothing after it, and Back goes to yesterday.
  check("From a span: Back live, Forward greyed", !greyed(button(root, "‹ Back")) && greyed(button(root, "Forward")));
  check("The title names it", text(root.querySelector(".list h2")) === "Stalls in the Last 7 Days", text(root.querySelector(".list h2")));
  check("The figure names it", text(figure(root, "Stalls").querySelector(".label")) === "Stalls in the Last 7 Days");
  check("The figure counts the period", text(figure(root, "Stalls").querySelector(".value")) === String(week.stalls), text(figure(root, "Stalls")));
  check("Every stall of the period listed", stallRows(root).length === week.list.length, stallRows(root).length);
  chip(root, "Kind").click();
  await settle();
  check("The chips count the period", menuItems(root)[0].count === week.list.length, menuItems(root)[0].count);
  chip(root, "Kind").click();
  await settle();
  const when = stallRows(root).map((r) => text(r.children[0]).replace(/(\s*(while starting|during a backup))+$/, ""));
  check("Over several days: the day, month first in English", when.every((w) => /^[A-Z][a-z]{2} \d{1,2}, \d{1,2}:\d{2}:\d{2} [AP]M$/.test(w)), when.slice(0, 3));
  await choose(root, "Last 7 Days", "Last 24 Hours");
  check("The last 24 hours: from a time to now", /^[A-Z][a-z]{2} \d{1,2}, \d{1,2}:\d{2}\s?[AP]M to now\.$/.test(covers(root)), covers(root));
  ({ root } = await open("full", { stored: { language: "en", time_format: "24", date_format: "DMY" } }));
  await choose(root, "One Day", "Last 14 Days");
  const dayFirst = stallRows(root).map((r) => text(r.children[0]).replace(/(\s*(while starting|during a backup))+$/, ""));
  check("Day before month as the profile chose", dayFirst.every((w) => /^\d{1,2} [A-Z][a-z]{2}, \d{2}:\d{2}:\d{2}$/.test(w)), dayFirst.slice(0, 3));
  await choose(root, "Last 14 Days", "One Day");
  const todayOnly = stallRows(root).map((r) => text(r.children[0]).replace(/(\s*(while starting|during a backup))+$/, ""));
  check("Today: the time alone", todayOnly.every((w) => /^\d{2}:\d{2}:\d{2}$/.test(w)), todayOnly.slice(0, 3));

  console.log("Remembered");
  const tab = newWindow();
  opened = await open("full", tab);
  await choose(opened.root, "One Day", "Last 24 Hours");
  tab.window.document.body.replaceChildren();
  opened = await open("full", tab);
  check("Opened again on the same span", opened.periods[0] === "last_24_hours" && chip(opened.root, "Last 24 Hours") !== undefined, opened.periods);
  const back = newWindow();
  opened = await open("full", back);
  button(opened.root, "‹ Back").click();
  await settle();
  back.window.document.body.replaceChildren();
  opened = await open("full", back);
  check("A day stepped to is not: opened again on today", opened.periods[0] === "today", opened.periods);
  for (const stored of ["last_year", "yesterday"]) {
    const odd = newWindow();
    odd.window.localStorage.setItem("latency_sentinel.today", JSON.stringify({ period: stored }));
    opened = await open("full", odd);
    check(`A stored "${stored}": today`, opened.periods[0] === "today", opened.periods);
  }

  finish();
})();
