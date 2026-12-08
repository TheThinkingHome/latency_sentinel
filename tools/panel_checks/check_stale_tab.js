// File: tools/panel_checks/check_stale_tab.js, Version: 0.0.5 (2026-12-08)
// Panel checks: a tab left open across an update (rule DASH-05). The
// server names the file it serves, in each status reply and to a tab that
// subscribes; a page that is not that file shows, at its top, "Latency
// Sentinel was updated" with a Reload button, glowing three times unless
// the viewer asked for less motion. It appears without Refresh when Home
// Assistant comes back after a restart and the tab subscribes again. A
// newer copy loaded into the same tab registers nothing, raises no error,
// and tells the running page. The subscription ends with the page.
// Run with: node check_stale_tab.js [path/to/panel.js]
const { check, open, newWindow, moduleSource, text, settle, finish } = require("./panel_harness");

const staleLine = (root) => [...root.querySelectorAll(".notice")].find((node) => text(node).startsWith("Latency Sentinel was updated"));
const { SOURCE } = require("./panel_harness");

(async () => {
  console.log("The file served");
  let { root } = await open("full");
  check("The same file: no line", staleLine(root).hidden);
  ({ root } = await open("full", { served: "0123456789ab" }));
  check("Another file served: the line shows", !staleLine(root).hidden);
  check("With a Reload button", text(staleLine(root).querySelector("button")) === "Reload");
  ({ root } = await open("full", { served: null }));
  check("No file named: no line", staleLine(root).hidden);

  console.log("Without pressing Refresh");
  let opened = await open("full");
  check("The page subscribes", opened.subscriptions.length === 1 && opened.subscriptions[0].message.type === "latency_sentinel/subscribe_changes");
  check("This file pushed: no banner", staleLine(opened.root).hidden);
  // Home Assistant restarts after an update; its frontend reconnects and
  // subscribes again, and the new server names the new file.
  opened.subscriptions[0].callback({ panel: "fedcba987654" });
  await settle();
  check("A new file pushed: the banner shows", !staleLine(opened.root).hidden);
  check("At the top of the page", opened.root.querySelector(".body").firstElementChild === staleLine(opened.root));
  check("Read out as a status", staleLine(opened.root).getAttribute("role") === "status");
  check("In the words Device Sentinel uses", text(staleLine(opened.root)).startsWith("Latency Sentinel was updated. Reload this page to use the new version."), text(staleLine(opened.root)));
  ({ root } = await open("full", { pushed: "fedcba987654" }));
  check("Pushed on subscribing: the banner shows at once", !staleLine(root).hidden);
  ({ root } = await open("full", { pushed: null }));
  check("Nothing named: no banner", staleLine(root).hidden);
  const awkward = await open("full", { fail: new Error("no subscriptions here") });
  check("A server that cannot subscribe: no error", awkward.errors.length === 0, awkward.errors);

  console.log("The glow");
  check("The banner glows", /\.updated \{[^}]*animation: ls-updated-glow 1\.2s ease-in-out 3;/.test(SOURCE));
  check("Three times, then still", /ls-updated-glow 1\.2s ease-in-out 3;/.test(SOURCE));
  check("Still for a viewer who asked for less motion", /prefers-reduced-motion: reduce\) \{ \.updated \{ animation: none; \} \}/.test(SOURCE));

  console.log("Leaving the page");
  opened = await open("full");
  opened.panel.remove();
  await settle();
  check("The subscription ends with the page", opened.subscriptions[0].ended);
  opened.window.document.body.append(opened.panel);
  opened.panel.hass = opened.panel._hass;
  await settle();
  check("Opened again, it subscribes again", opened.subscriptions.length === 2 && !opened.subscriptions[1].ended, opened.subscriptions.length);
  check("And draws again", opened.panel.shadowRoot.querySelector(".figures") !== null);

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
