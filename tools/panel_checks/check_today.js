// File: tools/panel_checks/check_today.js, Version: 0.0.6 (2026-12-10)
// Panel checks: Today's four figures and list (rule DASH-03), the own
// cost's colour against the budget and each stall's length colour (rule
// DASH-07), and what the page says on an empty day, with Monitoring off,
// or when the figures cannot be read.
// Run with: node check_today.js [path/to/panel.js]
const { check, open, text, rows, stallRows, finish, payloads, periodOf } = require("./panel_harness");

function figure(root, label) {
  return [...root.querySelectorAll(".figure")].find((node) => text(node.querySelector(".label")) === label);
}

(async () => {
  console.log("The four figures");
  let { root, errors } = await open("full");
  const full = periodOf("full");
  check("Stalls today: 10", text(figure(root, "Stalls Today").querySelector(".value")) === String(full.stalls), text(figure(root, "Stalls Today")));
  check("Those while starting counted apart", text(figure(root, "Stalls Today")).includes("and 3 while Home Assistant started"), text(figure(root, "Stalls Today")));
  check("Time held up in seconds", /^\d+\.\d+ s$/.test(text(figure(root, "Time Held Up").querySelector(".value"))), text(figure(root, "Time Held Up")));
  check("Longest stall: 1.42 s", text(figure(root, "Longest Stall").querySelector(".value")) === "1.42 s", text(figure(root, "Longest Stall")));
  const cost = figure(root, "Latency Sentinel's Own Cost");
  check("Own cost in seconds an hour", text(cost.querySelector(".value")) === "5.60 s/h", text(cost));
  check("Own cost against the budget", text(cost).includes("28% of the 20 s an hour budget"), text(cost));
  check("No error drawing a full day", errors.length === 0, errors);

  console.log("The own cost's colour (rule DASH-07)");
  for (const [used, band] of [[28, "ok"], [69.9, "ok"], [70, "near"], [100, "near"], [100.1, "over"], [180, "over"]]) {
    ({ root } = await open("full", { change: { today: (reply) => { reply.budget_used_percent = used; } } }));
    const value = figure(root, "Latency Sentinel's Own Cost").querySelector(".value");
    const bar = figure(root, "Latency Sentinel's Own Cost").querySelector(".meter > div");
    check(`${used}%: ${band}`, value.classList.contains(band) && bar.classList.contains(band), value.className);
    if (used > 100) check(`${used}%: the bar stops at full`, bar.style.width === "100%", bar.style.width);
  }

  console.log("Each stall's length colour (rule DASH-07)");
  ({ root } = await open("full"));
  const lengths = Object.fromEntries(stallRows(root).map((row) => [text(row.children[1]), row.children[1].className]));
  check("0.49 s plain", lengths["0.49 s"] === "num ", lengths["0.49 s"]);
  check("0.50 s yellow", lengths["0.50 s"] === "num mid", lengths["0.50 s"]);
  check("0.996 s shown as 1.00 s, and red", lengths["1.00 s"] === "num long", lengths);
  check("1.42 s red", lengths["1.42 s"] === "num long", lengths["1.42 s"]);
  check("Only the length is coloured", stallRows(root).filter((row) => !row.classList.contains("event"))
    .every((row) => !row.children[2].className && !row.children[0].className.includes("mid")));

  console.log("The list");
  check("Every stall listed", stallRows(root).length === full.list.length, stallRows(root).length);
  check("Newest first", text(stallRows(root)[0].children[2]).startsWith("MQTT"), text(stallRows(root)[0]));
  check("Work piling up is said, with how much was waiting", text(stallRows(root)[0].children[2]).includes("work piling up, 447 waiting"), text(stallRows(root)[0]));
  check("A stall while starting is marked", stallRows(root).some((row) => text(row.children[0]).endsWith("while starting")));
  // A stall during one of Home Assistant's own backups (rule DASH-21).
  const duringBackup = stallRows(root).filter((row) => row.querySelector(".tag.backup"));
  check("A stall during a backup is marked, and not every stall", duringBackup.length > 0
    && duringBackup.length < stallRows(root).filter((row) => !row.classList.contains("event")).length
    && duringBackup.every((row) => text(row.children[0]).endsWith("during a backup")), duringBackup.length);
  check("The marked ones are those that overlap a backup", duringBackup.length === full.rows.filter((row) => row[12] === 1).length);
  check("A stall during an automation names it", stallRows(root).some((row) => text(row.children[2]).includes("during Porch lights")));
  check("Python's own housekeeping in plain words", stallRows(root).some((row) => text(row.children[2]).startsWith("Python, clearing out memory")));
  check("The title without a count", text(root.querySelector("h2")) === "Today's Stalls", text(root.querySelector("h2")));
  // A wait for the workers is listed with its own tag, and is in none of
  // the figures: Home Assistant still responded (rule LOOP-13).
  const busyRow = rows(root).find((row) => row.querySelector("td.what.g-workers"));
  check("A wait for the workers is a line in words, named for the integration with most busy workers",
    busyRow && text(busyRow.children[2]) === "Worker threads busy for 0.80 s, 12 jobs waiting: mostly Zigbee Home Automation"
    && text(busyRow.children[1]) === "" && !busyRow.querySelector("td.time a"), busyRow && text(busyRow));
  const listedAfterStart = full.list.filter((s) => !s.during_start_up).length;
  check("Not counted as a stall: the figure is one fewer than listed after starting",
    full.stalls === listedAfterStart - 1, [full.stalls, listedAfterStart]);
  ({ root } = await open("full", { change: { today: (reply) => { reply.stalls = 900; } } }));
  // The title's total holds the waits for the workers listed with the
  // stalls (rule LOOP-13).
  check("More stalls than listed: the title says so", text(root.querySelector("h2")) === "Today's Stalls: the newest 15 of 904", text(root.querySelector("h2")));

  console.log("An empty day, Monitoring off, and no figures");
  ({ root, errors } = await open("empty"));
  check("Own cost reads Measuring", text(figure(root, "Latency Sentinel's Own Cost").querySelector(".value")) === "Measuring");
  check("No colour while measuring", !figure(root, "Latency Sentinel's Own Cost").querySelector(".value").className.match(/ok|near|over/));
  check("Longest stall: None", text(figure(root, "Longest Stall").querySelector(".value")) === "None");
  check("No stalls today, said in words", text(root.querySelector(".list")).includes("No stalls today."), text(root.querySelector(".list")));
  check("Only the period row on an empty day", [...root.querySelectorAll(".list button.chip")].length === 0
    && root.querySelector(".chips.period button.chip") !== null);
  check("No error drawing an empty day", errors.length === 0, errors);
  ({ root } = await open("off"));
  check("Monitoring off is said", text(root.querySelector(".notice.warn:not([hidden])")).includes("Monitoring is off"));
  ({ root } = await open("full", { fail: Object.assign(new Error("not loaded"), { code: "not_loaded" }) }));
  check("Not running is said", [...root.querySelectorAll(".notice")].some((node) => !node.hidden && text(node).includes("Latency Sentinel is not running")));
  ({ root } = await open("full", { fail: new Error("connection lost") }));
  check("Unreadable figures: try again", [...root.querySelectorAll(".notice")].some((node) => !node.hidden && text(node).includes("Press Refresh to try again")));

  finish();
})();
