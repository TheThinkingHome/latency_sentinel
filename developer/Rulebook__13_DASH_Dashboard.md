# Latency Sentinel Rulebook: Dashboard (DASH)

*Version: rulebook, 7 December 2026, on Latency Sentinel 0.0.5. Index and how the IDs work: [Main__Rulebook.md](Main__Rulebook.md).*

This section covers the Latency Sentinel page in the sidebar: who sees it, where its figures come from, what it costs, and what it shows (James, 7 December 2026: "We need something that people can see what is measured").

### DASH-01 A Sidebar Page for Admins

**Latency Sentinel puts a page called "Latency Sentinel" in the sidebar, for admins only, while it is loaded. It leaves with the integration.** The page is registered through `panel_custom`, and every command behind it refuses a user who is not an admin. The manifest names `frontend`, `http`, `panel_custom` and `websocket_api` as dependencies.
- **A page that cannot be served is a missing page,** never a failed setup: the watch and the sensors carry on.
- **Why admins only:** the page names the integrations a house runs, as the diagnostics download does.

*Proof:* [`test_dashboard.py`](../tests/test_dashboard.py).

### DASH-02 Data Only When Asked

**The page reads its figures when it opens and when Refresh is pressed, never on a timer.** A page left open costs nothing between presses, a closed page costs nothing at all, and nothing moves while a person reads.
- **Anything read from the database is read in a worker thread,** never on the event loop, and while no write is under way, so no stall is missed or counted twice. Today's list is read from the database because the list held in memory stops at 200 a day (rule [LOOP-07](Rulebook__02_LOOP_Main_Loop.md#loop-07-the-record-is-capped)).

*Proof:* [`test_dashboard.py`](../tests/test_dashboard.py).

### DASH-03 The Figures Come From One Place

**Every figure the page shows is worked out in `figures.py`. The page's commands only pass them on.** Device Sentinel will ask for the same answers when it carries a Latency tab, so the two always agree.
- **Today** shows the stalls since midnight, the time Home Assistant was held up, the longest stall, and Latency Sentinel's own cost against its budget; then today's stalls, newest first, with the time each ended, its length and what was running.
- **The list stops at the newest 500;** the figures count every stall, and the list's title says how many it shows.
- **Stalls while Home Assistant starts are counted apart,** as on the sensors (rule [LOOP-04](Rulebook__02_LOOP_Main_Loop.md#loop-04-start-up-stalls-are-kept-apart)), and left out of the time held up and the longest.
- **The own cost is not shown until 15 minutes have been measured** (rule [BUD-02](Rulebook__12_BUD_Budget.md#bud-02-how-the-cost-is-measured)); the page says it is measuring.

*Proof:* [`test_dashboard.py`](../tests/test_dashboard.py).

### DASH-04 Names as Home Assistant Shows Them, Set as Text

**A cause is named as Home Assistant names the integration. Causes that are not an integration have names of their own: "Home Assistant", "Python, clearing out memory", "Code outside the event loop" and "Not known". A domain Home Assistant cannot name is shown as it is.**
- **Every name is set on the page as text, never as markup,** since names come from a person's own registry.

*Proof:* [`test_dashboard.py`](../tests/test_dashboard.py).

### DASH-05 A Tab Left Open Across an Update

**The page's file is served at an address carrying a hash of its contents, so an update is never served from a stale copy. A tab running the old file says "Latency Sentinel was updated" and offers a reload.** The server sends the hash it serves with every status, and a newer copy loaded into the same tab tells the running page.

*Proof:* [`test_dashboard.py`](../tests/test_dashboard.py).
