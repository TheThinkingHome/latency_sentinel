# Latency Sentinel Rulebook: Dashboard (DASH)

*Version: rulebook, 8 December 2026, on Latency Sentinel 0.0.5. Index and how the IDs work: [Main__Rulebook.md](Main__Rulebook.md).*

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

*Proof:* [`test_dashboard.py`](../tests/test_dashboard.py), [`check_today.js`](../tools/panel_checks/check_today.js).

### DASH-04 Names as Home Assistant Shows Them, Set as Text

**A cause is named as Home Assistant names the integration. Causes that are not an integration have names of their own: "Home Assistant", "Python, clearing out memory", "Code outside the event loop" and "Not known". A domain Home Assistant cannot name is shown as it is.**
- **Every name is set on the page as text, never as markup,** since names come from a person's own registry.

*Proof:* [`test_dashboard.py`](../tests/test_dashboard.py), [`check_no_stray_words.js`](../tools/panel_checks/check_no_stray_words.js).

### DASH-05 A Tab Left Open Across an Update

**The page's file is served at an address carrying a hash of its contents, so an update is never served from a stale copy. A tab running the old file says "Latency Sentinel was updated" and offers a reload.** The server sends the hash it serves with every status, and a newer copy loaded into the same tab tells the running page.

*Proof:* [`test_dashboard.py`](../tests/test_dashboard.py), [`check_stale_tab.js`](../tools/panel_checks/check_stale_tab.js).

### DASH-06 Choosing Which Stalls to See

**Above today's list, three chips narrow it: "Longer than" (any length, 0.3, 0.5 or 1 second; the shortest stall Latency Sentinel can catch lasts about 0.2 seconds), "Kind" and "What was running". Each choice shows how many stalls it would list, counted with the other two chips as they are set. Clicking "Ended" or "Length" sorts the list by that column, and clicking again turns the order round.**
- **The kinds:** Integration, Python clearing out memory, Home Assistant, Code outside the event loop, Not known, While starting, and During an automation.
- **During an automation** is a stall in a run's working stretch, of an integration that run recorded as delaying it or caused by it (rule [AUTO-08](Rulebook__03_AUTO_Automations_and_Scripts.md#auto-08-delayed-or-delaying)). Runs are kept only while automation timing is on, so on a day the budget paused it the page says some may be missing.
- **What was running** lists today's causes, largest first.
- **While any chip is set,** the list says how many of the day's stalls it shows, with "Clear" beside it.
- **What happened in Home Assistant** (rule [EVT-02](Rulebook__14_EVT_Events.md#evt-02-what-is-kept)) is shown between the stalls by time. Sorted by length, it is left out.
- **The chips and the sort are remembered in that browser,** so the page opens the way it was left.
- **All of it is worked out in the page,** on the figures already read: a chip or a heading costs Home Assistant nothing.

*Proof:* [`test_dashboard.py`](../tests/test_dashboard.py), [`check_chips.js`](../tools/panel_checks/check_chips.js), [`check_sort.js`](../tools/panel_checks/check_sort.js), [`check_remembered.js`](../tools/panel_checks/check_remembered.js).

### DASH-07 Colours

**A stall's length is red from 1 second, yellow from half a second, and in the plain text colour below that. Latency Sentinel's own cost is green under 70% of the budget, yellow from 70% to the budget, and red over it.** 70% is where the budget starts giving back detail (rule [BUD-06](Rulebook__12_BUD_Budget.md#bud-06-stepping-down-and-back)). The colours are the theme's own success, warning and error colours.

*Proof:* [`test_dashboard.py`](../tests/test_dashboard.py), [`check_today.js`](../tools/panel_checks/check_today.js).

### DASH-08 Times as the Viewer's Profile Has Them

**Times on the page follow what Home Assistant stores for the person looking: 12 or 24 hours as their profile chose, or as their profile's language has it when the choice is the language's or the system's. They never follow the browser or the device showing the page. With nothing saved, Home Assistant's own language decides. The time zone is always Home Assistant's own.**
- **The words stay English;** a 24-hour time keeps its leading zero: 05:05:00.

*Proof:* [`check_clock.js`](../tools/panel_checks/check_clock.js).
