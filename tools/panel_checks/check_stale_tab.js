// File: tools/panel_checks/check_stale_tab.js, Version: 0.0.5 (2026-12-08)
// Panel checks: a tab left open across an update (rule DASH-05). The
// server names the file it serves; a page that is not that file says
// "Latency Sentinel was updated" and offers a reload. A newer copy loaded
// into the same tab registers nothing, raises no error, and tells the
// running page.
// Run with: node check_stale_tab.js [path/to/panel.js]
const { check, open, newWindow, moduleSource, text, settle, finish } = require("./panel_harness");

const staleLine = (root) => [...root.querySelectorAll(".notice")].find((node) => text(node).startsWith("Latency Sentinel was updated"));

(async () => {
  console.log("The file served");
  let { root } = await open("full");
  check("The same file: no line", staleLine(root).hidden);
  ({ root } = await open("full", { served: "0123456789ab" }));
  check("Another file served: the line shows", !staleLine(root).hidden);
  check("With a Reload button", text(staleLine(root).querySelector("button")) === "Reload");
  ({ root } = await open("full", { served: null }));
  check("No file named: no line", staleLine(root).hidden);

  console.log("A newer copy loaded into the same tab");
  const tab = newWindow();
  ({ root } = await open("full", tab));
  check("Before: no line", staleLine(root).hidden);
  let thrown = null;
  try {
    tab.window.eval(moduleSource("ba9876543210"));
  } catch (err) {
    thrown = err.message;
  }
  await settle();
  check("No error from the second copy", thrown === null && tab.errors.length === 0, thrown || tab.errors);
  check("The element registered once", tab.window.customElements.get("latency-sentinel-panel") !== undefined);
  check("The running page offers a reload", !staleLine(root).hidden);

  finish();
})();
