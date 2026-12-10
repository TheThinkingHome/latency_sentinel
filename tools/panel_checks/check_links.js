// File: tools/panel_checks/check_links.js, Version: 0.0.6 (2026-12-10)
// Panel checks: names that open pages (rule DASH-15), the line saying how
// many stalls are listed and in what order (rule DASH-06), and the bar's
// note, cleared after 30 seconds (rule DASH-12). An integration set up on
// the house opens its own page, an automation its traces; anything else
// is its name in plain words.
// Run with: node check_links.js [path/to/panel.js]
const { check, open, text, stallRows, settle, finish, periodOf } = require("./panel_harness");

const causeCell = (row) => row.children[2];
// The cause's own name, before its tags: a link, or plain words.
const nameLink = (row) => { const first = causeCell(row).firstElementChild; return first && first.matches("a.cause") ? first : null; };

(async () => {
  console.log("Names that open");
  let opened = await open("full");
  let { root } = opened;
  const rows = stallRows(root);
  const hue = rows.find((row) => text(causeCell(row)).startsWith("Philips Hue"));
  const hueLink = hue && nameLink(hue);
  check("An integration set up here opens its page", hueLink && text(hueLink) === "Philips Hue"
    && hueLink.getAttribute("href") === "/config/integrations/integration/hue", hueLink && hueLink.getAttribute("href"));
  const plain = rows.find((row) => text(causeCell(row)).startsWith("Not known"));
  check("Anything else is plain words", plain && causeCell(plain).querySelector("a") === null);
  const usgs = rows.find((row) => text(causeCell(row)).startsWith("U.S. Geological"));
  check("An integration not set up here is plain words", usgs && nameLink(usgs) === null);
  const during = rows.find((row) => text(causeCell(row)).includes("during Porch lights"));
  const trace = during && during.querySelector(".tag a.cause");
  check("An automation opens its traces", trace && text(trace) === "Porch lights" && trace.getAttribute("href") === "/config/automation/trace/porch_1",
    trace && trace.getAttribute("href"));
  hueLink.click();
  await settle();
  check("Pressed: Home Assistant opens the page", opened.navigated.at(-1) === "/config/integrations/integration/hue", opened.navigated);
  ({ root } = await open("full", { change: { today: (reply) => { reply.automation_links = [null]; } } }));
  const noTrace = stallRows(root).find((row) => text(causeCell(row)).includes("during Porch lights"));
  check("An automation the registry does not know: its name", noTrace && noTrace.querySelector(".tag a") === null && text(noTrace).includes("during Porch lights"));
  ({ root } = await open("full", { traced: ["other_1"] }));
  const lost = stallRows(root).find((row) => text(causeCell(row)).includes("during Porch lights"));
  const lostName = lost && [...lost.querySelectorAll(".tag span.untraced")].find((s) => text(s) === "Porch lights");
  check("An automation with no trace kept: its name, not a link, and why when pointed at", lost && lost.querySelector(".tag a") === null
    && lostName && /no trace/.test(lostName.getAttribute("title")));
  ({ root } = await open("full", { traced: ["porch_1"] }));
  const kept = stallRows(root).find((row) => text(causeCell(row)).includes("during Porch lights"));
  check("An automation with a trace kept opens its traces", kept && kept.querySelector(".tag a.cause")
    && kept.querySelector(".tag a.cause").getAttribute("href") === "/config/automation/trace/porch_1");
  ({ root } = await open("full", { change: { today: (reply) => { delete reply.automation_links; reply.causes.forEach((c) => delete c.link); } } }));
  check("An older server's reply: names, no error", stallRows(root).length > 0
    && root.querySelectorAll("tbody tr:not(.event) td:nth-child(3) a").length === 0);

  console.log("The count line");
  ({ root } = await open("full"));
  const all = periodOf("full").list.length;
  const startingAll = periodOf("full").list.filter((s) => s.during_start_up && !s.workers).length;
  const busyAll = periodOf("full").list.filter((s) => s.workers).length;
  check("The house's list has stalls while starting", startingAll > 0);
  check("How many, the waits for the workers, how many while starting, and in what order", text(root.querySelector(".list .summary"))
    === `${all} listed, ${busyAll} wait for busy workers, ${startingAll} while Home Assistant started, newest first.`, text(root.querySelector(".list .summary")));
  ({ root } = await open("full", { change: { today: (reply) => {
    reply.rows = reply.rows.filter((row) => row[8] !== 1); reply.workers_busy = 0;
  } } }));
  check("With no waits for the workers, the line counts stalls", text(root.querySelector(".list .summary"))
    === `${all - busyAll} stalls, ${startingAll} while Home Assistant started, newest first.`, text(root.querySelector(".list .summary")));
  const sort = (words) => [...root.querySelectorAll("button.sort")].find((b) => text(b).startsWith(words));
  sort("Length").click();
  await settle();
  check("Sorted by length: longest first", text(root.querySelector(".list .summary")).endsWith("longest first."));
  sort("Length").click();
  await settle();
  check("Pressed again: shortest first", text(root.querySelector(".list .summary")).endsWith("shortest first."));
  sort("Ended").click();
  await settle();
  check("By time again: newest first", text(root.querySelector(".list .summary")).endsWith("newest first."));

  console.log("The bar's note");
  opened = await open("full");
  ({ root } = opened);
  const timers = [];
  const real = opened.window.setTimeout;
  opened.window.setTimeout = (fn, ms) => { if (ms === 30000) { timers.push(fn); return 1; } return real(fn, ms); };
  const button = [...root.querySelectorAll(".actions button.pill")].find((b) => text(b).includes("Monitoring"));
  button.click();
  await settle();
  [...root.querySelectorAll(".confirm button")].find((b) => text(b) === "Turn Off").click();
  await settle();
  check("What happened, in the bar", text(root.querySelector(".toolbar .note")) === "Monitoring turned off.", text(root.querySelector(".toolbar .note")));
  check("Cleared after 30 seconds", timers.length === 1);
  timers[0]();
  check("Then gone", text(root.querySelector(".toolbar .note")) === "");

  finish();
})();
