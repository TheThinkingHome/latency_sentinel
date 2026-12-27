# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tools/panel_checks/check_words_whole.py, Version: 0.1.5 (2026-12-27)
"""Words stay whole in the dashboard's tables on a phone (rule DASH-12).

jsdom lays nothing out, so this check runs the page in a real browser
(Chrome through Playwright) at phone widths, answering its calls with
the captured test house. In every table, each word of each heading and
cell must fit inside its column; a table too wide scrolls sideways
instead. The open tab must sit inside the tab row's view.

Run with: python3 check_words_whole.py [path/to/panel.js]
Needs Playwright and Google Chrome (or Chromium) on this machine.
"""

from __future__ import annotations

import functools
import http.server
import json
import pathlib
import shutil
import sys
import tempfile
import threading
import urllib.parse

from playwright.sync_api import sync_playwright

HERE = pathlib.Path(__file__).resolve().parent
PANEL = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else HERE.parents[1] / "custom_components" / "latency_sentinel" / "frontend" / "panel.js"
WIDTHS = (360, 390)
CHROME = next((p for p in ("/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser") if pathlib.Path(p).exists()), None)
LINE = "line"
VIEWS = (
    ("", "today"), ("", "last_7_days"), ("/causes", "today"), ("/causes", "last_14_days"),
    ("/when", "last_7_days"), ("/automations", "today"), ("/devices", "today"), ("/details", "today"),
    # A coloured line in full, a start with every integration slow to set
    # up (rule DASH-28).
    ("/details", LINE),
    ("/alerts", "today"),
    ("/settings", "today"),
)

PAGE = """<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<style>html,body{margin:0;background:#111;color:#e1e1e1;font-family:Roboto,Arial,sans-serif}
:root{--card-background-color:#1c1c1c;--primary-text-color:#e1e1e1;--secondary-text-color:#9b9b9b;--divider-color:#3a3a3a;--primary-color:#03a9f4}</style>
</head><body><script>customElements.define("ha-menu-button", class extends HTMLElement {});</script>
<script type="module">
const query = new URLSearchParams(location.search);
localStorage.setItem("latency_sentinel.today", JSON.stringify({ period: query.get("period") }));
await import("./panel.js");
const payloads = await (await fetch("payloads.json")).json();
const house = payloads.full;
const panel = document.createElement("latency-sentinel-panel");
document.body.append(panel);
panel.route = { prefix: "/latency-sentinel", path: query.get("p") };
panel.hass = {
  config: { time_zone: "America/Guayaquil", language: "en" },
  locale: { language: "en", time_format: "12" },
  callService: async () => {},
  connection: {
    subscribeMessage: async () => () => {},
    sendMessagePromise: async (message) => {
      if (message.type === "frontend/get_user_data") return { value: null };
      if (message.type === "latency_sentinel/status") return house.status;
      if (message.type === "latency_sentinel/automations") return JSON.parse(JSON.stringify(house.automations[message.period]));
      if (message.type === "latency_sentinel/stall") return JSON.parse(JSON.stringify(house.stalls[String(message.ended)]));
      if (message.type === "latency_sentinel/line") return JSON.parse(JSON.stringify(house.lines[message.at + "|" + message.kind]));
      if (message.type === "latency_sentinel/announcements") return JSON.parse(JSON.stringify(house.announcements));
      if (message.type === "latency_sentinel/settings") return JSON.parse(JSON.stringify(house.settings));
      if (message.type === "latency_sentinel/devices") return JSON.parse(JSON.stringify(house.devices[message.period]));
      if (message.type === "latency_sentinel/device_answers") {
        return JSON.parse(JSON.stringify(house.device_answers[message.period + "|" + message.device]));
      }
      const key = message.period === "day" ? "day:" + message.day : message.period;
      return JSON.parse(JSON.stringify(house.periods[key] || house.periods.today));
    },
  },
};
window.done = true;
</script></body></html>"""

