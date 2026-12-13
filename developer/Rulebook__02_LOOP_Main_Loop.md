# Latency Sentinel Rulebook: Main Loop (LOOP)

*Version: rulebook, 12 December 2026, on Latency Sentinel 0.0.6. Index and how the IDs work: [Main__Rulebook.md](Main__Rulebook.md).*

This section covers how Latency Sentinel sees that Home Assistant itself stalled: the check that runs once a second, the heartbeat that times each stall, work piling up, slow updates and commands Home Assistant held, what is recorded, and what it costs. What Home Assistant was running is under [CAUSE](Rulebook__05_CAUSE_Causes.md). The sensors that show it are under [CFG](Rulebook__08_CFG_Settings.md); the diagnostics download is under [STOR](Rulebook__09_STOR_Storage.md).

### LOOP-01 The Once-a-Second Check

**While monitoring is on, a check is due on Home Assistant's event loop once a second, on a fixed schedule.** Each check is due one second after the one before, so the schedule does not drift with each late check. A check that runs more than a second late does not trigger a burst of catch-up checks: the next is due one second after it ran.
- **It is scheduled on the loop directly,** not through a Home Assistant timer helper, so the check costs one scheduled call a second and nothing else.

*Proof:* [`test_loop_watch.py`](../tests/test_loop_watch.py).

### LOOP-02 How Late the Check Ran Is Counted

**Each check records how late it ran: the loop's own clock when it ran, minus when it was due, and counts it in a range of lateness:** under 1 ms, 1 to 10 ms, 10 to 50 ms, 50 to 100 ms, 100 to 250 ms, 250 to 500 ms, 0.5 to 1 s, 1 to 2 s, 2 to 5 s, and 5 s or more. These counts are the spread of how late Home Assistant runs.
- **The check does not time a stall.** It sees only the part of a stall after the moment it fell due, and with one check a second that moment can land anywhere in the stall's first second, so a 1.4-second stall reads anywhere from 0.4 to 1.4 seconds. The heartbeat times stalls instead (rule [LOOP-09](#loop-09-the-heartbeat-times-each-stall)).
- **Times use the loop's own monotonic clock,** never the wall clock, so a clock change is never read as a stall (rule [CODE-07](Rulebook__11_CODE_Code_and_Tests.md#code-07-timing-tests-use-real-clocks)).

*Proof:* [`test_loop_watch.py`](../tests/test_loop_watch.py).

### LOOP-03 What Is Recorded as a Stall

**A stall is recorded when the watchdog sees one callback hold the event loop at two looks in a row: when it ended, how long it lasted, and what Home Assistant was running.**
- **A late check the watchdog did not see is a stall too.** A check 0.1 seconds or more late, with no watchdog stall reported within half a second either side of it, is recorded as a stall seen by the check: its length is the check's lateness, a lower bound. It was shorter than two looks, held where the watchdog could not look, such as inside compiled code, or was two shorter stalls back to back. Its cause is the code one look saw running during it, if any (rule [CAUSE-01](Rulebook__05_CAUSE_Causes.md#cause-01-a-stall-names-what-was-running)), and otherwise unknown. Each stall says which saw it.
- **Back-to-back stalls are not counted twice.** The watchdog's last eight stall reports are remembered, so a stall reported after a late check, while the check waits to be settled, cannot hide the watchdog's report of the same stall. In the developer's house, LLM Vision held the loop several times in a second, the settling waited behind it, and one stall was recorded twice, the second time as "unknown" (6 December 2026, 03:39:26).
- **The 0.1-second floor is provisional.** The counts of lateness give the real spread, and the floor is set from them before the dashboard shows a count of stalls.

*Proof:* [`test_watchdog.py`](../tests/test_watchdog.py).

### LOOP-04 Start-Up Stalls Are Kept Apart

**A stall that happens while Home Assistant is still starting is recorded and marked as a start-up stall, and kept out of the sensors.** Every start stalls while integrations load, and a nightly restart would otherwise make each day's worst stall a start-up stall.

*Proof:* [`test_loop_watch.py`](../tests/test_loop_watch.py).

### LOOP-05 Today Ends at Local Midnight

