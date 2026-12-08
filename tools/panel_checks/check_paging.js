// File: tools/panel_checks/check_paging.js, Version: 0.0.5 (2026-12-08)
// Panel checks: the list shows so many stalls at a time (rule DASH-09).
// 100, 200, 500 or 1,000 at a Time, or all at once, 200 at first and
// remembered; "Show 200 more", "Show the last 17" and "Show all"; the
// chips' counts true to every stall in the period, not only those shown;
// a chip, a sort or a period starting again from the first page.
// Run with: node check_paging.js [path/to/panel.js]
const { check, open, newWindow, text, stallRows, chip, menuItems, choose, settle, finish, periodOf } = require("./panel_harness");

const busy = periodOf("busy", "last_7_days");
const total = busy.list.length;
const footer = (root) => root.querySelector(".pager");
const button = (root, words) => [...root.querySelectorAll(".pager button")].find((b) => text(b).startsWith(words));
const fmt = (n) => n.toLocaleString("en-US");
const remember = (tab, more) => tab.window.localStorage.setItem("latency_sentinel.today", JSON.stringify({ period: "last_7_days", ...more }));

(async () => {
  console.log("200 at a Time");
  let tab = newWindow();
  remember(tab, {});
  let { root } = await open("busy", tab);
  check(`The busy house: ${fmt(total)} stalls`, total > 1000, total);
  check("200 at first", stallRows(root).length === 200, stallRows(root).length);
  check("Says how many of how many", text(footer(root).querySelector(".shown")) === `Showing 200 of ${fmt(total)} stalls`, text(footer(root)));
  check("The chips count every stall", (() => { chip(root, "Kind").click(); return menuItems(root)[0].count === total; })(), menuItems(root)[0]);
  chip(root, "Kind").click();
  await settle();
  button(root, "Show 200 more").click();
  await settle();
  check("Show 200 more: 400", stallRows(root).length === 400, stallRows(root).length);
  button(root, "Show all").click();
  await settle();
  check("Show all: every stall", stallRows(root).length === total, stallRows(root).length);
  check("Nothing more to show", footer(root) === null);

  console.log("The size chip");
  ({ root } = await open("busy", (tab = newWindow(), remember(tab, {}), tab)));
  chip(root, "200 at a Time").click();
  await settle();
  check("100, 200, 500, 1,000 or all", menuItems(root).map((item) => item.label).join("|") === "100 at a Time|200 at a Time|500 at a Time|1000 at a Time|All at Once", menuItems(root).map((item) => item.label));
  menuItems(root).find((item) => item.label === "1000 at a Time").button.click();
  await settle();
  check("1,000 shown", stallRows(root).length === 1000);
  const rest = total - 1000;
  check(`The last page: Show the last ${rest}`, button(root, `Show the last ${fmt(rest)}`) !== undefined && button(root, "Show all") === undefined, text(footer(root)));
  await choose(root, "1000 at a Time", "All at Once");
  check("All at Once: every stall, no footer", stallRows(root).length === total && footer(root) === null);
  tab.window.document.body.replaceChildren();
  ({ root } = await open("busy", tab));
  check("Remembered", chip(root, "All at Once") !== undefined && stallRows(root).length === total);
  await choose(root, "All at Once", "100 at a Time");
  check("100 shown", stallRows(root).length === 100);

  console.log("Starting again from the first page");
  button(root, "Show 100 more").click();
  await settle();
  check("After more: 200", stallRows(root).length === 200);
  await choose(root, "Any Length", "Longer Than 0.5 s");
  const longer = busy.list.filter((s) => s.seconds >= 0.5).length;
  check("A chip starts again at 100", stallRows(root).length === Math.min(100, longer), stallRows(root).length);
  check("Counted against the chosen", text(footer(root).querySelector(".shown")) === `Showing 100 of ${fmt(longer)} stalls`, text(footer(root)));
  button(root, "Show 100 more").click();
  await settle();
  [...root.querySelectorAll("button.sort")].find((b) => text(b).startsWith("Length")).click();
  await settle();
  check("A sort starts again at 100", stallRows(root).length === 100);
  const longest = Math.max(...busy.list.map((s) => s.seconds));
  check("Longest first across every stall, not only those shown", parseFloat(text(stallRows(root)[0].children[1])) === Math.round(longest * 100) / 100, text(stallRows(root)[0]));

  console.log("Events with the stalls shown");
  ({ root } = await open("busy", (tab = newWindow(), remember(tab, { size: 100 }), tab)));
  const events = [...root.querySelectorAll("tr.event")];
  const oldestShown = stallRows(root).at(-1);
  check("Only events among the stalls shown", events.every((row) => row.compareDocumentPosition(oldestShown) & 4), events.length);

  finish();
})();