MEASURE = """() => {
  const root = document.querySelector("latency-sentinel-panel").shadowRoot;
  const probe = document.createElement("span");
  root.append(probe);
  const broken = [];
  // Open each run, so its stages and steps are measured too.
  for (const opener of root.querySelectorAll(".pane .autos button.opener")) opener.click();
  const tables = root.querySelectorAll(".pane table");
  for (const table of tables) {
    for (const cell of table.querySelectorAll("th, td")) {
      // A cell the page hides on a phone, such as a header row, holds no words to break.
      if (!cell.getClientRects().length) continue;
      const cellStyle = getComputedStyle(cell);
      const room = cell.clientWidth - parseFloat(cellStyle.paddingLeft) - parseFloat(cellStyle.paddingRight);
      // Each piece of text in the cell, in its own font: a name and the
      // tags beside it are separate words even where no space parts them.
      const walker = document.createTreeWalker(cell, NodeFilter.SHOW_TEXT);
      for (let node = walker.nextNode(); node; node = walker.nextNode()) {
        const style = getComputedStyle(node.parentElement);
        probe.style.cssText = `position:absolute;visibility:hidden;white-space:nowrap;font-family:${style.fontFamily};font-size:${style.fontSize};font-weight:${style.fontWeight};font-style:${style.fontStyle};letter-spacing:${style.letterSpacing};text-transform:${style.textTransform}`;
        for (const word of node.textContent.split(/\\s+/)) {
          if (!word || word.length > 24) continue;
          probe.textContent = word;
          const need = probe.getBoundingClientRect().width;
          if (need > room + 0.5) broken.push(`${word} (${Math.round(need)} > ${Math.round(room)})`);
        }
      }
    }
  }
  probe.remove();
  const row = root.querySelector(".tabs");
  const open = root.querySelector('.tab[aria-selected="true"]');
  // The Settings page is not on the row, so no tab is open there (rule DASH-22).
  const tabInView = !open || open.offsetLeft >= row.scrollLeft && open.offsetLeft + open.offsetWidth <= row.scrollLeft + row.clientWidth + 1;
  const pageWide = document.documentElement.scrollWidth > window.innerWidth + 1;
  return [tables.length, broken, tabInView, pageWide];
}"""


class Quiet(http.server.SimpleHTTPRequestHandler):
    """Serves the page without a line for each request."""

    def log_message(self, *args: object) -> None:
        """Say nothing."""


def main() -> int:
    if CHROME is None:
        print("  SKIP  no Chrome or Chromium on this machine")
        return 0
    passed = failed = 0
    with tempfile.TemporaryDirectory() as folder:
        site = pathlib.Path(folder)
        shutil.copy(PANEL, site / "panel.js")
        shutil.copy(HERE / "payloads.json", site / "payloads.json")
        (site / "page.html").write_text(PAGE)
        kept = next(key for key in json.loads((site / "payloads.json").read_text())["full"]["lines"] if key.endswith("started"))
        started = "&" + urllib.parse.urlencode(dict(zip(("line", "kind"), kept.split("|"), strict=True)))
        handler = functools.partial(Quiet, directory=folder)
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        port = server.server_address[1]
        with sync_playwright() as play:
            browser = play.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
            for width in WIDTHS:
                for path, period in VIEWS:
                    page = browser.new_page(viewport={"width": width, "height": 800})
                    errors: list[str] = []
                    page.on("pageerror", lambda err, errors=errors: errors.append(str(err)))
                    asked = started if period == LINE else ""
                    shown = "today" if period == LINE else period
                    page.goto(f"http://127.0.0.1:{port}/page.html?p={path}&period={shown}{asked}")
                    page.wait_for_function("window.done")
                    page.wait_for_timeout(600)
                    if path == "/devices":
                        # The slowest device opened, so its answers are
                        # measured too; they are read when it opens.
                        page.evaluate(
                            "() => document.querySelector('latency-sentinel-panel').shadowRoot"
                            ".querySelector('.devs button.opener').click()"
                        )
                        page.wait_for_timeout(600)
                    if path == "/settings":
                        # Every heading opened, so the whole page is
                        # measured; it has no table (rule DASH-22).
                        page.evaluate(
                            "() => document.querySelector('latency-sentinel-panel').shadowRoot"
                            ".querySelectorAll('button.heading').forEach((b) => b.click())"
                        )
                        page.wait_for_timeout(300)
                    tables, broken, tab_in_view, page_wide = page.evaluate(MEASURE)
                    page.close()
                    label = f"{width}px {path or '/'} {period}: {tables} tables"
                    faults = []
                    if not tables and path != "/settings":
                        faults.append("no table drawn")
                    if broken:
                        faults.append(f"broken words: {broken[:8]}")
                    if not tab_in_view:
                        faults.append("the open tab is out of the row's view")
                    if page_wide:
                        faults.append("the page itself scrolls sideways")
                    if errors:
                        faults.append(f"errors: {errors}")
                    if faults:
                        failed += 1
                        print(f"  FAIL  {label}\n        " + "; ".join(faults))
                    else:
                        passed += 1
                        print(f"  ok    {label}, every word whole, the open tab in view")
            browser.close()
        server.shutdown()
    print(f"\n{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