**"Today" is the day in Home Assistant's own time zone, and the record of today starts again at local midnight.** The counts since monitoring started run on across midnight. Turning monitoring on again on a later day also starts today again.

*Proof:* [`test_loop_watch.py`](../tests/test_loop_watch.py).

### LOOP-06 Off Means Gone

**When monitoring is switched off, the check and any late check waiting to be settled are cancelled, the midnight and hourly listeners removed, and the watchdog's thread told to stop; it ends within one heartbeat. Latency Sentinel then has nothing scheduled, nothing listening and nothing running.** Unloading Latency Sentinel does the same. The thread is never waited for on the event loop, since waiting there would itself be a stall.

*Proof:* [`test_loop_watch.py`](../tests/test_loop_watch.py), [`test_watchdog.py`](../tests/test_watchdog.py), [`test_switch.py`](../tests/test_switch.py).

### LOOP-07 The Record Is Capped

**Today's stalls are held in memory up to 5,000; past that the oldest go and the newest stay, and every stall is still counted, measured and written to the database. The diagnostics download lists the newest 200.** A house that stalls every second cannot grow Latency Sentinel's memory without limit. Ruled by James, 12 December 2026 ("good. build the fix."), replacing a limit of 200 held: past the 200th stall of a day, the automation and command watches, which judge from what is held, saw no later stall. On the developer's house that was every day from about 11:20, with no run flagged after it on 10 and 11 December (0 of 1,315 and 0 of 1,374 runs).
- **Its memory, measured:** about 1 KB a stall held, so 5,000 hold about 5 MB; about 400 a day hold about 0.4 MB.

*Proof:* [`test_loop_watch.py`](../tests/test_loop_watch.py), [`test_automations.py`](../tests/test_automations.py), [`test_commands.py`](../tests/test_commands.py), [`test_dashboard.py`](../tests/test_dashboard.py).

### LOOP-08 Its Own Cost Is Counted

