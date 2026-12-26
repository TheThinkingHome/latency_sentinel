# Latency Sentinel Rulebook: Causes (CAUSE)

*Version: rulebook, 26 December 2026, on Latency Sentinel 0.1.2. Index and how the IDs work: [Main__Rulebook.md](Main__Rulebook.md).*

This section covers how Latency Sentinel names what Home Assistant was running when it stalled. How a stall is seen and timed is under [LOOP](Rulebook__02_LOOP_Main_Loop.md).

### CAUSE-01 A Stall Names What Was Running

**When the watchdog sees the same callback at two looks in a row, its thread takes a snapshot of what Home Assistant's event loop is running at that moment, and the stall carries it.** While the stall lasts, it takes another each second, up to five, since a long stall can move through more than one piece of code.
- **The snapshot is taken while the loop is stuck,** never after, so it shows the code that held it.
- **A callback seen at one look only** is too short for the watchdog to time. The look that saw it takes a snapshot, which costs nothing while the loop is waiting, as it is at most looks; the last 8 are kept. A stall the check then records names what that look saw, when the look fell within it (rule [LOOP-03](Rulebook__02_LOOP_Main_Loop.md#loop-03-what-is-recorded-as-a-stall)).
- **A stall no look saw** is recorded with its cause unknown (rule [CAUSE-05](#cause-05-an-unknown-cause-is-said-to-be-unknown)).

*Proof:* [`test_watchdog.py`](../tests/test_watchdog.py).

### CAUSE-02 Named by Integration

**A cause is named by the integration whose code was running: the innermost code in a snapshot that belongs to a custom integration (`custom_components/<name>/`) or to one of Home Assistant's own (`homeassistant/components/<name>/`).** When more than one snapshot was taken, the integration seen most often is named.
- **Latency Sentinel's stopwatches are passed over.** The code that times another integration's updates and commands, and the outline's stopwatch around states saved, templates rendered, automations and script steps (rule [CAUSE-11](#cause-11-the-steps-inside-a-stall-timed-or-sampled)), wraps that work, so it is on the stack whenever the work holds the loop; it is never the cause. From 0.0.9b to 0.0.9d the outline's stopwatch was not passed over, so a stall inside a state save could be named Latency Sentinel; fixed in 0.0.9e. A tester's stall on 15 December 2026 was named Latency Sentinel because the stopwatch was the only integration's code on the stack. Latency Sentinel's own work, such as reading the dashboard's figures, is still named Latency Sentinel.
- **Home Assistant's core:** when only Home Assistant's own code outside any integration is there, such as its template engine, the cause is named `homeassistant`, Home Assistant's own name for its core.
- **The library is named too:** walking out from the innermost line, the first library's package under `site-packages` met before any integration's or Home Assistant's own code. Python's own lines, such as `<frozen abc>` or its JSON decoder, are passed over.
- **Where:** the innermost five lines of the snapshot, as file, line and function, with each file named from its package, never its full path. After them, the named integration's own line nearest the event loop when it is not among the five: the job it was running, such as Marketplace's `async_get_category_repositories_from_catalog` (James, 12 December 2026: "Marketplace, what was being done? Automations: what automation?"). Names only, as every line (rule [CAUSE-04](#cause-04-names-never-values)).

*Proof:* [`test_cause.py`](../tests/test_cause.py), [`test_watchdog.py`](../tests/test_watchdog.py).

### CAUSE-03 Every Integration Is Named the Same Way

**Latency Sentinel and Device Sentinel are named by the same test as every other integration: whose code was running.** If Latency Sentinel's own work is the cause of a stall, it says so. Its stopwatches around another integration's work are not its work, and are passed over (rule [CAUSE-02](#cause-02-named-by-integration)). James, 16 December 2026: "good. This is good."

*Proof:* [`test_cause.py`](../tests/test_cause.py).

### CAUSE-04 Names, Never Values

**A snapshot keeps only file, line and function names.** It never keeps the values the code was working on, which could hold anything from the house. The one exception is the name of the entity or service call it was working on, which is a name, not a value (rule [CAUSE-09](#cause-09-the-entity-or-service-call-it-was-working-on)).

*Proof:* [`test_cause.py`](../tests/test_cause.py).

### CAUSE-05 An Unknown Cause Is Said to Be Unknown

**When no snapshot was taken, or none shows an integration's code or Home Assistant's own, the stall's integration is recorded as unknown,** never guessed.

*Proof:* [`test_cause.py`](../tests/test_cause.py), [`test_watchdog.py`](../tests/test_watchdog.py).

### CAUSE-06 A Hold of All of Python Is Named on Waking

**When the whole of Python was held (rule [LOOP-10](Rulebook__02_LOOP_Main_Loop.md#loop-10-a-stall-that-holds-all-of-python)), the watchdog takes its snapshot the moment it wakes, and the stall is named from it as CAUSE-02 describes.** The code that held Python hands it back at its next step, so the snapshot is taken while that code is still running.
- **Another thread's hold is named as such.** The watchdog reads the event loop thread's own processor time at each look, about a quarter of a millionth of a second on the build machine. If the loop's thread used less than half of a hold, the code that held Python was on another thread, and the cause is `another_thread`, never what the loop ran next. Where a system cannot give a thread's processor time, a loop found waiting for its next event names another thread instead.
- **A hold that no code worked in is named "Home Assistant paused".** The watchdog reads the processor time of all of Home Assistant's program too, twice a second and when it finds a hold. When the program used less than a tenth of the hold, none of its code was working: the machine gave it no time, being too busy or having stopped it, or code held Python while it waited, on a disk for one. The two look the same from inside, so the stall's own words name both, and the cause is `paused`. The whole program stopped for 1.5 s used 0.001 s; a busy thread uses all of it.
- **Why not at each look:** the system adds up every thread to answer. Read at each look, as in 0.1.0 and 0.1.1, it cost 13 millionths of a second a look on the developer's house and 20 on a tester's Raspberry Pi, 0.5 and 0.7 seconds an hour, where the build machine had shown half a millionth. What was worked between the last reading and the hold is taken off: the loop's own exactly, from its clock, and the other threads' at their usual rate, never more than half.
- **On a machine that gives the program only part of its time,** the loop's share is of what the program got, not of the clock, so the loop's own work is not blamed on another thread.
- **Recorded as seen by "held",** so the diagnostics show the cause was read on waking, not while the stall lasted.

*Proof:* [`test_watchdog.py`](../tests/test_watchdog.py).

### CAUSE-07 Python's Garbage Collection

**Python reports when each garbage collection starts and stops; Latency Sentinel times each one and keeps the last 16 that lasted 0.05 seconds or more. A hold of all of Python that a kept collection took half of or more is named `python`, shown as "Python, garbage collection",** with the generation collected and how long it ran inside the hold, never more than the hold, since no integration's code runs while Python collects garbage.
- **Said once.** The name says what it is, so no reason and no library are shown beside it, including for a stall kept with the library `gc` before 0.0.8. A tester asked on 17 December 2026 for Python's own term, and why the row said it three times.
- **Its cost:** two clock readings for each collection, on whichever thread Python collects garbage from. The diagnostics count the collections heard, so the cost on a house can be worked out.
- **Named first:** such a collection names the hold even if the loop was waiting or running other code.
- **Known from its start:** a collection still going when the watchdog wakes, 0.05 seconds or more so far, names the hold too. The watchdog can wake while Python's report of the end is being written down, or while code Python runs as part of the collection is running; either way the collection is the cause, not that code.
- **Never named itself:** the clock's own line is taken off the snapshot before the cause is named, so a hold is never blamed on Latency Sentinel's clock.

*Proof:* [`test_watchdog.py`](../tests/test_watchdog.py).

### CAUSE-08 Garbage Collection Inside a Stall

**A stall during which Python's garbage collection ran for 0.05 seconds or more keeps how long it ran. When that is half of the stall or more, garbage collection is the cause, and whose code was running is said beside it: "while ESPHome was running". When it is less, the integration whose code was running stays the cause, and the collection is said beside it: "garbage collection 0.58 s".** Ruled by James, 25 December 2026, in place of the rule until 0.1.0 that the integration was always the cause.
- **Why it changed:** in a tester's file of 25 December 2026, five stalls of over 2 seconds were named for ESPHome, HA Housekeeper and others while nearly all of each was collection. Python starts a collection when enough new objects have been made, by whichever code happens to be running, and it takes as long as there is memory to look through, whoever filled it.
- **What is counted:** every kept collection's time inside the stall, added together, from the stall's start to its end; never more than the stall.
- **What is kept:** the line "Python garbage collection: generation 2, 2.200 s, during esphome", then the lines of the code it came upon, and what that code was working on. The file's layout is unchanged; a stall kept before 0.1.1 keeps its name.
- **One that came in another thread** stops the loop too, and has no step of its own in the outline. On a stall named for garbage collection its time is taken from the time no step holds, so Details and Causes show it as garbage collection and not as the integration's own code.
- **Explained where it is seen:** Details says in plain words what garbage collection is, that its length depends on how much is in memory, that the integration running is not at fault, and links to the wiki page Garbage-Collection. James, 25 December 2026: "Does HA report what is being cleared? If not, maybe the explanation". It does not: Python tells how many objects were cleared and nothing of whose they are, and finding out means looking through all of memory, which takes as long as the collection.
- **Its length is the memory kept, not the garbage** (measured on the build machine, 25 December 2026): 0.14 s with 1.2 million objects in memory and 0.28 s with 2.4 million, none of them garbage; 80,000 pieces of garbage among the 2.4 million added 0.01 s. Latency Sentinel's own part is small: a full day of 5,000 stalls held in memory is 10,000 objects.
- **Why:** on James's house the earthquake feed held the loop about 0.4 seconds every five minutes, and about every 35 to 40 minutes for 0.8 to 1.1 seconds. The long ones are the feed's decode with a garbage collection inside it, set off by the decode's own objects.
- **Its cost:** two looks through the 16 kept collections when a stall ends, one on the watchdog's thread and one on the loop's.
- **In the diagnostics download** as `garbage_collection_seconds`, on a stall that has one.
- **Kept from layout 8;** an older stall has none.

*Proof:* [`test_watchdog.py`](../tests/test_watchdog.py), [`test_dashboard.py`](../tests/test_dashboard.py), [`check_views.js`](../tools/panel_checks/check_views.js).

### CAUSE-09 The Entity or Service Call It Was Working On

**Each stall names the entity or service call the held code was working on, when one is found: an entity by its entity ID, a service call by its domain and service ("shell_command.backup_db").** James, 14 December 2026, on a tester's question: "is there any way that LS could identify which specific 'command line' command, or 'shell command' command it is reporting about". That tester's house had 83 Command Line stalls in eight hours, all held at the same line, with nothing to tell the sensors apart.
- **How:** each snapshot taken while a stall lasts reads, walking out from the innermost frame, the first frame of an integration's own code whose `self` is an entity, or which holds a service call. Latency Sentinel's stopwatch keeps the entity it times as `entity`, which is read the same way, so a stall held in Home Assistant's own update code names the entity being updated. The name seen most often across the stall's snapshots is kept.
- **Names only:** the entity ID, or the domain and service, and nothing else: never a service's data, a command, a template or any other value, which could hold a password. Only an integration's own frames are read; Home Assistant's core, libraries and Python itself are passed over.
- **Shown:** beside the stall in the Stalls list ("on Garage temperature", its entity ID when pointed at), and as "Working On" on Details, an entity by the name Home Assistant shows (rule [DASH-04](Rulebook__13_DASH_Dashboard.md#dash-04-names-as-home-assistant-shows-them-set-as-text)), and in the diagnostics download as `working_on`.
- **Not read** for a stall seen at one look only, so that the look that first finds the loop busy, much the most common, costs nothing more; nor for a pile-up or a wait for the workers, which have no one piece of the loop's work to name. A hold of all of Python named from the snapshot taken on waking (rule [CAUSE-06](#cause-06-a-hold-of-all-of-python-is-named-on-waking)) is named for what it was working on too.
- **Its own cost, measured on the build machine:** reading the name adds about 10 millionths of a second to a snapshot of a 60-frame stack (17 to 27), at most a few snapshots a stall.

*Proof:* [`test_cause.py`](../tests/test_cause.py) (a real Command Line sensor and a real Shell Command, each slow to start its command), [`test_database.py`](../tests/test_database.py), [`test_dashboard.py`](../tests/test_dashboard.py), [`check_views.js`](../tools/panel_checks/check_views.js).

### CAUSE-10 Why, in Plain Words

**Each stall says why it happened, in a few plain words, when the lines where Home Assistant was held say so: starting a process, rendering a template, reading the data it received, calculating, waiting on the network, reading or writing a file, using a database, writing to the log, saving its data, sending updates to open dashboards, or loading code; and for a pile-up, many things waiting at once.** Garbage collection needs none: its name says it (rule [CAUSE-07](#cause-07-pythons-garbage-collection)). James, 14 December 2026: "If an integration stalled, why."
- **Read from the stall's own lines,** by their files and functions: the first reason in the order above that any line names. Starting a process comes first, since a command's whole stall is spent there. Nothing new is read while Home Assistant is held, and nothing is kept: the reason is worked out when it is shown, so a stall kept before 0.0.7 has one too.
- **On the developer's house** (10.8 days, 4,285 stalls), 95% have a reason: the earthquake feed reading the data it received, an image integration calculating, scripts rendering templates. Those left are where no line says (Home Assistant's own code, an integration's own logic).
- **Not given** for a wait for the workers, which names whose jobs waited instead. A pile-up's reason is "many things waiting at once"; in the list its own tag already says so, and the reason is shown with a run or command it held.
- **Added after the developer's house showed stalls with none** (14 December 2026): Device Sentinel saving its data, and Home Assistant's connection to open dashboards. The add-on store's own logic still has none: no line says why, so none is guessed.
- **Shown** beside the stall in the list, as "Why" on Details, and in the diagnostics as `why`.

*Proof:* [`test_cause.py`](../tests/test_cause.py) (a real Command Line sensor: starting a process), [`test_dashboard.py`](../tests/test_dashboard.py), [`check_views.js`](../tools/panel_checks/check_views.js).

### CAUSE-11 The Steps Inside a Stall, Timed or Sampled

**While monitoring is on, a stopwatch at four of Home Assistant's hand-off points times each step inside a stall: each state saved, with every listener it calls, each template a tracker renders, each automation set off, and each step of a script or an automation's actions. When a stall ends, the steps that ran inside it become its outline: each step's depth, kind, name and time, in the order they began.** James, 21 December 2026: "use an outline type format and show the latency of every step". A cause names where the loop was held (rule [CAUSE-02](#cause-02-named-by-integration)); a template rendered inside an integration's state save is counted under that integration, and its tracker calls the template's owner only after rendering, so the owner is never on the stack. On a tester's Raspberry Pi 4, 137 of 200 stalls named ESPHome where a template over every ESPHome entity did the work.
- **Automations and script steps** are coroutines: each stretch of one between two waits is timed as a step, so a delay or a wait is never counted. An automation is named by its entity, and covers its trigger and conditions. A script step is named by its script's or automation's name, its number and its alias, else the action it calls, else its kind: "Morning lights, step 2: light.turn_on". Home Assistant runs an automation's actions in a task of their own, so a step is named with its automation rather than drawn under it.
- **Named, never read:** a state saved is named by its entity; a template by the entity whose action its tracker calls, or as a template trigger's, a condition's, a script's wait's, an open dashboard's when a card on one holds it, or else as a template of the integration that asked for it. Never a value, an attribute or a template's text (rule [CAUSE-04](#cause-04-names-never-values)).
- **Kept for a few seconds:** the newest 4,096 steps of a millisecond or longer, by name. A shorter step explains nothing alone, but hundreds of them hold the loop together, so the outermost ones are added up by kind, their number and time; so are the outermost of those let go when more than 4,096 came.
- **Garbage collection is a step of its own,** where it ran, from Python's own report on the loop's thread (rule [CAUSE-08](#cause-08-garbage-collection-inside-a-stall)): it is no integration's own work. On James's house, 17 to 22 December 2026, 19 stalls named for an integration held 11.3 s of garbage collection in 13.4 s.
- **Which steps: those of the piece of work that held the loop, and no other's.** Each step kept by name carries asyncio's own handle for the callback it ran in, held weakly, and the turn of the loop it ran in, the time asyncio works out once a turn; the watchdog hands over both for the callback it saw, and only steps with the same two are taken, with every step inside them. The handle alone is not enough: a network connection, such as MQTT's or an open dashboard's, has one handle for every message it reads, and runs it once a turn. By the handle alone, 11 of 12 stalls while reading a connection held an earlier message's steps, and were up to 0.12 s too long; by both, none. Whatever else the loop ran just before or just after is left out, however close. The steps too short to keep are many, so whose they are is read once eight come within a fiftieth of a second; fewer than that count only while the stall was seen. If the handle could not be read, only steps that ran between the first and last sighting are taken. Issue 5, 24 December 2026: a stall that was all Chauffage's own code was drawn with a boiler, a UPS and a shed under it, because steps were chosen by time alone. Of 188 simulated stalls amid other work, 182 held rows that were not theirs; none does.
- **Only the event loop's own thread is timed.** Some integrations save states from a worker thread, which Home Assistant allows; such a step holds the worker, not the loop, and one that overlapped the loop's own left the depth wrong until the next restart, so no stall had any steps.
- **How many are listed.** The 40 longest are listed; the rest are said in one row for each kind, "110 more: states saved", with their time, never more than the time the stall has left. So the stall's own code is only what no step holds (found by the attack on 0.0.9, 22 December 2026: 150 states of 2 ms showed 81 of 314 ms and called the rest the integration's own code).
- **Worked out in one pass,** since it is done on the event loop: a minute's stall of 6,000 samples, each different, in 11 ms on the build machine, and 4,096 timed steps in 3 ms. The first way compared each step with every other: 6.4 s and 0.38 s, a stall of its own.
- **Sampled, when the budget asks** (rule [BUD-11](Rulebook__12_BUD_Budget.md#bud-11-the-stall-outline-gives-way-in-two-steps)): nothing is timed; the watchdog reads the stalled loop's stack every hundredth of a second and notes the same hand-off points, named the same way. Each point's time is the time it was seen, inner points under outer ones, each once, in the order first seen. The time before the stall was first seen, up to a look, comes first as "not attributed"; then garbage collection, which no sample can see, from Python's report. A callback that waits without working, such as a blocking sleep, can be first seen up to three looks late (rule [LOOP-09](Rulebook__02_LOOP_Main_Loop.md#loop-09-the-watchdog-times-each-stall)), and its "not attributed" is that much longer.
- **Kept with the stall** in the file with how it was taken, "timed" or "sampled", and shown in the diagnostics as `outline_mode` and `outline`. A timed stall with no step a millisecond or longer has none.
- **Its cost:** each call through a stopwatch is counted, and the processor time one adds is measured when the stopwatch is put in place, so the calls count in Latency Sentinel's own cost (rule [LOOP-08](Rulebook__02_LOOP_Main_Loop.md#loop-08-its-own-cost-is-counted)). 0.41 µs a call on the build machine.
- **A place not as expected** is left alone and said once in the log; monitoring switched off gives each place back.
- **Shown on Details** (rule [DASH-18](Rulebook__13_DASH_Dashboard.md#dash-18-details)) under "Each Step Inside It": the stall at the top, then each step under the step that called it, then "Its own code", the stall's time that no step holds. Each step has a dot joined to its parent's dot by one unbroken line, its time and a bar against the whole stall. Each time under a second is in milliseconds, to a tenth under 10 ms ("2.2 ms", "17 ms"), since most steps take a few. A state saved reads "State saved: Porch light", a template "Template rendered for Quakes nearby", an automation "Automation set off: Quake alert", a script step "Script step: Quake alert, step 2: notify.mobile_app_phone", each by the name Home Assistant shows with its entity ID beside it. A sampled outline says so and what "Not attributed" means; a stall with none says why there may be none. James, 21 December 2026: "it would need to be presented better, with lines connecting it."

*Proof:* [`test_outline.py`](../tests/test_outline.py), [`test_dashboard.py`](../tests/test_dashboard.py), [`check_views.js`](../tools/panel_checks/check_views.js).
