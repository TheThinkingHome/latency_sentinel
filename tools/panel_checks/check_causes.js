// File: tools/panel_checks/check_causes.js, Version: 0.1.1 (2026-12-25)
// Panel checks: Causes (rule DASH-13). Each cause in the
// period with its stalls, those while starting, its time held up and its
// share of it, its longest and typical stall, largest share first. The
// period chip changes it. A cause's name opens Stalls on that cause.
// Run with: node check_causes.js [path/to/panel.js]
const { check, open, text, stallRows, chip, choose, periodOf, settle, finish } = require("./panel_harness");

const AT = { prefix: "/latency-sentinel", path: "/causes" };
const causeRows = (root) => [...root.querySelectorAll(".causes tbody tr")];
const name = (row) => text(row.querySelector("a.cause"));
const share = (row) => Number(text(row.querySelector(".pct")).replace(/[<%]/g, ""));
const selected = (root) => [...root.querySelectorAll(".tab")].filter((tab) => tab.getAttribute("aria-selected") === "true").map((tab) => text(tab));

(async () => {
  console.log("The causes");
  let opened = await open("full", { route: AT });
  let { root } = opened;
  const today = periodOf("full");
  const list = causeRows(root);
  check("A row for each cause", list.length === today.by_cause.length && list.length > 0, list.length);
  check("In the server's order", list.every((row, i) => name(row) === today.causes[today.by_cause[i].cause].name), list.map(name));
  check("Largest share first", list.every((row, i) => i === 0 || share(list[i - 1]) >= share(row)), list.map(share));
  check("Headed as the Stalls list is", [...root.querySelectorAll(".causes th")].map(text).join("|") === "What Was Running|Stalls|Time Held Up|Share|Longest|Typical|Where the Time Went");
  const top = today.by_cause[0];
  const first = list[0].children;
  check("Its stalls", text(first[1]) === String(top.stalls));
  check("Its time held up, longest and typical", /^\d[\d.,]* s$/.test(text(first[2])) && /^\d[\d.,]* s$/.test(text(first[4])) && /^\d[\d.,]* s$/.test(text(first[5])), [text(first[2]), text(first[4]), text(first[5])]);
  const shares = list.map(share);
  check("Shares add up to the whole", Math.abs(shares.reduce((a, b) => a + b, 0) - 100) <= list.length, shares);
  check("Summed time is the period's", Math.abs(today.by_cause.reduce((a, row) => a + row.held_seconds, 0) - today.held_seconds) < 0.01);
  const starting = today.by_cause.findIndex((row) => row.start_up_stalls > 0);
  const withOthers = today.by_cause.findIndex((row) => row.start_up_stalls > 0 && row.stalls > 0);
  check("While starting, beside the name", starting >= 0 && withOthers >= 0
    && text(list[withOthers].querySelector(".tag")) === `and ${today.by_cause[withOthers].start_up_stalls} while starting`);
  // How many of a cause's stalls fell in a backup (rule DASH-21).
  const backedUp = today.by_cause.findIndex((row) => row.during_backups > 0);
  check("During backups, beside the name", backedUp >= 0 && list[backedUp].querySelector(".tag.backup") !== null
    && /^(all|\d+) during backups$/.test(text(list[backedUp].querySelector(".tag.backup"))),
  backedUp >= 0 && text(list[backedUp]));
  check("Not beside a cause with none", list.filter((row) => row.querySelector(".tag.backup")).length
    === today.by_cause.filter((row) => row.during_backups > 0).length);
  const onlyStarting = today.by_cause.findIndex((row) => row.stalls === 0);
  check("The house has a cause seen only while starting", onlyStarting >= 0);
  if (onlyStarting >= 0) {
    const cells = [...list[onlyStarting].children];
    check("Only while starting: said once, not a row of zeros", cells.length === 2
      && text(cells[1]) === "Only while Home Assistant was starting" && cells[1].getAttribute("colspan") === "6"
      && text(list[onlyStarting].querySelector(".tag")) === `${today.by_cause[onlyStarting].start_up_stalls} while starting`, cells.map(text));
  }
  const longest = list.findIndex((row) => row.children[4].classList.contains("long"));
  check("Longest coloured as in Stalls", longest >= 0 || today.by_cause.every((row) => row.longest_seconds < 1));
  check("The period said above", text(root.querySelector(".causes .summary")).startsWith(`Today: ${today.stalls} stalls`), text(root.querySelector(".causes .summary")));
  // Where each cause's time went, from its stalls with steps recorded
  // (rule DASH-13).
  const splitAt = today.by_cause.findIndex((row) => row.split);
  check("The house has a cause with steps recorded", splitAt >= 0);
  if (splitAt >= 0) {
    const cell = list[splitAt].querySelector("td.split");
    const pieces = [...cell.querySelectorAll(".splitbar > div")];
    const widths = pieces.map((p) => parseFloat(p.style.width));
    check("Its time split into parts that make the whole", pieces.length >= 3 && Math.abs(widths.reduce((a, b) => a + b, 0) - 100) < 0.5, widths);
    check("Python's garbage collection a part of its own", pieces.some((p) => p.className === "part-garbage"), pieces.map((p) => p.className));
    check("Templates first, as the legend lists them", pieces[0].className === "part-template", pieces.map((p) => p.className));
    const row = today.by_cause[splitAt];
    check("In words, with how many of its stalls when not all", /^Templates \d+%, states saved \d+%, automations and scripts \d+%, (garbage collection \d+%, )?its own code \d+%(, not attributed \d+%)?; from 2 of \d+ stalls$/.test(text(cell.querySelector(".words")))
      && row.split.stalls < row.stalls, text(cell.querySelector(".words")));
  }
  {
    const { root: other } = await open("full", { route: { prefix: "/latency-sentinel", path: "/causes" }, change: { today: (r) => {
      const place = r.by_cause.findIndex((row) => row.split);
      r.causes[r.by_cause[place].cause] = { name: "Python, garbage collection", kind: "python" };
    } } });
    const words = [...other.querySelectorAll("td.split .words")].map(text);
    check("Garbage collection has no code of its own", words.length > 0 && words[0].includes("other code") && !words[0].includes("its own code"), words);
  }
  const without = today.by_cause.findIndex((row) => !row.split && row.stalls);
  check("A cause with no steps recorded: said", without >= 0 && text(list[without].querySelector("td.split")) === "No steps recorded");
  check("A legend for the parts", text(root.querySelector(".causes .legend")) === "Where the time went:TemplatesStates savedAutomations and scriptsGarbage collectionIts own codeNot attributed", text(root.querySelector(".causes .legend")));
  check("Nothing raised", opened.errors.length === 0, opened.errors);

  console.log("The period");
  await choose(root, "One Day", "Last 14 Days");
  const fortnight = periodOf("full", "last_14_days");
  check("The chip changes it", causeRows(root).length === fortnight.by_cause.length && opened.periods.at(-1) === "last_14_days");
  check("Still on this view", selected(root).join() === "Causes");

  console.log("A cause opens Stalls");
  opened = await open("full", { route: AT });
  ({ root } = opened);
  const pick = causeRows(root)[0];
  const cause = name(pick);
  pick.querySelector("a.cause").click();
  await settle();
  check("Stalls at its address", opened.navigated.at(-1) === "/latency-sentinel" && selected(root).join() === "Stalls");
  check("Only that cause listed", stallRows(root).length === Number(text(pick.children[1])) + (today.by_cause[0].start_up_stalls || 0)
    && stallRows(root).every((row) => text(row.children[2]).startsWith(cause)), stallRows(root).length);
  check("The chip names it", chip(root, cause.slice(0, 12)) !== undefined);

  console.log("Nothing yet");
  ({ root } = await open("empty", { route: AT }));
  check("A day with none: said", text(root.querySelector(".causes h2")) === "Causes" && text(root.querySelector(".causes p")) === "No stalls today." && root.querySelector(".causes table") === null);

  console.log("Printed");
  opened = await open("full", { route: AT });
  opened.root.querySelector(".toolbar button.print").click();
  await settle();
  const printed = opened.window.document.querySelector("iframe").contentDocument;
  check("Titled with the view", printed.title === "Latency Sentinel: Causes" && printed.querySelector(".causes table") !== null);

  finish();
})();