**Latency Sentinel measures its own cost and the diagnostics download reports it, so its cost on a real house is read, never estimated** (rule [REL-05](Rulebook__10_REL_Releases.md#rel-05-its-own-cost-measured-and-published)).
- **On the event loop:** the time each check and each heartbeat answer takes, with the count, the mean and the longest of each.
- **In the watchdog's thread:** the processor time the thread has used.
- **Writing the database:** the processor time each write takes in Home Assistant's worker thread.
- **Reading automation runs:** the time spent on the event loop hearing each run start and reading its trace (rule [AUTO-02](Rulebook__03_AUTO_Automations_and_Scripts.md#auto-02-heard-as-it-starts-read-once-finished)).
- **Setting up:** how long setting up took, each part's time (opening the database, reading today back, reading versions, setting up its entities, adding the dashboard), and Latency Sentinel's own work on the event loop in it. The rest of a part's time was spent waiting, on a worker thread or for the event loop while Home Assistant started other integrations (James's house, 8 December 2026: Home Assistant timed set-up at 2.4 s during a start).
- **The span:** each figure counts from when Latency Sentinel was loaded, and says so, apart from the "since monitoring started" counts, which start again each time monitoring is switched on.
- **Per hour, on the quarter hour:** on each quarter hour (:00, :15, :30, :45), the processor time used over the last 15 minutes, by the checks, the watchdog's thread, reading runs and the database's writes together, is given as seconds per hour: the budget's own figure (rule [BUD-02](Rulebook__12_BUD_Budget.md#bud-02-how-the-cost-is-measured)), so a step and the sensor's line can be read side by side (James, 7 December 2026). No figure is given until 15 minutes have been measured, so the busy minutes of a start never stand for a quarter hour. Home Assistant's statistics keep each hour's mean, lowest and highest. 96 values a day.
- **The last hour:** on the hour, the processor time actually used over the clock hour just ended, measured and not scaled, with the hour it covers. The first after monitoring starts covers the part of the hour it was on.
- **What it leaves out:** the time the operating system spends waking the thread outside it. On the build machine the whole process's processor time was about a tenth more than the two figures together.

*Proof:* [`test_loop_watch.py`](../tests/test_loop_watch.py), [`test_watchdog.py`](../tests/test_watchdog.py), [`test_diagnostics.py`](../tests/test_diagnostics.py), [`test_own_cost.py`](../tests/test_own_cost.py).

### LOOP-09 The Watchdog Times Each Stall

**While monitoring is on, a watchdog thread looks each 0.1 seconds at which callback Home Assistant's event loop is running.** The same callback seen at two looks in a row has held the loop for at least a tenth of a second: a stall. When it is no longer seen, the stall is over.
- **Why 0.1 seconds, not 0.2** (James, 4 December 2026, 19:34): a look each 0.2 seconds was tried in the developer's house for six and a half hours. It cut Latency Sentinel's cost from 7.07 to 3.89 seconds an hour, but a stall's length could then only be told to within 0.2 seconds: 89 of 94 stalls the watchdog timed read exactly 0.40 seconds. "The gain was small and the loss of information was great." The record is in the project notes, `Project__0_0_3.md`.
- **The budget may make the look coarser,** 0.15 or 0.2 seconds, never finer (rule [BUD-04](Rulebook__12_BUD_Budget.md#bud-04-stall-watching-gives-way-by-looking-less-often)). Each stall keeps the look it was seen at.
- **A stall too short to be seen at two looks** is timed by the check, and named by the one look that saw it, if one did (rule [LOOP-03](#loop-03-what-is-recorded-as-a-stall)).
- **An idle loop is not read at most looks.** Each look first reads the loop's own processor clock. When the loop used under 0.005 seconds of processor time since the last look, and nothing was running at the last look, the look skips reading every thread's position, except that every third look reads in full whatever the clock says. In the developer's house, 98.5 percent of looks found the loop idle, and reading every thread's position was 53 of a look's 177 millionths of a second (5 December 2026).
- **Why every third look reads in full:** a blocking network or disk call holds the loop without using processor time, so the clock alone would call it idle. Such a stall is still seen and named; its start is known only to within the three looks, so its length is within three looks rather than one. A stall that keeps the loop working is timed as before.
- **Its length:** the looks bound its start and its end to within one look each; the middle of the shortest and longest it can have been is recorded, within one look of the truth.
- **The thread asks nothing of the loop.** It reads which code the loop is running from outside it, so a free loop is never woken for it; the loop hears from the thread only when a stall has ended.
- **An idle loop is not walked.** When the loop's innermost frame is its wait for the next event, the look ends there.

*Proof:* [`test_watchdog.py`](../tests/test_watchdog.py).

### LOOP-10 A Stall That Holds All of Python

**Some code holds the whole of Python, not only the loop: one long call into compiled code, or Python clearing out memory. The watchdog cannot look while it lasts, so its next look comes late, and a look two and a half looks or more after the last, 0.25 seconds at the finest look, is recorded as a stall of that kind.**
- **Its length:** the hold began after the last look and ended as the late look woke; the middle of what it can have been is recorded, within one look of the truth.
- **Seen once:** a hold inside a callback the watchdog was already timing as a stall, or one still running at the late look or the look after, is part of that stall and is timed as an ordinary one (rule [LOOP-09](#loop-09-the-watchdog-times-each-stall)) and not recorded twice. The once-a-second check does not record it again either (rule [LOOP-03](#loop-03-what-is-recorded-as-a-stall)).
- **What saw it:** recorded as seen by "held".
- **Its cost:** nothing at each look beyond the look itself; the clock of rule [CAUSE-07](Rulebook__05_CAUSE_Causes.md#cause-07-python-clearing-out-memory) runs only when Python clears out memory.

*Proof:* [`test_watchdog.py`](../tests/test_watchdog.py).

### LOOP-11 Where a Look's Time Goes

**Each look times its own parts, and the diagnostics download shows each per look, in millionths of a second, beside the look's whole processor time: reading every thread's position, walking the event loop's stack, reading the loop's processor clock, the whole of the look awake in Python, and the rest, which is the thread going to sleep and waking. It also shows how often a look finds the loop busy, how often a look reads every thread's position in full, and how much later than asked the thread wakes, on average.** The watchdog is most of Latency Sentinel's cost, so what is cut from it is chosen from these figures, measured on a real house, not guessed (James, 5 December 2026).
- **Its own cost:** four readings of a fast clock a look, each well under a millionth of a second.
- **Waking late** includes any time the thread waited for Python while another thread held it, so it rises with holds and stalls.

*Proof:* [`test_loop_watch.py`](../tests/test_loop_watch.py).

### LOOP-12 Work Piling Up

**Home Assistant can be held up without any one piece of work holding it: many short pieces queued faster than it runs them, so a new piece waits its turn. At each look the watchdog reads how many pieces of work are waiting and keeps an eye on the newest of them. Seen still waiting at two looks or more while no one piece held the loop, it waited as long as a stall does, and is recorded as one: work piling up, timed as LOOP-09 times a stall, to within a look at each end, at or past the floor of LOOP-03.** James's ruling of 5 December 2026: "We need to watch anything that causes latency and be able to report it", work piling up first.
- **Named for whose work was waiting:** when the pile-up is first seen, up to 200 waiting pieces of work are read from the front of the queue, each for the code it will run (for a task, the code it is awaiting, not asyncio's), and counted by integration as CAUSE-02 names them. They are read again each time the queue has grown to twice what it was at the last reading, so a pile-up that grows is named for what it grew with. Python's own helpers are named for whom they work: clearing up after a finished task, and handing a result to a task waiting on it, are the task's integration's. Work that is no integration's is named for what it is: a library's, as CAUSE-02 names libraries; Python's own event loop, when only asyncio's code can be read; or clearing up finished work, when what finished can no longer be read, such as a worker thread's result or a task that finished without waiting. None of these is a cause. The cause is the integration with at least half of the work counted; when none has, the pile-up is named "Many sources", and "Not known" only when none of the work could be read. The three owners with the most are kept with their counts, and the most pieces seen waiting at once. Work whose owner cannot be read at all is counted as not known (rule [CAUSE-05](Rulebook__05_CAUSE_Causes.md#cause-05-an-unknown-cause-is-said-to-be-unknown)). Under a start-up-like load on the build machine, 11% of waiting work was left not known, against 99% when only the code each piece will run was read, and 6.6 of those 11 points were the test's own code, rightly no integration's.
- **Never counted twice:** work waiting while one piece holds the loop, or while all of Python is held, waits on that stall, which is recorded as itself (rules [LOOP-09](#loop-09-the-watchdog-times-each-stall), [LOOP-10](#loop-10-a-stall-that-holds-all-of-python)). A late check across a pile-up is the same pile-up (rule [LOOP-03](#loop-03-what-is-recorded-as-a-stall)), even when the pile-up goes on long after the check: a late check while work is still piling up waits for the pile-up to end before it is settled. A pile-up that goes on is one pile-up for its whole length: when the piece watched has run and work is still waiting, the newest piece then is watched in its turn, and the pile-up goes on while each watched piece waits a look or more. It ends when the queue empties or a watched piece runs within a look, and is timed from before the first look that saw its work waiting to the look that found its last watched piece gone. A stall starting during a pile-up ends the pile-up where its last watched piece was found gone.
- **Exact, with a safe fallback** (James, 9 December 2026): the queue is read inside Home Assistant's event loop. If it is not where it is expected, work piling up is not recorded, one message in the log asks the user to report it at the issues page, and every other stall is recorded as before.
- **Its own cost, measured on the build machine:** a look with nothing waiting reads the queue's length and no more, and no difference in a look's time could be measured over twelve runs, six with it and six without. A look while work is waiting costs 0.2 to 0.6 millionths of a second with 5 pieces waiting and 3 to 8 with 500, the spread being the build machine's own from run to run. Naming whose work was waiting costs about 320 millionths of a second for 200 pieces of mixed work (plain functions, partials and tasks being woken), once when a pile-up is first seen and once each time the queue doubles; where each file's code lives is read once and kept. Too small to take a place on the budget's ladder of what gives way first (rule [BUD-03](Rulebook__12_BUD_Budget.md#bud-03-what-is-kept-at-full-detail)).

*Proof:* [`test_pile_up.py`](../tests/test_pile_up.py), [`check_today.js`](../tools/panel_checks/check_today.js), [`check_views.js`](../tools/panel_checks/check_views.js).

### LOOP-13 Waits for the Worker Threads

**Home Assistant runs slow jobs on a pool of worker threads so that they do not hold the event loop. When every worker is busy, a new job waits in line for one, and the integration that asked for it runs late, while Home Assistant still responds. At each look the watchdog reads how many jobs are waiting. Jobs found waiting at two looks or more, with every worker busy, are a wait for the workers, timed as LOOP-09 times a stall, to within a look at each end, at or past the floor of LOOP-03, one wait for as long as the line stays full.** James's ruling of 9 December 2026: listed, but kept out of the count of stalls and the time held up.
- **Listed, never counted** (James, 9 December 2026, 19:24): a wait for the workers is listed on Stalls with its own kind, "Workers Busy", and opens on Details, but it is not counted in the stalls, the time held up, the longest stall, any cause's share, the hours of When, the sensors, or the stalls a run fell in. Home Assistant could still respond.
- **Named for whose jobs held the workers:** the waiting jobs cannot be named, since Python keeps them where they can only be counted. The busy workers are read instead, each for the integration whose code it runs, as CAUSE-02 names a stall, else the library, else not known; when the wait is first seen and again each time the line has doubled. Named for the integration with at least half of the busy workers, as LOOP-12 names a pile-up, and the three with the most kept with their counts, with the most jobs seen waiting.
- **Never counted twice:** while all of Python is held, no worker runs either; that hold is recorded as itself (rule [LOOP-10](#loop-10-a-stall-that-holds-all-of-python)), and a wait it falls in is not recorded.
- **Exact, with a safe fallback** (as LOOP-12): the pool is read where asyncio keeps the loop's pool of workers. Until the loop has one, it is asked for again at each look. If it is not what is expected, waits for the workers are not recorded, one message in the log asks the user to report it at the issues page, and every other stall is recorded as before.
- **Its own cost, measured on the build machine:** a look reads the line's length and the number of workers, 78 billionths of a second, and 235 while jobs wait. Reading whose jobs 64 busy workers run costs about 59 millionths of a second, once when the wait is first seen and once each time the line doubles; where each file's code lives is read once and kept. Too small to take a place on the budget's ladder (rule [BUD-03](Rulebook__12_BUD_Budget.md#bud-03-what-is-kept-at-full-detail)).

*Proof:* [`test_workers_busy.py`](../tests/test_workers_busy.py), [`check_today.js`](../tools/panel_checks/check_today.js), [`check_chips.js`](../tools/panel_checks/check_chips.js), [`check_views.js`](../tools/panel_checks/check_views.js).

### LOOP-14 The Recorder Falling Behind

**Home Assistant's recorder writes each change to the database in its own thread, from a line of its own. When changes come faster than it writes, or a backup holds the database, the line grows and history falls behind, while Home Assistant still responds. At each look the watchdog reads the line's length. While writes wait, it puts a marker in the line at each look; when the recorder reaches a marker, the marker's wait is how far behind history was when it was sent. An episode ends when the line is empty and every marker sent has been reached. One that fell 5 seconds behind or more is kept as a happening, never as a stall:** how far behind, for how long writes waited, the most writes seen waiting, and whether a backup held the database or the database was being upgraded. Ruled by James, 10 December 2026.
- **To the millisecond:** how far behind and for how long are kept in milliseconds and shown with two decimals under 10 seconds, one under a minute, and in minutes and seconds past that: "History 6.62 s behind for 1 min 10 s, 8,400 writes waiting, while a backup held the database".
- **Never counted:** not in the stalls, the time held up, the longest stall or any figure. It is listed on Stalls as a Database line (rule [DASH-19](Rulebook__13_DASH_Dashboard.md#dash-19-coloured-lines-and-their-key)).
- **Markers held in check:** at most 1,000 are in the line at once, none is sent while all of Python is held (rule [LOOP-10](#loop-10-a-stall-that-holds-all-of-python)), and none while no write waits. A marker asks the recorder to save nothing, so it never forces a write.
- **What the recorder was doing:** when the oldest write still waiting has waited 5 seconds, and again each time that wait doubles, the watchdog reads the recorder's thread and notes the step it is on: saving to the database, preparing changes to save, working out long-term statistics, purging old history, tidying the database, checking or making its connection, waiting for Home Assistant to finish starting, upgrading the database, held for a backup, or running an integration's work. The step seen most is told with the line, "…, while the recorder was saving to the database". A backup or an upgrade is told as before. Never read while all of Python is held. Each read costs about as much as one look of the watchdog, about 7 reads for a 5-minute stop. Ruled by James, 10 December 2026.
- **The recorder stopping:** once a second the watchdog asks whether the recorder is still recording. One that stopped while Home Assistant runs, as it does when its line fills and memory runs low, is kept once as a Problems line, and a card in Settings, "The recorder stopped recording", stays until Home Assistant restarts. Stopping as Home Assistant stops is not told.
- **Exact, with a safe fallback:** without the recorder, nothing is watched. If the recorder is not what is expected, one message in the log asks the user to report it at the issues page, and every other stall is recorded as before. Stored history needs no change: lengths were already kept to the millisecond.
- **Its own cost, measured on the build machine:** a look reads the line's length, about 130 billionths of a second. While writes wait, a look with its marker costs about 1.4 millionths of a second, and the recorder spends 0.2 millionths on each marker. In a test Home Assistant, a burst of 5,000 changes drained in 9.1 to 11.5 seconds without markers and 9.9 to 10.8 seconds with 100 of them: no difference that could be measured. Too small to take a place on the budget's ladder (rule [BUD-03](Rulebook__12_BUD_Budget.md#bud-03-what-is-kept-at-full-detail)).

*Proof:* [`test_recorder_behind.py`](../tests/test_recorder_behind.py), [`test_recorder_live.py`](../tests/test_recorder_live.py), [`check_views.js`](../tools/panel_checks/check_views.js).

### LOOP-15 Slow and Failing Updates

**Many integrations ask a device or a service for new data on a timer, through one of two places in Home Assistant: an integration's shared fetcher refreshing, or a polled entity updating. While monitoring is on, Latency Sentinel times every update in both places: when it starts, when it ends, and whether it failed. An update is listed when it failed or timed out, or took longer than its own interval, so its data fell behind; one with no interval is listed from 10 seconds, Home Assistant's own warning point.** Ruled by James, 10 December 2026, points 1 to 5; slow by its interval alone, 19:46, after Ping in the developer's house, every 30 s and 11 to 19 s when a host did not answer, gave 377 lines in an evening.
- **Told once:** a source that keeps failing is told when it starts failing and again when it works, with how many times it failed and for how long, "TP-Link could not update switch.porch_light", then "TP-Link updating switch.porch_light again, after 144 failures over 23 h 50 min". A slow source is told the same way, with its usual time, and again when it is back to its usual pace.
- **Named for the integration:** a polled entity is named with its entity ID; a fetcher by its integration only, never by its own name, which can hold an address (rule [EVT-06](Rulebook__14_EVT_Events.md#evt-06-domains-never-titles)).
- **Usual time:** the middle of a source's last 30 updates, once it has had 10, as an automation's normal is (rule [AUTO-05](Rulebook__03_AUTO_Automations_and_Scripts.md#auto-05-its-normal-is-kept-beside-it)). Slower than usual is shown, never listed by itself.
- **Left out:** a fetcher's first refresh while its integration sets up (a failure there is told as the integration failing to load, rule [EVT-02](Rulebook__14_EVT_Events.md#evt-02-what-is-kept)), an update while Home Assistant stops, and an entity that is not polled.
- **Counted for the day:** each integration's updates, failures, slow updates, usual and longest time, in the database (rule [STOR-04](Rulebook__09_STOR_Storage.md#stor-04-what-it-keeps)) and in the diagnostics download.
- **Never in the way:** the stopwatch changes nothing an update does, and its own bookkeeping never raises: a fault in it is dropped, so it cannot stop another integration's update. It is put in place when monitoring starts and taken away when monitoring stops or Latency Sentinel unloads.
- **Exact, with a safe fallback:** if either place is not as expected, it is left alone, one message in the log asks the user to report it at the issues page, and the other place and everything else are still recorded.
- **Its own cost, measured on the build machine:** about 6.5 millionths of a second for each update, nothing between updates; 10,000 updates an hour cost about 0.065 s an hour. Too small to take a place on the budget's ladder (rule [BUD-03](Rulebook__12_BUD_Budget.md#bud-03-what-is-kept-at-full-detail)).

*Proof:* [`test_updates.py`](../tests/test_updates.py), [`check_views.js`](../tools/panel_checks/check_views.js).

### LOOP-16 Commands Home Assistant Held

**A command sent to a device, such as turning on a light, passes through one place in Home Assistant on its way to the device's integration. While monitoring is on, Latency Sentinel times each command there in three parts: the wait for its turn, Home Assistant's own code running for it, and the wait for an answer from outside Home Assistant (the device, its hub, its server or the network). A command is listed when Home Assistant held it for half a second or more: its turn, its own code, and any stall that overlapped its wait, together. Time alone never lists a command: a slow device is Device Sentinel's to judge.** Ruled by James, 30 November 2026 (Latency Sentinel times Home Assistant's side of a command and names the rest, with a pointer to Device Sentinel), and 11 December 2026, 09:50 and 10:14 (the three parts, and Latency Sentinel's own update timing beside them).
- **Its turn:** some integrations take only a few commands at once; a command waits for a free place before its integration starts it.
- **Home Assistant's own code:** each stretch the command's code runs on the event loop is timed, from when Home Assistant resumes it to when it next waits. A stall inside one of those stretches is the command's own.
- **Waiting outside:** what is left. A stall that overlapped the wait may have held the answer back once it arrived. Home Assistant cannot see when an answer reached the computer, so the most it can have held is told, "up to 0.40 s held by Earthquake", from the overlap less the command's own running time.
- **Queues inside an integration:** an integration can keep its own line of commands, such as ZHA's for the Zigbee radio, or a lock it shares with its updates, such as TP-Link's. Time spent there is counted as waiting, since Latency Sentinel cannot see inside. When the entity's own update was running as the command was sent (rule [LOOP-15](#loop-15-slow-and-failing-updates)), the line says so: for an integration with such a lock, that is the wait.
- **Who sent it:** the automation or script whose run sent it, when Latency Sentinel is timing that run (rule [AUTO-02](Rulebook__03_AUTO_Automations_and_Scripts.md#auto-02-heard-as-it-starts-read-once-finished)), or a person, from Home Assistant's own record of who asked. A script an automation called shares the automation's record, so of the runs that had started when the command was sent, the one that started last, the innermost, is named. A run started while the command waited, such as another branch of a `parallel:`, cannot have sent it (live test, 12 December 2026), nor can a run that had already finished, such as a script the sender called and waited for before sending (test package, 12 December 2026). The record of who asked is read once the command's own code has first run, when Home Assistant has just given it to the entity: Home Assistant clears it when the entity writes its state more than 5 s after the call, so read at the end it was gone for a voice satellite's 12.8 s announcement (the developer's house, 12 December 2026).
- **Commands to automations and scripts are left out:** running one is Home Assistant's own work, already timed as a run (rule AUTO-02), and its wait would be its own steps.
- **What a line keeps:** the entity, its device, who sent it, the three parts, the stall's integration, whether its update was running, and whether the command failed. These are what Device Sentinel will be able to show on the device's page from 0.0.7.
- **A wait under 10 ms is not named** in the line's words; the line ends at the time in Home Assistant.
- **Judged a second after it ends,** so a stall that ended with it has been recorded first, as an automation run is (rule [AUTO-08](Rulebook__03_AUTO_Automations_and_Scripts.md#auto-08-delayed-or-delaying)). A command shorter than half a second is only counted.
- **At most 500 lines a day:** a long stall can hold every command sent during it; past 500, commands are still counted, not listed.
- **Counted for the day:** each integration's commands, those held, and the longest, in the diagnostics download. Not kept in the database: the lines are.
- **Never in the way:** the stopwatch changes nothing a command does; errors and a cancelled command pass through unchanged, and its own bookkeeping never raises. It is put in place when monitoring starts and taken away when monitoring stops or Latency Sentinel unloads.
- **Exact, with a safe fallback:** if the place is not as expected, it is left alone, one message in the log asks the user to report it at the issues page, and everything else is still recorded.
- **Its own cost, measured on the build machine:** about 2 millionths of a second for each command (1.0 to 2.2 measured on the three Home Assistant versions), nothing between commands; 1,000 commands an hour cost about 0.002 s an hour. Seeing whether a command's own update is running adds nothing measurable to an update. Too small to take a place on the budget's ladder (rule [BUD-03](Rulebook__12_BUD_Budget.md#bud-03-what-is-kept-at-full-detail)).

*Proof:* [`test_commands.py`](../tests/test_commands.py), [`check_views.js`](../tools/panel_checks/check_views.js).

### LOOP-17 The Device's Answer, From Device Sentinel

**Device Sentinel measures how long a device takes to carry out a command and fires `device_sentinel_response`, one event per entity, once it knows the outcome. Latency Sentinel pairs each event with the command it timed, takes Home Assistant's own part out, and tells what is left: the time for the device to answer.** James, 12 December 2026, 11:20 ("There is one more detection we need to build and that is reading the Device Sentinel event"), and 19:34 (built the same evening as Device Sentinel's half, so both can be checked together). The event was agreed between the two projects on 12 December (Device Sentinel 11:09, 15:55 and 17:05; Latency Sentinel 15:48, 15:58 and 17:12), James passing the messages.
- **Each integration works alone.** Latency Sentinel only listens on Home Assistant's event bus, as any automation can; it never imports or reads Device Sentinel. With Device Sentinel absent nothing is heard and nothing else changes. Heard only while monitoring is on.
- **Every command is kept 5.5 minutes,** one length for all: Device Sentinel waits 60 s for a mains device and 5 minutes for a battery one. At most 2,000 are kept; past that the oldest go and are counted.
- **Paired by context, entity and time sent.** An automation run sends all its commands under one context, so the context alone is not enough: of the commands with the event's context and entity, the one sent nearest the event's `sent`, within 2 s, is it. An event with no such command, such as a `/set` sent from outside Home Assistant, is counted as unpaired and passed over. A command with no event is not a problem: Device Sentinel does not measure cloud, polled or optimistic entities, entities with no device, or a command that changes nothing.
- **Home Assistant's part** is the command's turn, its own code, and the most a stall can have held it (rule [LOOP-16](#loop-16-commands-home-assistant-held)), never the wait for an answer from outside, which on ZHA and Hue is the network itself. The device's time is `reported` less `set_message` on Zigbee2MQTT, and `reported` less `sent` less Home Assistant's part elsewhere.
- **An answer more than 5 s after the command may be someone at the switch.** Home Assistant keeps a command's context on an entity for 5 s, so a later answer cannot carry it, and neither integration can tell a slow device from a press on the wall switch. Such a line reads "seen on after 29.5 s; may include a press on the switch", and the answer is still counted in the device's figures, since the real slow answers are among them (agreed with Device Sentinel, 13 December 2026, 07:57; ruled by James, 07:56; found on the developer's house, where a switch was seen on 29.5 s after the command).
- **Kept in UTC,** as every other line is: Device Sentinel sends the house's local time (found on the developer's house, 13 December 2026).
- **Marked when a stall touched it:** a report that arrived while Home Assistant was held was stamped late, so the line names the stall's integration.
- **Told as a Commands line** when the device took 1 s or more, did not answer (`no_response`, with how long Device Sentinel waited) or refused (`failed`), for example "Command to light.hall from automation.hall_lights: 0.10 s in Home Assistant, 1.80 s for the device to answer (usually 0.42 s) (Device Sentinel)". A command a newer one replaced (`superseded`) is counted, not told. At most 500 lines a day. The 1 s line is Claude's choice, for James to rule.
- **Counted in the diagnostics** by integration: events, paired, each outcome, those a stall touched, those told, and the device's typical and longest time.
- **Its own cost, measured on the build machine:** about 1.2 millionths of a second to keep each command; 5.5 millionths of a second to read an event with a few commands kept, and 44 with the 2,000 most.

*Proof:* [`test_responses.py`](../tests/test_responses.py).

