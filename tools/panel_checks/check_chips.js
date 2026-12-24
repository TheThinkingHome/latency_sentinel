// File: tools/panel_checks/check_chips.js, Version: 0.1.0 (2026-12-24), build 3
// Panel checks: the three chips above today's list (rule DASH-06). Each
// choice counts the stalls it would list with the other chips as they
// are set; a choice with none is greyed; the list then says how many it
// shows, with Clear; a menu closes on Escape or a press elsewhere; and
// "During an Automation" says when timing was paused.
// Run with: node check_chips.js [path/to/panel.js]
const { check, open, text, stallRows, chip, menuItems, choose, settle, finish, payloads, periodOf } = require("./panel_harness");

const list = periodOf("full").list;
const count = (test) => list.filter(test).length;

(async () => {
  console.log("The chips");
  let { window, root } = await open("full");
  check("Three chips", ["Any Length", "Kind", "What Was Running"].every((words) => chip(root, words)));
  check("No count line while nothing is chosen", !root.querySelector(".shown"));

  console.log("Longer Than");
  chip(root, "Any Length").click();
  await settle();
  let items = menuItems(root);
  check("Choices: All, 0.3, 0.5, 1 s", items.map((item) => item.label).join("|") === "All|Longer Than 0.3 s|Longer Than 0.5 s|Longer Than 1 s", items.map((item) => item.label));
  check("All counts every stall", items[0].count === list.length, items[0].count);
  check("0.5 s counts 0.50 and longer", items[2].count === count((s) => s.seconds >= 0.5), items[2].count);
  check("1 s counts 1 s and longer", items[3].count === count((s) => s.seconds >= 1), items[3].count);
  check("All is the choice", items[0].chosen);
  items[2].button.click();
  await settle();
  check("The chip names the choice", text(chip(root, "Longer Than")).startsWith("Longer Than 0.5 s"));
  check("The chip shows it is set", chip(root, "Longer Than").classList.contains("set"));
  check("The list keeps only those", stallRows(root).length === count((s) => s.seconds >= 0.5), stallRows(root).length);
  const startingKept = count((s) => s.seconds >= 0.5 && s.during_start_up && !s.workers);
  const busyKept = count((s) => s.seconds >= 0.5 && s.workers);
  check("The house's list has a wait for the workers over 0.5 s", busyKept === 1, busyKept);
  // A wait for the workers is listed, but is not a stall (rule LOOP-13).
  check("The count line, with the waits for the workers and those while starting", text(root.querySelector(".list .summary"))
    === `${count((s) => s.seconds >= 0.5)} of ${list.length} listed, ${busyKept} wait for busy workers, ${startingKept ? `${startingKept} while Home Assistant started, ` : ""}newest first.`,
  text(root.querySelector(".list .summary")));

  console.log("Kind, counted with Longer Than set");
  chip(root, "Kind").click();
  await settle();
  items = menuItems(root);
  const kinds = Object.fromEntries(items.map((item) => [item.label, item]));
  check("Ten kinds and All, Workers Busy among them", items.length === 11 && items.some((item) => item.label === "Workers Busy"), items.map((item) => item.label));
  check("Workers Busy counted over 0.5 s, and not as work piling up", kinds["Workers Busy"].count === busyKept
    && kinds["Work Piling Up"].count === count((s) => s.seconds >= 0.5 && s.waiting > 0 && !s.workers), [kinds["Workers Busy"].count, kinds["Work Piling Up"].count]);
  check("Integration counted over 0.5 s", kinds.Integration.count === count((s) => s.seconds >= 0.5 && s.kind === "integration"), kinds.Integration.count);
  check("While starting counted over 0.5 s", kinds["While Starting"].count === count((s) => s.seconds >= 0.5 && s.during_start_up), kinds["While Starting"].count);
  check("A kind with none over 0.5 s is greyed", kinds["Not Known"].count === 0 && kinds["Not Known"].disabled, kinds["Not Known"]);
  check("A kind with some is not", !kinds.Integration.disabled);
  kinds["Python, Garbage Collection"].button.click();
  await settle();
  check("Both chips narrow the list", stallRows(root).length === count((s) => s.seconds >= 0.5 && s.kind === "python"), stallRows(root).length);

  console.log("Clear");
  chip(root, "Clear").click();
  await settle();
  check("Clear brings every stall back", stallRows(root).length === list.length, stallRows(root).length);
  check("Clear leaves no chip set", root.querySelectorAll("button.chip.set").length === 0);
  check("Clear: the line counts every stall", !text(root.querySelector(".list .summary")).includes(" of "), text(root.querySelector(".list .summary")));

  console.log("What Was Running");
  chip(root, "What Was Running").click();
  await settle();
  items = menuItems(root);
  // The causes, then the groups of lines (rule DASH-19).
  const causes = items.slice(1).filter((item) => !item.label.startsWith("Lines: "));
  const groups = items.filter((item) => item.label.startsWith("Lines: "));
  check("After the causes, each group of lines there is, in the key's order",
    groups.map((item) => item.label).join("|")
      === "Lines: Home Assistant|Lines: Integrations|Lines: Problems|Lines: Backups|Lines: Database|Lines: Updates|Lines: Commands|Lines: Worker Threads Busy",
    groups.map((item) => [item.label, item.count]));
  check("A wait for the workers is no cause's", !causes.some((item) => item.label === "Zigbee Home Automation" && item.count > 1),
    causes.map((item) => [item.label, item.count]));
  check("Largest first", causes.every((item, i) => i === 0 || causes[i - 1].count >= item.count), causes.map((item) => [item.label, item.count]));
  check("Each cause by its name", causes[0].label === "U.S. Geological Survey Earthquake Hazards (USGS)", causes[0].label);
  check("Only causes there are", causes.every((item) => item.count > 0));
  causes[0].button.click();
  await settle();
  check("The chip names the cause", text(chip(root, "U.S. Geological")).startsWith("U.S. Geological Survey"));
  check("Only that cause listed", stallRows(root).every((row) => text(row.children[2]).startsWith("U.S. Geological Survey")));
  await choose(root, "Any Length", "Longer Than 1 s");
  chip(root, "U.S. Geological").click();
  await settle();
  items = menuItems(root);
  check("A cause stays in its menu when another chip leaves it none",
    items.some((item) => item.label.startsWith("U.S.") && item.chosen), items.map((item) => [item.label, item.count]));
  chip(root, "Clear").click();
  await settle();

  console.log("Closing a menu");
  chip(root, "Kind").click();
  await settle();
  check("Open", root.querySelector(".chips .menu, .chip-box .menu") !== null);
  window.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape" }));
  await settle();
  check("Escape closes it", root.querySelector(".chips .menu, .chip-box .menu") === null);
  chip(root, "Kind").click();
  await settle();
  window.document.body.click();
  await settle();
  check("A press elsewhere closes it", root.querySelector(".chips .menu, .chip-box .menu") === null);
  chip(root, "Kind").click();
  await settle();
  chip(root, "Kind").click();
  await settle();
  check("Its own chip closes it", root.querySelector(".chips .menu, .chip-box .menu") === null);

  console.log("During an Automation");
  await choose(root, "Kind", "During an Automation");
  check("Only stalls in a run", stallRows(root).length === count((s) => s.automations.length > 0) && stallRows(root).length > 0, stallRows(root).length);
  check("No paused note on a day timing ran", !root.querySelector(".list .note"));
  ({ root } = await open("paused"));
  await choose(root, "Kind", "During an Automation");
  check("Paused timing is said", text(root.querySelector(".list .note")).startsWith("Automation timing was paused for part of today"), text(root.querySelector(".list .note")));
  await choose(root, "During an Automation", "Integration");
  check("Only with During an automation", !root.querySelector(".list .note"));

  console.log("Nothing matches");
  ({ root } = await open("full"));
  await choose(root, "Any Length", "Longer Than 1 s");
  chip(root, "Kind").click();
  await settle();
  const greyed = menuItems(root).find((item) => item.label === "Python, Garbage Collection");
  check("A choice that would list nothing cannot be pressed", greyed.disabled && greyed.count === 0, greyed);
  // A cause remembered from another day, that today has none of.
  const { newWindow } = require("./panel_harness");
  const fresh = newWindow();
  fresh.window.localStorage.setItem("latency_sentinel.today",
    JSON.stringify({ filters: { longer: 0, kind: "all", cause: "An integration since removed" }, sort: { by: "ended", dir: "desc" } }));
  ({ root } = await open("full", fresh));
  check("Said in words, with Clear", text(root.querySelector(".list")).includes("No stalls match. Press Clear to see them all."), text(root.querySelector(".list")));
  chip(root, "Clear").click();
  await settle();
  check("Clear brings them back", stallRows(root).length === list.length, stallRows(root).length);

  finish();
})();
