// File: tools/panel_checks/check_views.js, Version: 0.1.1 (2026-12-25)
// Panel checks: the When, Automations and Details views (rules DASH-16,
// DASH-17, DASH-18), a stall's time opening Details, garbage collection inside
// a stall said beside it (rule CAUSE-08), what a stall was working on
// (rule CAUSE-09), and events left out while a chip is set (rule DASH-06).
// Run with: LC_ALL=en_US.UTF-8 node check_views.js [path/to/panel.js]
const { check, open, text, stallRows, rows, settle, finish, periodOf, payloads, choose } = require("./panel_harness");

const at = (path) => ({ prefix: "/latency-sentinel", path });
const view = (root, cls) => root.querySelector(`.pane .${cls}`);

(async () => {
  console.log("When");
  let opened = await open("full", { route: at("/when") });
  let { root } = opened;
  const today = periodOf("full");
  const columns = root.querySelectorAll(".when .cols .col");
  check("One day: a column for each hour", columns.length === 24, columns.length);
  const titled = [...columns].filter((c) => c.title.includes("stall"));
  check("Each column says its hour, stalls and time held up", titled.length === 24 && /^\d{1,2} [AP]M: \d+ stalls?, /.test(titled[0].title), titled[0] && titled[0].title);
  const heldUp = today.list.filter((s) => !s.during_start_up).reduce((sum, s) => sum + s.seconds, 0);
  const said = [...columns].reduce((sum, c) => sum + Number((c.title.match(/stalls?, ([\d.]+) s held up/) || [0, 0])[1]), 0);
  check("Every stall in an hour", Math.abs(said - heldUp) < 0.05 * 24, [said, heldUp]);
  check("The busiest hour said", /^Busiest hour: \d{1,2} [AP]M, [\d.]+ s held up in \d+ stalls?\.$/.test(text(root.querySelector(".when .summary"))), text(root.querySelector(".when .summary")));
  check("Hours marked every three", [...root.querySelectorAll(".when .tick")].filter((t) => text(t)).length === 8);
  opened = await open("full", { route: at("/when") });
  ({ root } = opened);
  await choose(root, "One Day", "Last 7 Days");
  const grid = root.querySelectorAll(".when table.grid tbody tr");
  check("A span of days: a row for each day", grid.length === 7, grid.length);
  check("Each row an hour to a square", [...grid].every((tr) => tr.querySelectorAll("td.cell").length === 24));
  const lit = root.querySelectorAll(".when td.cell.on");
  check("Squares with stalls lit and said", lit.length > 0 && [...lit].every((c) => c.title.includes("held up")));
  const dayLink = grid[grid.length - 1].querySelector("a.cause");
  dayLink.click();
  await settle();
  check("A day pressed: that day alone", opened.periods.at(-1).startsWith("day:") || opened.periods.at(-1) === "today", opened.periods.at(-1));
  ({ root } = await open("empty", { route: at("/when") }));
  check("Nothing yet: said", text(root.querySelector(".when p")) === "No stalls today." && !root.querySelector(".when .cols"));

  console.log("Automations");
  opened = await open("full", { route: at("/automations") });
  ({ root } = opened);
  await settle();
  check("Read when the view opens, for its period", opened.asked.includes("automations:today"), opened.asked);
  const autos = payloads.full.automations.today;
  check("How many runs, how many held up or holding", text(root.querySelector(".autos .summary")) === `${autos.runs_total} runs, ${autos.stalled_runs} held up by a stall or holding others up.`, text(root.querySelector(".autos .summary")));
  check("No note when every automation has an id", !root.querySelector(".autos .untimed"));
  // Automations with no id are named, with how to give them one (rule DASH-23).
  const untimed = await open("full", { route: at("/automations"), change: {
    automations: (reply) => { reply.untimed = ["Car Record", "Gate Clock"]; return reply; } } });
  await settle();
  const note = untimed.root.querySelector(".autos .untimed");
  check("Automations with no id are named", note && text(note).startsWith("2 automations can't be timed because they have no id: Car Record and Gate Clock."), note && text(note));
  check("With a link to how to give one an id", note && note.querySelector("a").getAttribute("href").endsWith("/wiki/Late-Automations#an-automation-is-missing"));
  const one = await open("full", { route: at("/automations"), change: {
    automations: (reply) => { reply.untimed = ["Car Record"]; return reply; } } });
  await settle();
  check("One is said as one", text(one.root.querySelector(".autos .untimed")).startsWith("1 automation can't be timed because it has no id: Car Record."));
  const first = root.querySelector(".autos table tbody tr");
  check("Held-up ones first, each named and counted", text(first.children[0]) === "Porch lights" && text(first.children[2]) === "1" && text(first.children[3]) === "None", text(first));
  check("An automation opens its traces", first.querySelector("a.cause").getAttribute("href") === "/config/automation/trace/porch_1");
  const hall = [...root.querySelectorAll(".autos table")[0].querySelectorAll("tbody tr")].find((tr) => text(tr).startsWith("Hall"));
  check("Thousandths read as under 0.01 s", text(hall.children[4]) === "under 0.01 s", text(hall.children[4]));
  const run = root.querySelector(".autos tr.run");
  check("Each held-up run, with what happened", run && text(run).includes("held up by Philips Hue"), run && text(run));
  check("Took far longer than usual: yellow", run.children[2].classList.contains("mid"));
  run.querySelector("button.opener").click();
  await settle();
  const parts = root.querySelector(".autos tr.runparts");
  check("Pressed: its stages", parts && ["Trigger to start", "Conditions", "Actions", "Waiting on purpose"].every((w) => text(parts).includes(w)));
  const stepLines = parts ? [...parts.querySelectorAll(".step")] : [];
  const script = stepLines.find((l) => text(l).includes("script.take_video"));
  const inside = stepLines.find((l) => text(l).includes("camera.record"));
  check("And its slowest steps, the step inside a script on its own line under it", script && inside && !script.contains(inside)
    && stepLines.indexOf(inside) === stepLines.indexOf(script) + 1 && parseInt(inside.style.marginLeft, 10) > parseInt(script.style.marginLeft || "0", 10)
    && text(parts).includes("at most"));
  root.querySelector(".autos tr.run button.opener").click();
  await settle();
  check("Pressed again: closed", !root.querySelector(".autos tr.runparts"));
  const before = opened.asked.filter((a) => a.startsWith("automations:")).length;
  [...root.querySelectorAll(".tab")][0].click();
  await settle();
  [...root.querySelectorAll(".tab")][3].click();
  await settle();
  check("Opened again on the same period: read again, never an older read", opened.asked.filter((a) => a.startsWith("automations:")).length === before + 1);
  opened = await open("full", { route: at("/automations"), traced: [] });
  ({ root } = opened);
  await settle();
  check("Home Assistant's kept traces read again when the view opens", opened.asked.filter((a) => a === "trace/list").length >= 2, opened.asked);
  check("No trace kept: the automation and its runs are names, not links", root.querySelectorAll(".autos a.cause").length === 0
    && root.querySelectorAll(".autos span.untraced").length === 2);
  ({ root } = await open("full", { route: at("/automations"), change: { automations: (r) => {
    r.runs = [{ ...r.runs[0], stages: { ...r.runs[0].stages, trigger_to_start: 0.38, trigger_to_start_at_most: true } }, ...r.runs.slice(1)];
  } } }));
  await settle();
  root.querySelector(".autos tr.run .opener").click();
  await settle();
  const firstStage = [...root.querySelectorAll(".autos .stage")].find((st) => text(st).startsWith("Trigger to start"));
  check("A trigger to start known only as at most says so", firstStage && text(firstStage).includes("at most 0.38 s"), firstStage && text(firstStage));
  ({ root } = await open("full", { route: at("/automations"), change: { automations: (r) => {
    r.automations = [...r.automations, { entity_id: "script.hold", name: "Hold", kind: "script", runs: 1, delayed: 0, delaying: 1,
      usual_seconds: 0.82, slowest_seconds: 0.82, slowest_started: r.runs[0].started, called: 1, called_by: ["Test Run"], link: null }];
    r.runs = [{ ...r.runs[0], name: "Hold", entity_id: "script.hold", kind: "script", called_by: "Test Run", link: null }, ...r.runs];
  } } }));
  await settle();
  const holdRow = [...root.querySelectorAll(".autos tbody tr")].find((tr) => text(tr.firstElementChild).startsWith("Hold"));
  check("A script another run called: its own line, with who called it", holdRow
    && [...holdRow.querySelectorAll(".tag")].some((t) => text(t) === "called by Test Run"), holdRow && text(holdRow));
  const holdRun = [...root.querySelectorAll(".autos tr.run")].find((tr) => text(tr.children[1]).startsWith("Hold"));
  check("And its held-up or holding run, within its caller", holdRun
    && [...holdRun.querySelectorAll(".tag")].some((t) => text(t) === "within Test Run"), holdRun && text(holdRun));
  ({ root } = await open("off", { route: at("/automations"), change: { automations: (r) => { r.automations = []; r.runs = []; r.automation_timing = "off"; } } }));
  await settle();
  check("Monitoring off: said", text(root.querySelector(".autos p")) === "Automation timing is off while monitoring is off.", text(root.querySelector(".autos")));
  ({ root } = await open("full", { route: at("/automations"), fail: undefined, change: { automations: () => { throw new Error("x"); } } }));
  await settle();
  check("Unreadable: said", text(root.querySelector(".autos p")).startsWith("The automations could not be read"));

  console.log("Details");
  opened = await open("full", { route: at("/details") });
  ({ root } = opened);
  await settle();
  const longest = today.list.filter((s) => !s.during_start_up).reduce((a, b) => (b.seconds > a.seconds ? b : a));
  check("The period's longest, by default", opened.asked.includes(`stall:${longest.ended}`), opened.asked.filter((a) => a.startsWith("stall:")));
  const kv = Object.fromEntries([...root.querySelectorAll(".details table.kv tr")].map((tr) => [text(tr.children[0]), text(tr.children[1])]));
  check("Its length, coloured", kv.Length === "1.42 s" && root.querySelector(".details table.kv td.long") !== null, kv.Length);
  check("What was running and its library", kv["What Was Running"].startsWith("U.S. Geological") && kv.Library === "geojson");
  check("Garbage collection inside it", kv["Garbage Collection Inside It"].startsWith("0.58 s"), kv["Garbage Collection Inside It"]);
  check("How it was seen", kv["Seen By"].startsWith("The watchdog found"));
  check("Where Home Assistant was held, innermost first", root.querySelectorAll(".details ol.where li").length >= 1);
  check("The budget's steps, or none said", text(root.querySelector(".details")).includes("Budget Steps"));
  ({ root } = await open("full", { route: at("/details"), change: { today: (r) => { r.budget_steps = [{ at_utc: "2026-12-08T12:00:05+00:00", happened: "down", level: 1, look_seconds: 0.1, automation_timing: "stalled runs only", seconds_per_hour: 22.4, budget_used_percent: 112 }]; } } }));
  await settle();
  const step = root.querySelectorAll(".details table")[1];
  check("A step in words", step && text(step).includes("Stepped down") && text(step).includes("22.40 s/h") && text(step).includes("112%"), step && text(step));
  ({ root } = await open("full", { route: at("/details"), change: { today: (r) => { r.budget_steps = [
    { at_utc: "2026-12-08T12:00:05+00:00", happened: "over at the last step", level: 4, look_seconds: 0.2, automation_timing: "paused", seconds_per_hour: 31.0, budget_used_percent: 207 },
    { at_utc: "2026-12-08T12:20:00+00:00", happened: "full detail at start", level: 0, look_seconds: 0.1, automation_timing: "full", seconds_per_hour: 0, budget_used_percent: 0 }]; } } }));
  await settle();
  const rowsOf = [...root.querySelectorAll(".details table")[1].querySelectorAll("tbody tr")];
  check("Over at the last step: in words", rowsOf[0] && text(rowsOf[0].children[1]) === "Over the budget, nowhere left to step", rowsOf[0] && text(rowsOf[0]));
  check("A restart back to full detail: in words, its cost left blank", rowsOf[1]
    && text(rowsOf[1].children[1]) === "Back to full detail when Latency Sentinel started"
    && text(rowsOf[1].children[7]) === "" && text(rowsOf[1].children[8]) === "", rowsOf[1] && text(rowsOf[1]));
  // How the recorder and the worker threads were watched at each step
  // (rule BUD-09); a step kept before says every look.
  ({ root } = await open("full", { route: at("/details"), change: { today: (r) => { r.budget_steps = [
    { at_utc: "2026-12-08T12:00:05+00:00", happened: "down", level: 1, look_seconds: 0.1, automation_timing: "full", watching: "once a second while quiet", seconds_per_hour: 22.4, budget_used_percent: 112 },
    { at_utc: "2026-12-08T13:00:05+00:00", happened: "up", level: 0, look_seconds: 0.1, automation_timing: "full", seconds_per_hour: 9.1, budget_used_percent: 45 }]; } } }));
  await settle();
  const watched = [...root.querySelectorAll(".details table")[1].querySelectorAll("tbody tr")];
  check("The first step: the recorder and workers once a second while quiet", watched[0]
    && text(watched[0].children[4]) === "Once a second while quiet", watched[0] && text(watched[0]));
  check("A step without it: every look", watched[1] && text(watched[1].children[4]) === "Every look", watched[1] && text(watched[1]));
  // How the stall outline was kept at each step (rule BUD-11); a step
  // kept before says each step timed.
  ({ root } = await open("full", { route: at("/details"), change: { today: (r) => { r.budget_steps = [
    { at_utc: "2026-12-08T12:00:05+00:00", happened: "down", level: 2, look_seconds: 0.1, automation_timing: "full", watching: "once a second while quiet", outline: "sampled", seconds_per_hour: 22.4, budget_used_percent: 112 },
    { at_utc: "2026-12-08T12:15:05+00:00", happened: "down", level: 3, look_seconds: 0.1, automation_timing: "full", watching: "once a second while quiet", outline: "off", seconds_per_hour: 21.4, budget_used_percent: 107 },
    { at_utc: "2026-12-08T13:00:05+00:00", happened: "up", level: 0, look_seconds: 0.1, automation_timing: "full", seconds_per_hour: 9.1, budget_used_percent: 45 }]; } } }));
  await settle();
  const outlined = [...root.querySelectorAll(".details table")[1].querySelectorAll("tbody tr")];
  check("The stall outline at each step, in words", outlined.length === 3
    && text(outlined[0].children[5]) === "Sampled" && text(outlined[1].children[5]) === "Off"
    && text(outlined[2].children[5]) === "Each step timed", outlined.map((r) => text(r)));

  console.log("From the Stalls list");
  opened = await open("full");
  ({ root } = opened);
  const cleared = stallRows(root).find((r) => text(r).includes("garbage collection 0"));
  check("Garbage collection said beside its stall", cleared && text(cleared).includes("garbage collection 0.58 s"), cleared && text(cleared));
  const time = stallRows(root)[0].querySelector("td.time a");
  check("A stall's time opens Details", time && time.getAttribute("href").startsWith("/latency-sentinel/details?stall="));
  time.click();
  await settle();
  await settle();
  check("Pressed: that stall on Details", text(root.querySelector(".details h2")).startsWith("Stall at") && root.querySelector(".details .summary") && text(root.querySelector(".details .summary")) === "Asked for from the Stalls list.");
  // The newest stall is work piling up: whose work was waiting, not where
  // Home Assistant was held (rule LOOP-12).
  const pileKv = Object.fromEntries([...root.querySelectorAll(".details table.kv tr")].map((tr) => [text(tr.children[0]), text(tr.children[1])]));
  check("A pile-up says how much work was waiting", pileKv["Work Piling Up"] === "447 pieces of work waiting their turn at most", pileKv);
  check("A pile-up names whose work was waiting most", pileKv["Most Work Waiting From"] === "MQTT", pileKv);
  check("A pile-up lists whose work was waiting, most first, Python's own and a library's named",
    [...root.querySelectorAll(".details ol.owners li")].map(text).join("|") === "MQTT: 412|Python's own event loop: 30|aiohttp library: 5",
    [...root.querySelectorAll(".details ol.owners li")].map(text));
  // Owners are names, not code: ordinary type, never the code style of
  // the list of where Home Assistant was held.
  const ownersRule = [...root.querySelectorAll("style")].map((s) => s.textContent).join("\n").match(/ol\.owners\s*\{([^}]*)\}/);
  check("Whose work was waiting is in ordinary type",
    root.querySelectorAll(".details ol.where").length === 0 && ownersRule && !/font-family/.test(ownersRule[1]),
    ownersRule && ownersRule[1]);
  check("A pile-up does not claim a place Home Assistant was held", !text(root.querySelector(".details")).includes("Where Home Assistant Was Held"));
  // A wait for the workers on Details: whose jobs held the workers, said
  // not to be a stall (rule LOOP-13).
  opened = await open("full");
  ({ root } = opened);
  const busyRow = rows(root).find((r) => r.querySelector("td.what.g-workers"));
  check("A wait for the workers is a line in the list", Boolean(busyRow));
  if (busyRow) busyRow.querySelector("td.what a").click();
  await settle();
  await settle();
  const busyKv = Object.fromEntries([...root.querySelectorAll(".details table.kv tr")].map((tr) => [text(tr.children[0]), text(tr.children[1])]));
  check("A wait for the workers is titled as one", text(root.querySelector(".details h2")).startsWith("Workers Busy at"), text(root.querySelector(".details h2")));
  check("It names the integration with most busy workers, and how many jobs waited",
    busyKv["Most Workers Busy With"] === "Zigbee Home Automation" && busyKv["Jobs Waiting"] === "12 jobs waiting for a worker at most", busyKv);
  check("It lists whose jobs held the workers, in ordinary type",
    [...root.querySelectorAll(".details ol.owners li")].map(text).join("|") === "Zigbee Home Automation: 40|Google Drive: 20|Not known: 4",
    [...root.querySelectorAll(".details ol.owners li")].map(text));
  check("It says it is not counted as a stall", text(root.querySelector(".details .note")).includes("not counted as a stall or as time held up"));
  ({ root } = await open("full", { route: at("/details"), change: { stall: () => { throw Object.assign(new Error("gone"), { code: "not_found" }); } } }));
  await settle();
  check("A stall no longer kept: said", text(root.querySelector(".details")).includes("That stall is no longer kept."));

  console.log("Lines coloured by group, with a key");
  // Each line's colour names its group, and the key names each colour
  // shown (rule DASH-19).
  ({ root } = await open("full"));
  const lineRows = rows(root).filter((r) => r.classList.contains("event"));
  const groupsShown = [...new Set(lineRows.map((r) => [...r.querySelector("td.what").classList].find((c) => c.startsWith("g-"))))];
  check("Every line has a group's colour", lineRows.every((r) => [...r.querySelector("td.what").classList].some((c) => c.startsWith("g-"))));
  const keyNames = [...root.querySelectorAll(".key span")].map(text);
  check("The key names each group shown, in its order",
    keyNames.join("|") === "Home Assistant|Integrations|Problems|Backups|Database|Updates|Commands|Worker Threads Busy"
    && groupsShown.length === keyNames.length, [keyNames, groupsShown]);
  const lineOf = (words) => lineRows.find((r) => text(r.children[2]).startsWith(words));
  const zhaStall = rows(root).find((r) => !r.classList.contains("event") && text(r.children[2] || r).startsWith("Zigbee Home Automation"));
  check("A stall says what the integration was doing, after its name (rule DASH-06)",
    zhaStall && zhaStall.querySelector(".doing") && text(zhaStall.querySelector(".doing")) === "update data", zhaStall && text(zhaStall));
  const recorder = lineOf("History ");
  check("The recorder behind: how far, how long, how many waiting, and why, as a Database line",
    recorder && text(recorder.children[2]) === "History 6.62 s behind for 1 min 10 s, 8,400 writes waiting, while a backup held the database"
    && recorder.children[2].classList.contains("g-database"), recorder && text(recorder.children[2]));
  check("A failure is a Problems line, a reload an Integrations line, Home Assistant's update its own",
    lineOf("Zigbee Home Automation failed").children[2].classList.contains("g-problems")
    && lineOf("Automation reloaded").children[2].classList.contains("g-integrations")
    && lineOf("Home Assistant updated").children[2].classList.contains("g-home_assistant"));
  const failing = lineOf("Zigbee Home Automation could not update");
  const working = lineOf("Zigbee Home Automation updating");
  check("Updates failing and working again, in words, as Updates lines",
    failing && text(failing.children[2]) === "Zigbee Home Automation could not update switch.porch_light"
    && working && text(working.children[2]) === "Zigbee Home Automation updating switch.porch_light again, after 144 failures over 23 h 50 min"
    && failing.children[2].classList.contains("g-updates") && working.children[2].classList.contains("g-updates"),
    [failing && text(failing.children[2]), working && text(working.children[2])]);
  // An outage Device Sentinel announced, and its end (rule LOOP-20).
  const down = lineOf("Zigbee2MQTT bridge down");
  const back = lineOf("Zigbee2MQTT bridge back");
  check("Device Sentinel's outage and its end, in words, as Problems lines",
    down && text(down.children[2]) === "Zigbee2MQTT bridge down, 12 devices (Device Sentinel)"
    && back && text(back.children[2]) === "Zigbee2MQTT bridge back after 1 min 35 s, 12 devices (Device Sentinel)"
    && down.children[2].classList.contains("g-problems"), [down && text(down.children[2]), back && text(back.children[2])]);
  const command = lineOf("Command to ");
  check("A command Home Assistant held, in words, as a Commands line",
    command && text(command.children[2]) === "Command to light.porch from automation.porch_lights took 2.30 s: "
      + "0.10 s in Home Assistant, 2.20 s waiting for Zigbee Home Automation, up to 0.40 s of it held by Philips Hue"
      + " (on Porch light), reading the data it received; felt everywhere"
    && command.children[2].classList.contains("g-commands"), command && text(command.children[2]));
  // Each group keeps its own colour, told apart side by side
  // (rule DASH-19).
  const styles = [...root.querySelectorAll("style")].map((s) => s.textContent).join("\n");
  const lineColour = (group) => (styles.match(new RegExp(`\\.g-${group}\\s*\\{\\s*--line:\\s*([^;]+);`)) || [])[1];
  const colours = Object.fromEntries(["home_assistant", "integrations", "problems", "backups", "database", "updates", "commands", "workers"]
    .map((g) => [g, lineColour(g)]));
  check("Each group's own colour, fixed: blue, deep orange, brown, green, teal, pink, amber, purple",
    colours.home_assistant === "#039be5" && colours.integrations === "#ff5722" && colours.problems === "#795548"
    && colours.backups === "#43a047" && colours.database === "#009688" && colours.updates === "#e91e63"
    && colours.commands === "#ffc107" && colours.workers === "#9c27b0", colours);
  // A theme sets its own colours; none of the groups' may come from it.
  check("No group's colour comes from the theme", Object.values(colours).every((c) => c && !c.includes("var(")), colours);
  check("No two groups share a colour", new Set(Object.values(colours)).size === 8, colours);
  await choose(root, "What Was Running", "Lines: Database");
  check("A group chosen: only its lines", rows(root).length === 1 && text(rows(root)[0].children[2]).startsWith("History "),
    rows(root).map((r) => text(r.children[2])));
  check("The key names only that group", [...root.querySelectorAll(".key span")].map(text).join("|") === "Database");

  console.log("What a stall was working on");
  ({ root } = await open("full"));
  const porch = stallRows(root).find((r) => text(r).includes("on Porch light"));
  check("An entity by its name beside its stall, its ID when pointed at",
    porch && porch.querySelector(".tag.working").title === "light.porch", porch && text(porch));
  const scriptRow = stallRows(root).find((r) => text(r).includes("on script.morning"));
  check("A service call by its domain and service", scriptRow !== undefined);
  check("Only where one was found", stallRows(root).filter((r) => r.querySelector(".tag.working")).length === 2);
  porch.querySelector("td.time a").click();
  await settle();
  await settle();
  const workingKv = Object.fromEntries([...root.querySelectorAll(".details table.kv tr")].map((tr) => [text(tr.children[0]), text(tr.children[1])]));
  check("On Details: Working On, with its entity ID", workingKv["Working On"] === "Porch lightlight.porch", workingKv);
  ({ root } = await open("full", { change: { today: (r) => { r.rows = r.rows.map((row) => row.slice(0, 10)); delete r.working_on; } } }));
  check("An older reply with no names: drawn without them", stallRows(root).length > 0 && root.querySelector(".tag.working") === null);

  console.log("During a backup");
  ({ root } = await open("full"));
  const backedUp = stallRows(root).find((r) => r.querySelector(".tag.backup"));
  check("A stall marked during a backup to open", backedUp !== undefined);
  if (backedUp) backedUp.querySelector("td.time a").click();
  await settle();
  await settle();
  const backupKv = Object.fromEntries([...root.querySelectorAll(".details table.kv tr")].map((tr) => [text(tr.children[0]), text(tr.children[1])]));
  check("On Details: during a backup", backupKv["During a Backup"] === "Yes: one of Home Assistant's own backups was running", backupKv);

  console.log("Why, and what was felt");
  ({ root } = await open("full"));
  const feltFigure = [...root.querySelectorAll(".figure")].find((f) => text(f.querySelector(".label")) === "Felt by Someone");
  check("Felt by someone: a figure, at a switch and everywhere", feltFigure && text(feltFigure.querySelector(".value")) === "2"
    && text(feltFigure.querySelector(".sub")) === "1 at a switch, 1 everywhere"
    && feltFigure.querySelector(".value").classList.contains("over"), feltFigure && text(feltFigure));
  ({ root } = await open("empty"));
  const noneFelt = [...root.querySelectorAll(".figure")].find((f) => text(f.querySelector(".label")) === "Felt by Someone");
  check("Nothing felt: said", noneFelt && text(noneFelt.querySelector(".value")) === "None"
    && text(noneFelt.querySelector(".sub")) === "No command or automation someone waited on was held");
  ({ root } = await open("full", { change: { today: (r) => {
    r.automations = ["Hall", "Porch", "Kitchen", "Garage", "Attic"];
    r.automation_entities = r.automations.map((n) => `automation.${n.toLowerCase()}`);
    r.rows = r.rows.map((row, i) => (i === 0 ? [...row.slice(0, 5), [0, 1, 2, 3, 4], ...row.slice(6)] : row));
  } } }));
  const many = stallRows(root)[0];
  check("Many runs: the first three named, the rest counted", many && text(many).includes("during Hall, Porch, Kitchen and 2 more")
    && !text(many).includes("Garage"), many && text(many));
  ({ root } = await open("full", { change: { today: (r) => {
    r.whys = ["starting a process"];
    // The first row not a pile-up, and the second a pile-up with the same reason.
    r.rows = r.rows.map((row, i) => (i === 0 ? [...row.slice(0, 7), 0, ...row.slice(8, 11), 0]
      : i === 1 ? [...row.slice(0, 7), 12, 0, ...row.slice(9, 11), 0] : row));
  } } }));
  const firstRow = stallRows(root)[0];
  check("A pile-up's reason is not said twice", stallRows(root)[1] && !stallRows(root)[1].querySelector(".why")
    && text(stallRows(root)[1]).includes("work piling up, 12 waiting"), stallRows(root)[1] && text(stallRows(root)[1]));
  check("Why beside the stall", firstRow && firstRow.querySelector(".why") && text(firstRow.querySelector(".why")) === "starting a process",
    firstRow && text(firstRow));
  ({ root } = await open("full", { route: at("/details"), change: { stall: (r) => { r.why = "starting a process"; } } }));
  await settle();
  const whyKv = Object.fromEntries([...root.querySelectorAll(".details table.kv tr")].map((tr) => [text(tr.children[0]), text(tr.children[1])]));
  check("On Details: Why", whyKv.Why === "starting a process", whyKv);
  ({ root } = await open("full", { route: at("/automations") }));
  await settle();
  const heldRun = [...root.querySelectorAll(".autos tr.run")].find((tr) => text(tr).includes("felt at a switch"));
  check("A held run someone waited on: felt", heldRun && heldRun.querySelector(".tag.felt.mid") !== null, heldRun && text(heldRun));
  heldRun.querySelector("button.opener").click();
  await settle();
  const partsText = text(root.querySelector(".autos tr.runparts"));
  check("Opened: what set it off", partsText.includes("Set off by state of binary_sensor.porch_motion"), partsText);
  check("Opened: what held it, on what, why and at which step",
    partsText.includes("Held By") && partsText.includes("Philips Hue (on Porch light), reading the data it received")
    && partsText.includes("action/1 light.turn_on"), partsText);

  console.log("Each step inside a stall");
  // The outline on Details, each dot joined to its parent's by a line
  // (rule CAUSE-11).
  const stallOf = async (seconds) => {
    const opened = await open("full");
    const row = stallRows(opened.root).find((r) => text(r.children[1]) === seconds);
    row.querySelector("td.time a").click();
    await settle();
    await settle();
    return opened.root;
  };
  root = await stallOf("1.42 s");
  let outline = root.querySelector(".details .outline");
  let orows = outline ? [...outline.querySelectorAll(".orow")] : [];
  check("Headed, and said to be each step timed", text(root.querySelector(".details")).includes("Each Step Inside It")
    && text(root.querySelector(".details .outline").previousElementSibling.querySelector("strong")) === "Each step timed.");
  check("The stall at the top, then its steps, its own code last",
    orows.map((r) => text(r.querySelector(".olabel"))).join("|")
    === "U.S. Geological Survey Earthquake Hazards (USGS)|State saved: Quake near Springfieldgeo_location.quake_1|Template rendered for Quakes nearbysensor.quakes_nearby"
    + "|State saved: geo_location.quake_2|Template rendered for Quakes nearbysensor.quakes_nearby|State saved: Quakes nearbysensor.quakes_nearby"
    + "|Its own code", orows.map((r) => text(r.querySelector(".olabel"))));
  check("Each with its time", orows.map((r) => text(r.querySelector(".num"))).join() === "1.42 s,620 ms,550 ms,310 ms,270 ms,20 ms,490 ms",
    orows.map((r) => text(r.querySelector(".num"))));
  check("Each indented by its depth", orows.map((r) => parseInt(r.querySelector(".olabel").style.paddingLeft, 10)).join() === "22,42,62,42,62,82,42",
    orows.map((r) => r.querySelector(".olabel").style.paddingLeft));
  const svg = outline && outline.querySelector("svg.lines");
  const paths = svg ? [...svg.querySelectorAll("path")].map((p) => p.getAttribute("d")) : [];
  check("A dot for every step", svg && svg.querySelectorAll("circle").length === orows.length);
  check("A line from each step's parent's dot to its own, unbroken",
    paths.join("|") === "M10 13 V39 H30|M30 39 V65 H50|M10 13 V91 H30|M30 91 V117 H50|M50 117 V143 H70|M10 13 V169 H30", paths);
  check("Bars against the whole stall", orows[0].querySelector(".obar > div").style.width === "100%"
    && orows[1].querySelector(".obar > div").className === "part-state" && orows[2].querySelector(".obar > div").className === "part-template");
  root = await stallOf("1.00 s");
  outline = root.querySelector(".details .outline");
  orows = outline ? [...outline.querySelectorAll(".orow")] : [];
  check("Sampled: said, with what not attributed means", text(outline.previousElementSibling).startsWith("Sampled. What Home Assistant was running was read every 10 ms")
    && text(outline.previousElementSibling).includes("Not attributed\u201d is the time before the stall was first seen"), text(outline && outline.previousElementSibling));
  check("Sampled: not attributed first, set apart", orows[1].classList.contains("unseen") && text(orows[1].querySelector(".olabel")) === "Not attributed"
    && outline.querySelector("svg circle.unseen") !== null);
  check("A trigger's template by its kind", text(orows[3].querySelector(".olabel")) === "Template rendered for a template trigger");
  check("A step of a few milliseconds to a tenth of one", text(orows[6].querySelector(".num")) === "2.2 ms", text(orows[6]));
  const partCss = [...root.querySelectorAll("style")].map((node) => node.textContent).join("\n");
  const partColours = ["template", "state", "automation", "garbage", "own", "unseen"].map((part) => (partCss.match(new RegExp(`--ls-${part}: (#[0-9a-f]{6})`)) || [])[1]);
  check("The parts' own colours, none from the theme and no two the same", partColours.every(Boolean) && new Set(partColours).size === 6
    && !/\.part-(template|state) \{ background: var\(--(primary|accent)-color/.test(partCss), partColours);
  check("An automation by its name, a script step with its automation", text(orows[4].querySelector(".olabel")) === "Automation set off: Quake alertautomation.quake_alert"
    && text(orows[5].querySelector(".olabel")) === "Script step: Quake alert, step 2: notify.mobile_app_phone"
    && orows[5].querySelector(".obar > div").className === "part-automation", [4, 5].map((i) => text(orows[i])));
  check("Python's garbage collection a row of its own", text(orows[7].querySelector(".olabel")) === "Python's garbage collection"
    && orows[7].querySelector(".obar > div").className === "part-garbage", text(orows[7]));
  check("The steps not listed in one row: how many, of what", text(orows[8].querySelector(".olabel")) === "1,204 more: states saved"
    && text(orows[8].querySelector(".num")) === "30 ms" && orows[8].querySelector(".obar > div").className === "part-state", text(orows[8]));
  console.log("How it looks");
  check("Back and Forward are not laid out as a run's steps are", !/^\s*\.step \{/m.test(partCss) && partCss.includes(".steps .step {"));
  check("A menu is never see-through", (partCss.match(/background: var\(--ls-solid\)/g) || []).length === 2 && partCss.includes("var(--primary-background-color, #fff); }"));
  check("Words in a table's cell sit where its numbers do", partCss.includes("td .muted { padding: 0; }"));
  check("Details' facts end with no half a line", partCss.includes("table.kv tr:last-child th { border-bottom: 0; }"));
  check("On a phone what was running goes under its time", /max-width: 600px[\s\S]*table\.stalls tr > :nth-child\(3\) \{ grid-column: 1 \/ -1/.test(partCss));
  ({ root } = await open("full"));
  check("The stalls' own table", root.querySelector("table.stalls tbody td.num") !== null);
  ({ root } = await open("full", { route: at("/causes"), change: { today: (r) => { r.stalls = 3239; } } }));
  check("Thousands with their comma on Causes, as on Stalls", text(root.querySelector(".causes .summary")).startsWith("Today: 3,239 stalls,"), text(root.querySelector(".causes .summary")));
  ({ root } = await open("full", { route: at("/automations"), change: { automations: (r) => {
    r.runs[0].delayed_by = ["Many sources"];
    r.runs[0].slowest_steps[1] = { ...r.runs[0].slowest_steps[1], kind: "condition", path: "action/0/if/condition/0" };
  } } }));
  await settle();
  const manyRun = root.querySelector(".autos tr.run");
  check("Held up by many sources, no capital in mid-sentence", text(manyRun).includes("held up by many sources"), text(manyRun));
  manyRun.querySelector("button.opener").click();
  await settle();
  check("A condition called one", text(root.querySelector(".autos tr.runparts")).includes("A condition"), text(root.querySelector(".autos tr.runparts")));
  for (const [runs, words] of [[1, "1 held up by its own previous run."], [2, "2 held up by their own previous run."]]) {
    ({ root } = await open("full", { route: at("/automations"), change: { automations: (r) => {
      r.queued_runs = runs;
      r.runs[0].delayed_by = [];
      r.runs[0].delaying = [];
      r.runs[0].queued_seconds = 4.08;
      r.runs[0].stages.waiting_for_its_previous_run = 4.08;
      r.runs[0].slowest_steps[0] = { path: "", kind: "queued", seconds: 4.08, at_most: false };
    } } }));
    await settle();
    check(`Runs held up by their own previous run counted: ${runs}`, text(root.querySelector(".autos .summary")).endsWith(`, ${words}`), text(root.querySelector(".autos .summary")));
  }
  const inLine = root.querySelector(".autos tr.run");
  check("A run that waited in line says so", text(inLine).includes("waited 4.08 s for its own previous run"), text(inLine));
  inLine.querySelector("button.opener").click();
  await settle();
  const inLineParts = root.querySelector(".autos tr.runparts");
  check("The wait among its steps, with no path", [...inLineParts.querySelectorAll(".step")].some((s) => text(s) === "4.08 s Waiting for its own previous run" || text(s) === "4.08 sWaiting for its own previous run"), text(inLineParts));
  check("The wait among its stages", [...inLineParts.querySelectorAll(".stage")].some((s) => text(s).startsWith("Waiting for its own previous run") && text(s).endsWith("4.08 s")), text(inLineParts));
  root = await stallOf("0.49 s");
  check("A stall with no steps recorded: said", root.querySelector(".details .outline") === null
    && text(root.querySelector(".details")).includes("No steps were recorded for this stall."));

  console.log("A stall named for garbage collection");
  // Whose code was running is said beside it, not blamed, and Details
  // says what a collection is (rule CAUSE-08).
  const collected = (r) => {
    r.causes.push({ name: "Python, garbage collection", kind: "python" });
    r.came_upon = ["ESPHome"];
    r.rows = r.rows.map((row, i) => (i === 0 ? [row[0], 2.4, 0, r.causes.length - 1, -1, [], 2.2, 0, 0, -1, -1, -1, 0, 0] : row));
  };
  ({ root } = await open("full", { change: { today: collected } }));
  const collectedRow = text(stallRows(root)[0]);
  check("Whose code was running beside it, the collection said once", collectedRow.includes("Python, garbage collection")
    && collectedRow.includes("while ESPHome was running") && !collectedRow.includes("garbage collection 2.20 s"), collectedRow);
  const collectedStall = (r) => Object.assign(r, {
    cause: "Python, garbage collection", kind: "python", came_upon: "ESPHome", seconds: 2.4, cleared_seconds: 2.2, library: null,
    waiting_peak: null, waiting_owners: [], seen_by: "watchdog", why: null, working_on: null,
    outline: { mode: "timed", own_seconds: 0.1, steps: [
      { depth: 0, kind: "state", name: "Porch", id: "light.porch", seconds: 0.1 },
      { depth: 0, kind: "garbage collection", name: null, id: null, seconds: 2.2 }] },
  });
  opened = await open("full", { route: at("/details"), change: { stall: collectedStall } });
  ({ root } = opened);
  await settle();
  const collectedDetails = text(root.querySelector(".details"));
  const collectedKv = Object.fromEntries([...root.querySelectorAll(".details table.kv tr")].map((tr) => [text(tr.children[0]), text(tr.children[1])]));
  check("On Details: whose code was running, and how much was collection", collectedKv["Whose Code Was Running"] === "ESPHome"
    && collectedKv["Garbage Collection Inside It"] === "2.20 s, most of the stall, so it is the cause", collectedKv);
  check("What garbage collection is, and that ESPHome is not at fault", collectedDetails.includes("What Garbage Collection Is")
    && collectedDetails.includes("does not make it ESPHome's fault"), collectedDetails);
  check("Its page in the wiki", [...root.querySelectorAll(".details h3 a.wiki")][0].getAttribute("href").endsWith("/wiki/Garbage-Collection"));
  check("The code's own time by its name", [...root.querySelectorAll(".details .orow .olabel")].map(text).at(-1) === "ESPHome's own code");
  ({ root } = await open("full", { route: at("/details") }));
  await settle();
  check("Not said on any other stall", !text(root.querySelector(".details")).includes("What Garbage Collection Is"));
  check("Nothing raised", opened.errors.length === 0, opened.errors);

  console.log("Events while a chip is set");
  ({ root } = await open("full"));
  const events = () => rows(root).filter((r) => r.classList.contains("event")).length;
  check("With no chip: events among the stalls", events() > 0);
  await choose(root, "Kind", "Integration");
  check("A chip set: stalls only", events() === 0 && stallRows(root).length > 0);

  finish();
})();
