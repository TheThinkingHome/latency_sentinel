# Latency Sentinel Rulebook: Dashboard (DASH)

*Version: rulebook, 29 December 2026, on Latency Sentinel 1.5.1. Index and how the IDs work: [Main__Rulebook.md](Main__Rulebook.md).*

This section covers the Latency Sentinel page in the sidebar: who sees it, where its figures come from, what it costs, and what it shows (James, 7 December 2026: "We need something that people can see what is measured").

### DASH-01 A Sidebar Page for Admins

**Latency Sentinel puts a page called "Latency Sentinel" in the sidebar, for admins only, while it is loaded. It leaves with the integration.** The page is registered through `panel_custom`, and every command behind it refuses a user who is not an admin. The manifest names `frontend`, `http`, `panel_custom` and `websocket_api` as dependencies.
- **A page that cannot be served is a missing page,** never a failed setup: the watch and the sensors carry on.
- **Why admins only:** the page names the integrations a house runs, as the diagnostics download does.

*Proof:* [`test_dashboard.py`](../tests/test_dashboard.py).

### DASH-02 Data Only When Asked

**The page reads its figures when it opens and when Refresh is pressed, or while a person has made it live, never on a timer of its own.** A page left open costs nothing between presses, a closed page costs nothing at all, and nothing moves while a person reads unless they asked for it (rule [DASH-10](#dash-10-refresh-says-when-there-is-new-data)).
- **Anything read from the database is read in a worker thread,** never on the event loop, and while no write is under way, so no stall is missed or counted twice. The list is read from the database because the list held in memory stops at 200 a day (rule [LOOP-07](Rulebook__02_LOOP_Main_Loop.md#loop-07-the-record-is-capped)). The rows are built in a worker thread too; the event loop only gathers names and hands the reply on.
- **An integration's name is looked up once a run and kept,** a domain that is no integration this run included, so a Refresh reads no file.

*Proof:* [`test_dashboard.py`](../tests/test_dashboard.py).

### DASH-03 The Figures Come From One Place

**Every figure the page shows is worked out in `figures.py`. The page's commands only pass them on.** Device Sentinel will ask for the same answers when it carries a Latency tab, so the two always agree.
- **For the period chosen** (rule [DASH-09](#dash-09-periods-and-the-list-shown-so-many-at-a-time)) the page shows the stalls, the time Home Assistant was held up, the longest stall, and Latency Sentinel's own cost against its budget as it stands now; then the period's stalls, newest first, with the time each ended (and its day, over more than today), its length and what was running. A stall names the first three automation runs it fell in and counts the rest ("and 12 more"), so a stall while Home Assistant starts stays one line; Details names them all.
- **At most 20,000 stalls are sent for one period;** the figures count every stall, and the list's title says how many it shows past that.
- **Stalls while Home Assistant starts are counted apart,** as on the sensors (rule [LOOP-04](Rulebook__02_LOOP_Main_Loop.md#loop-04-start-up-stalls-are-kept-apart)), and left out of the time held up and the longest.
- **The own cost is not shown until 15 minutes have been measured** (rule [BUD-02](Rulebook__12_BUD_Budget.md#bud-02-how-the-cost-is-measured)); the page says it is measuring.

*Proof:* [`test_dashboard.py`](../tests/test_dashboard.py), [`check_today.js`](../tools/panel_checks/check_today.js).

### DASH-04 Names as Home Assistant Shows Them, Set as Text

**A cause is named as Home Assistant names the integration. Causes that are not an integration have names of their own: "Home Assistant", "Python, garbage collection", "Code outside the event loop", "Home Assistant paused" and "Not known". Whose work was waiting in a pile-up may also be "Python's own event loop", "Clearing up finished work", or a library, named "aiohttp library" (rule [LOOP-12](Rulebook__02_LOOP_Main_Loop.md#loop-12-work-piling-up)). A pile-up or a wait for the workers that no one integration has half of is named "Many sources" (rules LOOP-12, [LOOP-13](Rulebook__02_LOOP_Main_Loop.md#loop-13-waits-for-the-worker-threads)). A domain Home Assistant cannot name is shown as it is.**
- **Every name is set on the page as text, never as markup,** since names come from a person's own registry.

*Proof:* [`test_dashboard.py`](../tests/test_dashboard.py), [`check_no_stray_words.js`](../tools/panel_checks/check_no_stray_words.js).

### DASH-05 A Tab Left Open Across an Update

**The page's file is served at an address carrying a hash of its contents, so an update is never served from a stale copy. A tab running the old file shows, at the top of the page, "Latency Sentinel was updated. Reload this page to use the new version." with a Reload button.**
- **Without pressing Refresh:** the server names the file it serves with every status, and with each message to a tab that subscribes (rule DASH-10). Home Assistant's frontend subscribes again when it reconnects after a restart, so the banner appears on its own after the restart that follows an update. The subscription ends when the page is left, and its listener goes with it. A newer copy loaded into the same tab tells the running page too.
- **Motion:** the banner glows three times when it appears, then holds steady; a viewer whose device asks for less motion sees it still.

*Proof:* [`test_dashboard.py`](../tests/test_dashboard.py), [`check_stale_tab.js`](../tools/panel_checks/check_stale_tab.js).

### DASH-06 Choosing Which Stalls to See

**Above the list, three chips narrow it: "Longer than" (any length, 0.3, 0.5 or 1 second; the shortest stall Latency Sentinel can catch lasts about 0.2 seconds), "Kind" and "What was running". Each choice shows how many stalls it would list, counted with the other two chips as they are set. Clicking "Ended" or "Length" sorts the list by that column, and clicking again turns the order round.**
- **The kinds:** Integration, Python garbage collection, Home Assistant, Code outside the event loop, Home Assistant paused, Work piling up, Workers busy, Not known, While starting, and During an automation. A wait for the workers is not a stall: it is a Worker Threads Busy line, "Worker threads busy for 2.01 s, 45 jobs waiting: mostly Python Scripts", its time in grey and opening Details. It is counted apart in the line under the list, in none of the figures, under no kind but Workers busy and no cause, and left out when sorting by length (James, 10 December 2026; rule [LOOP-13](Rulebook__02_LOOP_Main_Loop.md#loop-13-waits-for-the-worker-threads)). Work piling up is counted beside the kind of its cause, as While starting is (rule [LOOP-12](Rulebook__02_LOOP_Main_Loop.md#loop-12-work-piling-up)).
- **During an automation** is a stall in a run's working stretch, of an integration that run recorded as delaying it or caused by it (rule [AUTO-08](Rulebook__03_AUTO_Automations_and_Scripts.md#auto-08-delayed-or-delaying)). Runs are kept only while automation timing is on, so in a period the budget paused it the page says some may be missing.
- **What was running** lists the period's causes, largest first.
- **Every count is true to the whole period,** not only to the stalls shown so far (rule [DASH-09](#dash-09-periods-and-the-list-shown-so-many-at-a-time)).
- **A line under the chips** says how many stalls are listed and in what order, as Device Sentinel's lists do: "211 stalls, newest first." The list counts stalls while Home Assistant started, which the figures above it count apart, so the line says how many: "450 stalls, 39 while Home Assistant started, newest first." (James's house, 8 December 2026: the figure read 411 and the list 450). While any chip is set it says how many of them it shows, "48 of 409 stalls, newest first.", with "Clear" among the chips.
- **What happened in Home Assistant** (rule [EVT-02](Rulebook__14_EVT_Events.md#evt-02-what-is-kept)) is shown between the stalls by time, each line coloured by its group (rule [DASH-19](#dash-19-coloured-lines-and-their-key)). Sorted by length, or while a chip is set, it is left out: the list then holds only the stalls asked for. "What Was Running" also offers one choice for each group present, "Lines: Database", which lists that group's lines alone.
- **What the integration was doing** follows its name, in words: its own line nearest the event loop among those kept (rule [CAUSE-02](Rulebook__05_CAUSE_Causes.md#cause-02-named-by-integration)), the function's name read as words, "async" and underscores left out: "Marketplace get category repositories from catalog". A name that says nothing, such as `<lambda>` or `__call__`, or a line in a file of wrappers (`decorators.py`), such as Marketplace's `with_marketplace`, is passed over for the next line in. Automations and scripts are given no words: their own code reads only "service handler" or "validate config", and the runs a stall fell in say more (ruled by James, 12 December 2026, 15:38, after the words on his house). A stall kept before 0.0.6 says it when one of its five lines is the integration's own. The automations and scripts a stall fell in are named beside it, "during …" (rule AUTO-08). A template checked while automations load, before any runs, cannot be tied to one automation without reading values (rule CAUSE-04).
- **A stall's time opens it on Details** (rule [DASH-18](#dash-18-details)), and garbage collection inside it is said beside it, "garbage collection 0.58 s", or, when it is the cause, whose code was running, "while ESPHome was running" (rule [CAUSE-08](Rulebook__05_CAUSE_Causes.md#cause-08-garbage-collection-inside-a-stall)), as is work piling up, "work piling up, 447 waiting" (rule [LOOP-12](Rulebook__02_LOOP_Main_Loop.md#loop-12-work-piling-up)).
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

### DASH-09 Periods and the List Shown So Many at a Time

**A chip in the period row at the top of every view chooses the period: "One day" (today, or a day stepped to, rule DASH-14), "Last 24 hours", "Last 7 days" or "Last 14 days". A day, and the last 7 and 14 days, are whole days from midnight in Home Assistant's time zone; the last 24 hours run to the moment. The row is there on a day with nothing to list, and the period is remembered in the browser; a day stepped to is not.**
- **Each stall in the period is sent,** as a short row of numbers pointing into lists of names sent once, so the chips' counts are true to the whole period and 14 days of a busy house stays small: on James's house, 6 days and 1,846 stalls are 62 KB, and 14 days of 4,211 stalls are 133 KB.
- **The list shows so many at a time:** 100, 200, 500 or 1,000, or all at once, 200 at first and remembered. Below the list, "Showing 200 of 1,846 stalls" with "Show 200 more", or "Show the last 46" on the last page, and "Show all". A chip, a sort or a period starts again from the first page. What happened in Home Assistant shows among the stalls shown.
- **The cost, measured on James's house** (build machine, monitoring stopped so only the Refresh counts): the event loop's share of one Refresh is 0.5 ms for today and 2.4 ms for 14 days of 4,211 stalls; the rest, reading and building the rows, takes up to 47 ms in a worker thread. Drawing every row is the browser's work alone: 4,247 rows take about 0.7 s on a desktop and 2.4 s on a phone-speed processor.
- **A period holds only its own.** A day ends at midnight, so what happened the day after is never in it: stalls, runs, lines and whether automation timing was paused alike. Until 0.1.5 a past day's "Felt by Someone" also counted the next day's runs (found on the developer's house, 29 December 2026).

*Proof:* [`test_dashboard.py`](../tests/test_dashboard.py), [`check_periods.js`](../tools/panel_checks/check_periods.js), [`check_paging.js`](../tools/panel_checks/check_paging.js).

### DASH-10 Refresh Says When There Is New Data

**The page changes only when Refresh is pressed, or while it is live. When the server has kept something the page has not read, a stall, something that happened, a command, a device's answer or an automation run, Refresh reads "Refresh: new data" in the primary colour, as Device Sentinel's does. Pressed, it greys while it reads and goes back to "Refresh" once the page has caught up.**
- **Live (James, 15 December 2026: "lets do it with the double tap"):** two presses of Refresh within half a second keep the page live: the button reads "Live" with a green dot, and the page reads again by itself when the server has kept something new, at most once every 5 seconds. One press on "Live" turns it off. It is off at every start, goes off when a past day is chosen or the page is left, and a past day, which never changes, is never live. Pointing at Refresh says "Press twice to keep this page live."; the wiki tells the rest. The first of the two presses reads the page as a single press does, so a single press never waits. The browser's double-tap zoom is turned off on this button.
- **Live's cost:** a live page costs one read of the view shown, at most every 5 seconds; most of each read runs in a worker thread. Measured on the build machine (James, 15 December 2026: "yes measure it"), seven reads of today each, median and longest:

  | View | A busy day | A very busy day |
  |---|---|---|
  | Stalls and When | 0.02 s, up to 0.04 s | 0.07 s, up to 0.10 s |
  | Automations | 0.07 s, up to 0.12 s | 0.31 s, up to 0.35 s |
  | Devices | 0.04 s, up to 0.07 s | 0.15 s, up to 0.18 s |

  A busy day is 500 stalls, 5,000 automation runs, 500 things that happened and 5,000 commands; a very busy day four times each. Home Assistant's loop ran up to 21 ms late while a busy day's reads ran, and up to 61 ms on the very busy day. So a page left live on Automations on a very busy day costs about a third of a second of one core every 5 seconds; the Stalls list, the When view and the Devices view less.
- **The marker:** the server counts each stall, happening, command, answer and run it keeps (James, 14 December 2026: the Devices view showed an older read and nothing said so). The status carries the count; a tab that subscribes hears it at once, then at most once a second, and only in a second when the count moved.
- **Cost, measured with the loop's debug mode off:** 0.11 µs on the event loop for each stall or happening counted, and 3.7 µs for each message to an open dashboard. With no dashboard open, nothing is sent.
- **Left and opened again:** the page keeps what it showed, stops listening when it is left and listens again when it is opened. Automations and Devices read again each time either view is opened, so neither shows an older read (rules [DASH-17](#dash-17-automations), [DASH-20](#dash-20-devices)). It reads again when the viewer changes their time choices.

*Proof:* [`test_dashboard.py`](../tests/test_dashboard.py), [`check_frame.js`](../tools/panel_checks/check_frame.js).

### DASH-11 Monitoring From the Dashboard

**"Turn Off Monitoring" asks first: "Turn off monitoring? No stalls are recorded while it is off." with Turn Off and Cancel. "Turn On Monitoring" turns it on at once.** The page turns the integration's own Monitoring switch, found by its unique ID so a renamed switch is still found, so the change is kept as an event, the switch reads the same everywhere, and a person who is not an administrator is refused. A refusal shows Home Assistant's reason beside the button; a change is said in the bar ("Monitoring turned off."). With no switch to turn, there is no button.

*Proof:* [`test_dashboard.py`](../tests/test_dashboard.py), [`check_frame.js`](../tools/panel_checks/check_frame.js).

### DASH-12 The Frame Device Sentinel's Users Know

**The page is laid out as Device Sentinel's, so a person who uses one knows the other.** It takes the full width of the screen, and its text is Device Sentinel's size: tables 15 px with headings 13 px in capitals, section titles 16 px, chips 14 px, buttons 15 px.
- **The bar:** the title, then print and the ⋮ menu at the right. Its Settings opens the Settings page (rule [DASH-22](#dash-22-the-settings-page)); the menu closes on Escape or a press elsewhere.
- **The head:** a tile for Monitoring and one for Automation timing, each with its dot; Refresh and the Monitoring button, 44 px high; "As of" with the time and the date in words.
- **Words:** every title, heading, label and dropdown choice in Title Case, as Device Sentinel's (its GEN-06): "Any Length", "Last 24 Hours", "Time Held Up". Sentences, buttons and names stay as they are.
- **"As of"** gives the hour and minute and the date in words, "As of 11:16 AM, December 8, 2026", as Device Sentinel's.
- **The bar's note** says what happened and clears after 30 seconds.
- **On a phone** the tab row scrolls sideways, and the open tab is brought into its view; only the row moves, never the page. Each word of a table stays whole: a table too wide for the screen scrolls sideways inside its card, checked in a real browser at 360 and 390 pixels ([`check_words_whole.py`](../tools/panel_checks/check_words_whole.py)).
- **The period row** opens every view, in the same place, above everything it changes (rule DASH-14). A view's own chips sit under its title.
- **Tabs:** Stalls, Causes, When, Automations, Devices and Details, each view at its own address under the panel, so Back, a reload and a bookmark return to it. Stalls has the bare address; an address that names no view opens Stalls. A view joins the row when it is built.
- **The foot:** "Latency Sentinel" and the version, linked to that release's notes on GitHub. A version that is not a release tag is shown without a link, and a link anywhere else is not drawn.
- **Print:** the view on screen alone, light on white whatever the theme, headed "Latency Sentinel:" and the view's title, with when its data was read and when it was printed.
- **Events in the list** sit under What Was Running, in line with the stalls.

*Proof:* [`test_dashboard.py`](../tests/test_dashboard.py), [`check_frame.js`](../tools/panel_checks/check_frame.js).

### DASH-13 Causes

**For the period chosen, each cause with its stalls, its time held up and its share of the period's, its longest stall and its typical one, largest share first.** Stalls while Home Assistant started are counted beside the name ("and 5 while starting") and left out of the figures, as in Stalls. How many of its stalls fell during one of Home Assistant's own backups is said beside the name too, "3 during backups" (rule [DASH-21](#dash-21-during-a-backup)). A cause seen only while starting says so once, "Only while Home Assistant was starting", in place of a row of zeros (James's house, 8 December 2026). The longest is coloured as in Stalls (rule DASH-07). A cause's name opens Stalls on that cause. The server works it out with the rest of the period, away from the event loop.
- **Where the Time Went:** each cause's time split into templates, states saved, automations and scripts, garbage collection, its own code and not attributed, as one bar and in words for each part of 5% or more, from its stalls with an outline (rule [CAUSE-11](Rulebook__05_CAUSE_Causes.md#cause-11-the-steps-inside-a-stall-timed-or-sampled)). Each step counts its time less the steps inside it; the rest of the stall is its own code, or "other code" on garbage collection's row, which has none. When not every stall has one, it says how many did: "from 2 of 4 stalls". A cause with none says "No steps recorded". A legend above the table names the colours. Every stall in the period counts, those already written to the file as well as those not yet written: until 0.0.9g a written stall lost its steps here (found on The Panorama, 22 December 2026). The parts have colours of their own, the same in every theme, no two alike: templates blue, states saved amber, automations and scripts green, garbage collection pink, its own code violet, not attributed grey stripes.

*Proof:* [`test_dashboard.py`](../tests/test_dashboard.py), [`check_causes.js`](../tools/panel_checks/check_causes.js).

### DASH-14 Back, Forward and Today

**The period row at the top of every view is Device Sentinel's Daily Brief row: "‹ Back", the day, "Forward ›" and "Today", then the period chip and what the period covers ("Midnight to 11:16 AM, still running.", "Midnight to midnight.").**
- **Back and Forward step a day at a time** through the 14 days kept: today and the 13 before it. Back is greyed on the oldest day and Forward on today. A span of days runs to now, so Forward is greyed over it, and Back goes to yesterday as one day (James, 10 December 2026: two greyed buttons looked broken). Today goes straight back to today.
- **A day stepped to** is named by its weekday and date, and every view shows that day's figures, stalls and causes, midnight to midnight. A day no longer kept is refused by the server and said: "That day is no longer kept."

*Proof:* [`test_dashboard.py`](../tests/test_dashboard.py), [`check_periods.js`](../tools/panel_checks/check_periods.js).

### DASH-15 Names That Open Pages

**An integration set up on the house opens its own page in Home Assistant, and an automation opens its traces, from the Stalls list.** Python's memory clean-up, Home Assistant itself, code outside the event loop, a pause of all of Home Assistant, a cause not known, an integration with no entry on the house, an automation the registry does not know, and an automation Home Assistant keeps no trace of are their names in plain words. Home Assistant keeps a set number of traces for each automation, and a restart can lose them, so a run in the period may have none left; its name says so when pointed at. The page asks Home Assistant which automations have a trace (`trace/list`) when it reads the figures and when Automations opens; if Home Assistant does not answer, every known automation stays a link. A cause's name on Causes opens the Stalls list on that cause (rule [DASH-13](#dash-13-causes)).

*Proof:* [`test_dashboard.py`](../tests/test_dashboard.py), [`check_links.js`](../tools/panel_checks/check_links.js).

### DASH-16 When

**When shows the time Home Assistant was held up, hour by hour, for the period chosen.** One day, or the last 24 hours, is a column for each hour, as high as the time held up, the part while Home Assistant started lighter; a span of days is a row for each day, an hour to a square, the darker the longer, with each day's total. Each hour says its stalls and time held up when pointed at. A line above names the busiest hour. A day's name opens that day alone. It is worked out in the page from the stalls already read: it costs Home Assistant nothing.

*Proof:* [`check_views.js`](../tools/panel_checks/check_views.js), [`check_words_whole.py`](../tools/panel_checks/check_words_whole.py).

### DASH-17 Automations

**Automations lists each automation and script that ran in the period, with its runs, how many a stall held up, how many held others up, its usual time and its slowest, those held up or holding first; then each held-up or holding run, newest first, a hundred at a time.** A run opens to its stages (trigger to start, conditions, actions, waiting on purpose) and its three slowest steps, a script's own slowest step under the step that called it. It opens also to what set it off and each stall that held it: how long, whose, on what, why and at which step; a run someone may have waited on is tagged with its felt words (rules [AUTO-11](Rulebook__03_AUTO_Automations_and_Scripts.md#auto-11-what-set-a-run-off-and-what-held-it), [LOOP-18](Rulebook__02_LOOP_Main_Loop.md#loop-18-what-someone-felt)). A run that took twice its usual time and half a second more is yellow. An automation's name, and each of its runs, opens its traces when Home Assistant has one to show (rule [DASH-15](#dash-15-names-that-open-pages)); two of one name are told apart by their entity. Times under a hundredth of a second read "under 0.01 s".
- **Sorted by any heading:** the table is in the server's order until a heading is pressed; then by that column, most first (a name A to Z first), and pressed again the other way, ties by name. James, 21 December 2026: "I tried to use the automations and devices tabs but because I couldn't sort them or search for what I was looking for, It was not very useful." A Find box narrows the table and the runs (rule [DASH-24](#dash-24-find)).
- **A script another run called** has its own line, tagged "called by" and its caller, and its held-up or holding run is listed too, tagged "within" and its caller. The totals above count each run once, through its caller (rule [AUTO-09](Rulebook__03_AUTO_Automations_and_Scripts.md#auto-09-scripts-on-their-own-and-within-their-caller)).
- **A run that waited half a second or more for its own previous run** is listed with the held-up runs, says how long ("waited 4.08 s for its own previous run"), counts under Held Up, and has the wait as a stage and a step of its own (rule [AUTO-12](Rulebook__03_AUTO_Automations_and_Scripts.md#auto-12-waiting-for-its-own-previous-run)).
- **Read each time the view opens,** with `latency_sentinel/automations`, for the period shown, and again only after Refresh or another period: the runs are read in a worker thread, as the stalls are.
- **While automation timing is paused or keeps only stalled runs,** the view says the counts are low; with monitoring off, it says timing is off.

*Proof:* [`test_dashboard.py`](../tests/test_dashboard.py), [`check_views.js`](../tools/panel_checks/check_views.js).

### DASH-18 Details

**Details shows one stall in full: its length, what was running and its library, whether Home Assistant was starting, how long Python cleared memory inside it, how it was seen, the watchdog's look, its snapshots, whether one of Home Assistant's own backups was running (rule [DASH-21](#dash-21-during-a-backup)), the entity or service call it was working on (rule [CAUSE-09](Rulebook__05_CAUSE_Causes.md#cause-09-the-entity-or-service-call-it-was-working-on)), why (rule [CAUSE-10](Rulebook__05_CAUSE_Causes.md#cause-10-why-in-plain-words)), each step inside it with its time and a line joining it to the step that called it (rule [CAUSE-11](Rulebook__05_CAUSE_Causes.md#cause-11-the-steps-inside-a-stall-timed-or-sampled)), and where Home Assistant was held, innermost line first. For a wait for the workers: the most jobs seen waiting, whose jobs held the workers, most first, and that it is not counted as a stall (rule [LOOP-13](Rulebook__02_LOOP_Main_Loop.md#loop-13-waits-for-the-worker-threads)). For work piling up, in place of where Home Assistant was held: the most pieces of work seen waiting, and whose work was waiting, most first, in ordinary type since they are names, not code (rule [LOOP-12](Rulebook__02_LOOP_Main_Loop.md#loop-12-work-piling-up)).** It is the stall whose time was pressed on Stalls, at its own address (`details?stall=` and when it ended), or else the period's longest. Below it, the budget's steps in the period, each in words, with its level, look, how the recorder and the workers were watched ("Every look" or "Once a second while quiet", rule [BUD-09](Rulebook__12_BUD_Budget.md#bud-09-the-first-step-a-lighter-watch-on-the-recorder-and-the-workers)), how the stall outline was kept ("Each step timed", "Sampled" or "Off", rule [BUD-11](Rulebook__12_BUD_Budget.md#bud-11-the-stall-outline-gives-way-in-two-steps)), automation timing, Latency Sentinel's own cost and its share of the budget. A restart after a step below full detail, kept before such a restart was recorded as a step, is shown as the step back, from the restart Home Assistant recorded (rule [BUD-06](Rulebook__12_BUD_Budget.md#bud-06-stepping-down-and-back)). With none, it says Latency Sentinel stayed within its budget. A stall no longer kept is said.
- **Read when shown,** with `latency_sentinel/stall`, by when the stall ended to the millisecond; only the stalls that ended within a few milliseconds of it are read from the file, never the whole day. The period's reply carries its budget steps.

*Proof:* [`test_dashboard.py`](../tests/test_dashboard.py), [`check_views.js`](../tools/panel_checks/check_views.js).

### DASH-19 Coloured Lines and Their Key

**Each line in the Stalls list that is not a stall has a coloured bar at its left, by group, and a key above the list names the groups shown.** James, 10 December 2026: "I think that we should colorcode the vertical lines and put a key on the page for what each color means."
- **The groups and their colours, all fixed,** never the theme's, so no theme can change one or make two alike (James, 12 December 2026: "we need them fixed so that there is never any conflicts. what if the theme uses one or all three of these colors."). Problems, Integrations and Commands were chosen by James to tell apart side by side (11 December 2026); the other five keep the values they had from Home Assistant's default theme:
  - Home Assistant (light blue, #039be5): started, stopping, a restart or stop asked for, Monitoring switched on or off, an update or step back of Home Assistant itself.
  - Integrations (deep orange, #ff5722): loaded, slow to set up, unloaded, reloaded, updated, installed or removed. Grey read like the brown of Problems on a light theme, and material orange like the theme's warning colour (James, 11 December 2026: "not material orange. that is too similar").
  - Problems (material brown, #795548): an integration failing to load or unload, the recorder stopping, an outage Device Sentinel announced and its end (rule [LOOP-20](Rulebook__02_LOOP_Main_Loop.md#loop-20-what-device-sentinel-says-of-each-device)), an entity sent command after command (rule [LOOP-21](Rulebook__02_LOOP_Main_Loop.md#loop-21-one-entity-sent-command-after-command)). The theme's error colour read as orange beside the pink of Updates (James, 11 December 2026: "I'd only change the bar"); the bar alone carries it, so it need not be readable as text.
  - Backups (green, #43a047): a backup starting and finishing.
  - Database (teal, #009688): history falling behind (rule [LOOP-14](Rulebook__02_LOOP_Main_Loop.md#loop-14-the-recorder-falling-behind)).
  - Updates (pink, #e91e63): an integration's updates failing or slow, and well again (rule [LOOP-15](Rulebook__02_LOOP_Main_Loop.md#loop-15-slow-and-failing-updates)).
  - Commands (amber, #ffc107): a command Home Assistant held (rule [LOOP-16](Rulebook__02_LOOP_Main_Loop.md#loop-16-commands-home-assistant-held)).
  - Worker Threads Busy (purple, #9c27b0): a wait for the workers (rule [LOOP-13](Rulebook__02_LOOP_Main_Loop.md#loop-13-waits-for-the-worker-threads)).
- **The next colours,** if another group is needed: cyan, then indigo 300 (James, 11 December 2026).
- **The key shows only the groups on the page,** in that order, and none when the list has no such line.
- **Worked out in the page,** from the kind of each line: it costs Home Assistant nothing.

*Proof:* [`check_views.js`](../tools/panel_checks/check_views.js), [`check_chips.js`](../tools/panel_checks/check_chips.js), [`check_today.js`](../tools/panel_checks/check_today.js).

### DASH-20 Devices

**Devices shows every command sent to a device in the period chosen, with Device Sentinel's answer where it sent one: first each integration's totals, then one row for each device that got commands, those Device Sentinel timed slowest first, then the rest by the most commands.** James, 14 December 2026 (the design accepted: "yes. this is acceptible."; then "lights, fans, switches, dimmers, color, etc all should show here."); the commands and answers are kept for study (rules [LOOP-17](Rulebook__02_LOOP_Main_Loop.md#loop-17-the-devices-answer-from-device-sentinel), [LOOP-19](Rulebook__02_LOOP_Main_Loop.md#loop-19-every-command-kept), [STOR-06](Rulebook__09_STOR_Storage.md#stor-06-how-long-each-is-kept)).
- **Found and sorted:** a Find box narrows both tables (rule [DASH-24](#dash-24-find)); each device column sorts, as before.
- **Only commands to an entity on a device are listed:** a helper such as a timer or an input boolean is not a device. A command and Device Sentinel's answer to the same entity within 2 seconds are one command; an answer kept before 0.0.7's fifth build, when commands were not kept, is listed on its own. Each entity's commands and answers are matched in one pass in time order, each answer taking the nearest command not yet answered; a device opened matches only its own. Measured on the build machine: 20,000 commands to one device and their answers matched in 0.08 s (the first way took 65 s); 14 days of 5,000 commands a day to 150 devices read in 0.7 s.
- **By Integration:** commands and Home Assistant's typical part, from the commands kept; then Device Sentinel's answers, the typical time for the device to answer, no answer, failed, and answers a stall held, by length: under half a second, half a second to a second in yellow, a second or more in red. From the daily counts, so a longer period costs no more to read. A day still held in memory replaces the file's copy of it. The daily counts run midnight to midnight, so over the last 24 hours they cover yesterday and today whole, and the view says so.
- **Each Device:** the device by the name Home Assistant shows, linked to its page; its integration; commands; its own typical and longest time to answer, or "Not timed" where Device Sentinel sent no answer for it; Home Assistant's typical part before the command left it; answers held by a stall; no answer; failed. Beside the device, what Device Sentinel says of it now, such as "stopped reporting since 14:05", stronger when it stopped reporting (rule [LOOP-20](Rulebook__02_LOOP_Main_Loop.md#loop-20-what-device-sentinel-says-of-each-device)). Sorted by any column, slowest first at the start.
- **A device opened:** its commands, newest first, up to 500: when, who sent it ("A person", "An app", the automation or script by the name Home Assistant shows, opening its traces, the integration that sent it itself, opening its page, or "Not known"), the action asked for and the step that sent it (rule [LOOP-19](Rulebook__02_LOOP_Main_Loop.md#loop-19-every-command-kept)), and a bar in three parts, Home Assistant's own part, a stall's hold, named, and the device's time, with the device's usual time marked, read aloud as its words. A command Device Sentinel did not time says "not timed by Device Sentinel", and one Home Assistant reported failed says so, as does one sent to a device Device Sentinel said had stopped reporting or was cut off. An answer more than 5 seconds after the command is marked "may include a press on the switch". An answer kept before 0.0.7's second build has no hold of its own in the bar, since where a stall held it was not kept: its hold is told in words.
- **Without Device Sentinel 0.31.6 or later** the view says so, names the version installed if any, and links to Device Sentinel. A development build counts as current. What is kept is still shown.
- **Read when the view opens,** with `latency_sentinel/devices`, for the period shown, and a device's commands only when it is opened, with `latency_sentinel/device_answers`; both in a worker thread, as the stalls are (rule [DASH-02](#dash-02-data-only-when-asked)). A device's answers go back 14 days, as long as they are kept.

*Proof:* [`test_dashboard.py`](../tests/test_dashboard.py), [`check_devices.js`](../tools/panel_checks/check_devices.js), [`check_words_whole.py`](../tools/panel_checks/check_words_whole.py).

### DASH-21 During a Backup

**A stall that overlapped one of Home Assistant's own backups is marked "during a backup" beside its time on the Stalls list, said on Details, and each cause on Causes says how many of its stalls were, "3 during backups" or "all during backups".** James, 14 December 2026, 18:59: "yes. if we can detect the backup." A backup reads the whole disk, so work that waits on the disk runs slow while it runs; on a tester's house every Command Line stall of a day fell inside his hourly backups.
- **Known from Home Assistant's own announcement** of a backup starting and finishing, kept as Backups lines (rule [DASH-19](#dash-19-coloured-lines-and-their-key)). A backup not yet finished runs to now. A backup made outside Home Assistant, such as a copy of its disk, is not known.
- **Worked out when the period is read,** from the lines already kept, so nothing more is stored; each stall is matched by halving the list of backups, so a day of many stalls and backups costs no more than a few.
- **A mark, never an excuse:** the stall still counts, is still coloured by its length and still names what was running.

*Proof:* [`test_device_states.py`](../tests/test_device_states.py), [`check_today.js`](../tools/panel_checks/check_today.js), [`check_causes.js`](../tools/panel_checks/check_causes.js), [`check_views.js`](../tools/panel_checks/check_views.js).

### DASH-22 The Settings Page

**Settings in the ⋮ menu opens a Settings page in the dashboard, at `/latency-sentinel/settings`, with Configure's own settings under headings, each closed until pressed.** James, 18 December 2026, 09:19: "In DS, we added a settings dashboard page that is accessed through the three dot menu at the top left. I want you to build this in this release too." Device Sentinel's rule DASH-22 is the model.
- **Three headings:** Storage (Storage Write Interval), Processor Budget (Processor Time Budget, Keep at Full Detail, and Stall Outline as one box, rule [CFG-07](Rulebook__08_CFG_Settings.md#cfg-07-stall-outline)) and Alert Floors (the four deltas, rule [CFG-08](Rulebook__08_CFG_Settings.md#cfg-08-the-alert-floors-deltas)). The outline sits under the budget because the budget decides how much of it is kept (James, 21 December 2026). The page is not on the row of views, and links to the integration's page for anything else.
- **Configure's words:** each setting's name, help and choices come from the settings screen's translations, in the person's language, and its value is the one Configure would show.
- **Saved through Configure:** Save sends only the settings changed, with every other setting kept, through the settings screen itself, so its checks apply, and the running watch takes the change without setting anything up again, so the page stays open (rule [CFG-05](Rulebook__08_CFG_Settings.md#cfg-05-the-settings-screen)). The alerts' settings are kept as they are.
- **What the person sees:** a heading with a change says "Not saved yet"; Save is greyed with nothing to save and reads "Saving…" while saving; the bar then says "Saved.". A value out of range is put back. A refusal is said in words, never a code, and the change still waits.
- **Read when opened; a save's reply is the page as saved.** Never redrawn by a live refresh, so nothing typed is drawn over, and no timer runs. Admins only, as the whole page is (rule [DASH-01](#dash-01-a-sidebar-page-for-admins)).

*Proof:* [`test_settings_page.py`](../tests/test_settings_page.py), [`check_settings_page.js`](../tools/panel_checks/check_settings_page.js), [`check_frame.js`](../tools/panel_checks/check_frame.js).

### DASH-23 Automations That Cannot Be Timed

**The Automations view names each automation Home Assistant keeps no trace of, those written in YAML with no `id`, with a link to how to give one an id.** Latency Sentinel times an automation from its trace, and Home Assistant keeps none for an automation without an id, so its runs are missing from the view without a word. Found on a tester's gate package, 19 December 2026: none of its 10 automations had an id, so none was timed and, until the sender was named from Home Assistant's announcement that each started (rule [LOOP-19](Rulebook__02_LOOP_Main_Loop.md#loop-19-every-command-kept)), their commands had no sender. James: "can we give them an ID and then document this in the wiki".
- **Which:** each automation with no entry in the entity registry, the mark of one with no id, read when the view asks; scripts always have one.
- **What it says:** "2 automations can't be timed because they have no id: Car Record and Gate Clock." and the link "How to give an automation an id", to the wiki's Late Automations page. Past ten names, the first ten and how many more. Shown whether or not anything ran in the period.

*Proof:* [`test_untimed_automations.py`](../tests/test_untimed_automations.py), [`check_views.js`](../tools/panel_checks/check_views.js).

### DASH-24 Find

**The Automations and Devices views each have a Find box above their tables. What is typed narrows the view as it is typed: on Automations, the automations and scripts by name or entity ID, and the held-up and holding runs by name or the script that called them; on Devices, the integrations by name and the devices by their name, their entity ID or their integration's name.** James, 21 December 2026 (above, rule [DASH-17](#dash-17-automations)).
- **Case and accents are set aside:** "PÓRCH" finds "Porch lights".
- **Beside the box,** how many are shown of how many: "1 of 2 automations and scripts, 1 of 1 runs". Nothing found is said in words, "No automation or script matches “garage”.", never an empty table.
- **The box keeps its words and its place** while the view is drawn again, and keeps its words while the dashboard is open, through another period or view. A run or device found keeps its paging and opening as before.
- **A heading that can sort shows it,** a faint up-and-down arrow beside it, on every view; the one sorted on shows its arrow instead.
- **Done in the page:** nothing more is read from Home Assistant.

*Proof:* [`check_find.js`](../tools/panel_checks/check_find.js).

### DASH-25 A Command's Line Opens Its Device and Its Automation

**In a command's line among the happenings, on Stalls and When, the entity is a link to the Devices view, and the automation or script that sent it a link to the Automations view, in the same period.** James, 22 December 2026: "The cover.dining_shades should be clickable and open the devices page sorted to that device. And the automation.scene_blinds_change should do the same for the automations page."
- **The entity:** Devices opens with Find set to its device's name, so that device is the only one listed, and its answers open. A device not in the period is looked for by its entity ID instead.
- **The automation or script:** Automations opens with Find set to its entity ID, so its line and its runs are the only ones listed.
- **The words stay as they were;** only those two become links. A person at a switch, or anything not in the words, is no link. Clearing Find brings every row back.
- **The server sends** which device and which automation a line names, with the line; the page makes the links.

*Proof:* [`test_dashboard.py`](../tests/test_dashboard.py), [`check_find.js`](../tools/panel_checks/check_find.js).

### DASH-26 The Figures Open What They Count

**On Stalls, each figure that counts something is a button that opens it.** James, 22 December 2026, of Longest Stall and Felt by Someone: "These should be linked. They should sort the list or link to the stall."; the other two, 07:43: "yes this is good."
- **The count** (Stalls Today, or the period's) shows the whole list, every chip cleared.
- **Time Held Up** opens Causes, which shows where that time went.
- **Longest Stall** opens that stall's Details; of two as long, the newest. The server sends which (`longest_at`).
- **Felt by Someone** narrows the list to what someone may have felt (rule [LOOP-18](Rulebook__02_LOOP_Main_Loop.md#loop-18-what-someone-felt)): each held command someone waited on, its line marked felt, and the stalls that held it; and each felt run, which is otherwise on Automations, as a line with how long it was held in the length column, whose name opens it there (rule [DASH-25](#dash-25-a-commands-line-opens-its-device-and-its-automation)). A stall counts when its time falls in the command's or run's and its cause is one that held it. A "Felt by Someone ✕" chip clears it; pressed again, the figure clears it too; it shows it is pressed while it is set. Not remembered between visits.
- **A figure with nothing to open is not a button:** Longest Stall and Time Held Up with no stall, Felt by Someone with none felt. Latency Sentinel's Own Cost is never one.
- **Done in the page,** from what the period already reads.

*Proof:* [`test_dashboard.py`](../tests/test_dashboard.py), [`check_figures.js`](../tools/panel_checks/check_figures.js).

### DASH-27 Links to the Wiki

**Each view links to the wiki page that explains it, "How to read this tab ↗", under the period row; each Settings heading, opened, to what its settings do, "About these settings ↗"; the outline on Details to what its rows mean; and the word Monitoring at the top to The Monitoring Switch.** James, 21 December 2026: "It should probably be at the end of the 0.0.9 build so that it can be done all at once and not ammended itself with each small change."
- **Where each goes:** Stalls, Stalls and Why They Happen; Causes, How Latency Sentinel Works at "How a Cause Is Named"; When and Details, Looking Up a Slow Moment; Automations, Late Automations; Devices, Slow Devices; Alerts, Alerts. Settings: Storage, How Long History Is Kept; Processor Budget, Processor Budget; Alert Floors, Alerts at "Each Device Gets Its Own Alert Floor". The outline, Each Step Inside a Stall. What garbage collection is, on the Details of a stall named for it, Garbage Collection (0.1.1).
- **Each opens in a new tab,** so the dashboard stays where it was.
- **A wiki page linked to keeps its name:** renamed, the link changes in the same release.

*Proof:* [`check_wiki_links.js`](../tools/panel_checks/check_wiki_links.js), [`check_periods.js`](../tools/panel_checks/check_periods.js).

### DASH-28 Lines With a Length

**A coloured line that tells of something that took time shows its length, in the same column as a stall's, and its time opens it in full on Details. A line that tells of one moment has neither.** James, 27 December 2026: "Most of the items on this list, you cannot click the time to the left and it has not duration as in the 2nd column."
- **Those with a length:** Home Assistant started, from when it was stopping; a backup, from its start; history behind, for how long; a command Home Assistant held, in all; a device's answer, Home Assistant's part and the device's together, or how long it was waited for when it never came; updates working again, for how long they failed; a slow update; updates at their usual pace again, the longest of them; an outage's end; an entity sent command after command. A wait for the workers has its own (rule [LOOP-13](Rulebook__02_LOOP_Main_Loop.md#loop-13-waits-for-the-worker-threads)).
- **Those without:** loaded, unloaded, failed to load, reloaded, updated, a restart asked for, stopping, a backup starting, updates failing, an outage beginning. A number for those would be made up.
- **Nothing new is recorded.** Each length is in the line as kept, or is the time since the line that began it. A start after a crash, with no line for stopping, has no length, but its time still opens it when integrations were slow to set up.
- **Never coloured as a stall's:** the length is in the line's own grey, so a restart of 33 seconds is not read as Home Assistant held for 33 seconds, and it is in none of the figures.
- **In full,** at its own address (`details?line=` when, and its kind): what happened, its length, from when to when, what the line keeps with a label for each, the parts of its time as bars, and the stalls that fell inside it, the 20 longest, each opening on Details. A start lists every integration slow to set up, not only the three the line names, and says that they do not add up, since Home Assistant sets up many at once.
- **Read when it is opened,** with `latency_sentinel/line`, never with the list. On the developer's database of 14 days, on the build machine: about 7 thousandths of a second a line, 15 at most.

*Proof:* [`test_lines.py`](../tests/test_lines.py), [`check_lines.js`](../tools/panel_checks/check_lines.js), [`check_words_whole.py`](../tools/panel_checks/check_words_whole.py).
