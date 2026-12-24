# Latency Sentinel Rulebook: Storage (STOR)

*Version: rulebook, 24 December 2026, on Latency Sentinel 0.1.0. Index and how the IDs work: [Main__Rulebook.md](Main__Rulebook.md).*

This section covers what Latency Sentinel keeps, where, when it is written, how long it is kept, and how it can be read.

### STOR-01 Nothing Is Written to Disk Yet

Retired. Latency Sentinel keeps a database file from 0.0.2: rules [STOR-03](#stor-03-the-file) to [STOR-14](#stor-14-a-record-that-cannot-be-read).

*Proof:* retired.

### STOR-02 The Diagnostics Download

**The diagnostics download answers any question about a running Latency Sentinel. Latency Sentinel's own part carries nothing that identifies a household.** It holds: Latency Sentinel's version; the Home Assistant version, install type, processor architecture and Python version; whether monitoring is on and since when; the check interval, the heartbeat and the stall floor; the counts of lateness since monitoring started and for today; today's stalls, each with when it ended, its length, whether Home Assistant was starting, and what it was running; and Latency Sentinel's own cost.
- **Latency Sentinel's own times are in UTC.**
- **Home Assistant wraps every diagnostics download with its own details,** including the household's time zone, the host and the custom integrations installed. Latency Sentinel cannot leave them out. A person reporting a problem attaches the download to their GitHub issue, and is told what it holds first (James, 23 December 2026: "The proper way to send diagnostics is in the github issue.").
- **What Home Assistant was running is given as file, line and function names,** never the values the code was working on (rule [CAUSE-04](Rulebook__05_CAUSE_Causes.md#cause-04-names-never-values)).
- **The download does not hold the event loop:** building it only copies numbers already held.
- **The database:** its size, how many stalls and days it holds, when it was last saved, its version, and how many damaged files were set aside.

*Proof:* [`test_diagnostics.py`](../tests/test_diagnostics.py).

### STOR-03 The File

**Latency Sentinel keeps one SQLite file, `/config/latency_sentinel/latency_sentinel.db`, in a folder of its own, the way Device Sentinel keeps its files in `/config/device_sentinel/`.**
- **Apart from Home Assistant's own history database,** so neither waits on the other.
- **SQLite is built into Python,** so nothing is installed.
- **A fixed name and folder;** nothing is written under the public `www` folder.

*Proof:* [`test_database.py`](../tests/test_database.py).

### STOR-04 What It Keeps

**Eight kinds of record:**
- **Each stall:** when it ended, its length, whether Home Assistant was starting, what saw it, and its cause (integration, library, where, snapshots, and the entity or service call it was working on, rule [CAUSE-09](Rulebook__05_CAUSE_Causes.md#cause-09-the-entity-or-service-call-it-was-working-on)), with the local date; for work piling up, the most pieces of work seen waiting (rule [LOOP-12](Rulebook__02_LOOP_Main_Loop.md#loop-12-work-piling-up)).
- **Daily totals by integration:** for each day and each integration, the stalls, the start-up stalls, the worst and the total seconds stalled.
- **Each day:** the checks and their spread of lateness, and Latency Sentinel's own processor time that day.
- **Each automation and script run:** which it was, when it started, its stages, its own time, its normal, its three longest steps and whether each one's time is "at most", whether its trigger to start is "at most", the slowest step inside a script each of them waited for, and inside a script that script waited for, so a run read back after a restart shows what it showed before, the run that called a script, and the integrations whose stalls delayed it and those it caused (rule [AUTO-06](Rulebook__03_AUTO_Automations_and_Scripts.md#auto-06-runs-are-kept)).

- **Each integration's updates each day:** its updates, failures, slow updates, usual and longest time (rule [LOOP-15](Rulebook__02_LOOP_Main_Loop.md#loop-15-slow-and-failing-updates)).
- **Each answer from Device Sentinel paired with its command:** the entity, its device, integration and service, the outcome, who sent it, Home Assistant's part, the device's time, the device's usual time, how long Device Sentinel waited, how long a stall held the answer and whose stall it was, and how much of that hold fell inside Home Assistant's part and how much while the answer waited to be read (from layout 13, for the Devices view, rule [DASH-20](Rulebook__13_DASH_Dashboard.md#dash-20-devices)), whether the time is from Zigbee2MQTT's set message, whether the hub or network was down, whether it came more than 5 s after the command, and whether it was told (rule [LOOP-17](Rulebook__02_LOOP_Main_Loop.md#loop-17-the-devices-answer-from-device-sentinel)).
- **Each command sent to an entity:** when, the entity and its device, its integration, the action, who sent it, its time on Home Assistant's side in parts, how long a stall can have held it and whose, and whether it failed (from layout 16, rule [LOOP-19](Rulebook__02_LOOP_Main_Loop.md#loop-19-every-command-kept)); the step that sent it and what Device Sentinel said of its device (from layout 17).
- **What Device Sentinel says of each device now,** and the outages it has announced, rewritten whole at each write (from layout 17, rule [LOOP-20](Rulebook__02_LOOP_Main_Loop.md#loop-20-what-device-sentinel-says-of-each-device)).
- **Each integration's answers each day:** answers, paired, confirmed, no answer, failed, superseded, touched by a stall in all and by length of hold (under 0.5 s, 0.5 to 1 s, 1 s or more), told, and the device's times (up to 2,000) for the day's typical and longest.

*Proof:* [`test_database.py`](../tests/test_database.py).

### STOR-05 When It Is Written

**What Latency Sentinel measures is held in memory and written to the file in one batch: each Storage Write Interval when there are new stalls, at the top of each hour, at midnight, and when Home Assistant stops cleanly.** A quiet house writes once an hour.
- **Never on the event loop.** Opening, reading and writing the file run in Home Assistant's worker threads, so the file can never stall Home Assistant (rule [CODE-12](Rulebook__11_CODE_Code_and_Tests.md#code-12-nothing-blocking-on-the-event-loop)).
- **Each write is one transaction.** A power cut loses only what came after the last write, never the file.
- **The Storage Write Interval** keeps Device Sentinel's name and key, `storage_write_minutes`, with a shorter range: 1 to 20 minutes, 5 by default (rule [CFG-05](Rulebook__08_CFG_Settings.md#cfg-05-the-settings-screen)).
- **Its own cost counts:** the processor time the writes take is added to Latency Sentinel's own cost (rule [LOOP-08](Rulebook__02_LOOP_Main_Loop.md#loop-08-its-own-cost-is-counted)).

*Proof:* [`test_database.py`](../tests/test_database.py).

### STOR-06 How Long Each Is Kept

**Each stall, each automation run, each budget step and each event (rule [EVT-02](Rulebook__14_EVT_Events.md#evt-02-what-is-kept)) is kept 14 days. Each answer from Device Sentinel and each command is kept 14 days. Daily totals, each day's record, each integration's updates each day and each integration's answers each day are kept 365 days.** Older records are removed at each write.

*Proof:* [`test_database.py`](../tests/test_database.py).

### STOR-07 Writes Wait for a Backup

**While Home Assistant makes a backup, Latency Sentinel does not write its file,** so a backup never copies it half-written. A write already under way finishes before the backup starts; a write that falls due during the backup waits, and is made when the backup ends.

*Proof:* [`test_database.py`](../tests/test_database.py).

### STOR-08 Today Comes Back After a Restart

**When Home Assistant starts, today's record is read back before monitoring starts:** today's checks, stalls, worst stall and last stall, so the sensors carry on from where they were, today's counts of each integration's updates (rule [LOOP-15](Rulebook__02_LOOP_Main_Loop.md#loop-15-slow-and-failing-updates)), and today's counts of Device Sentinel's answers (rule [LOOP-17](Rulebook__02_LOOP_Main_Loop.md#loop-17-the-devices-answer-from-device-sentinel)), added to any heard before they were read. Only the stalls held in memory are read back, the newest 5,000 (rule [LOOP-07](Rulebook__02_LOOP_Main_Loop.md#loop-07-the-record-is-capped)); the day's counts come from its totals. The last stall is never one from start-up, so when every stall held came during start-up, the newest other is read on its own.

*Proof:* [`test_database.py`](../tests/test_database.py).

### STOR-09 A Damaged File

**A file that cannot be read is set aside, renamed `latency_sentinel.db.damaged-<UTC time>`, and a new file is started.** The house keeps being watched; the warning is logged once, and the diagnostics count the files set aside.

*Proof:* [`test_database.py`](../tests/test_database.py).

### STOR-10 The File's Own Version

**The file records the version of its layout: 19, which keeps with each budget step how the stall outline was kept (rule [BUD-11](Rulebook__12_BUD_Budget.md#bud-11-the-stall-outline-gives-way-in-two-steps)), and each stall's outline with how it was taken. Layout 18 kept each stall's timed steps (rule [CAUSE-11](Rulebook__05_CAUSE_Causes.md#cause-11-the-steps-inside-a-stall-timed-or-sampled)). Layout 17 kept with each command the step that sent it and what Device Sentinel said of its device, and what Device Sentinel says of each device now (rules [LOOP-19](Rulebook__02_LOOP_Main_Loop.md#loop-19-every-command-kept), [LOOP-20](Rulebook__02_LOOP_Main_Loop.md#loop-20-what-device-sentinel-says-of-each-device)). Layout 16 kept every command sent to an entity. Layout 15 kept what set off each automation run and each stall that held it (rule [AUTO-11](Rulebook__03_AUTO_Automations_and_Scripts.md#auto-11-what-set-a-run-off-and-what-held-it)); layout 14 kept the entity or service call each stall was working on (rule [CAUSE-09](Rulebook__05_CAUSE_Causes.md#cause-09-the-entity-or-service-call-it-was-working-on)); layout 13 kept how the recorder and the workers were watched at each budget step (rule [BUD-09](Rulebook__12_BUD_Budget.md#bud-09-the-first-step-a-lighter-watch-on-the-recorder-and-the-workers)) and where a stall held each answer from Device Sentinel. Layout 12 kept each answer from Device Sentinel and each integration's answers each day (rule [LOOP-17](Rulebook__02_LOOP_Main_Loop.md#loop-17-the-devices-answer-from-device-sentinel)); layout 11 kept each integration's updates each day (rule [LOOP-15](Rulebook__02_LOOP_Main_Loop.md#loop-15-slow-and-failing-updates)); layout 10 kept the most pieces of work seen waiting in a pile-up (rule [LOOP-12](Rulebook__02_LOOP_Main_Loop.md#loop-12-work-piling-up)); layout 9 kept whether a run's trigger to start is known only as "at most" (rule [AUTO-10](Rulebook__03_AUTO_Automations_and_Scripts.md#auto-10-late-timers)); layout 8 kept how long Python cleared memory inside a stall (rule [CAUSE-08](Rulebook__05_CAUSE_Causes.md#cause-08-garbage-collection-inside-a-stall)); layout 7 kept what happened in Home Assistant (rule [EVT-02](Rulebook__14_EVT_Events.md#evt-02-what-is-kept)) and the versions seen at the last start. Layout 6 kept the watchdog's look with each stall, and the budget's steps (rule [BUD-07](Rulebook__12_BUD_Budget.md#bud-07-each-step-is-recorded)); layout 5 kept each run's three longest steps; layout 4 kept script runs beside automation runs, with the run that called each and the slowest step inside a called script; layout 3 kept the stalls during a run as delaying it or caused by it; layout 2 added automation runs.** A stall in an older file has no look, and one kept before layout 14 names nothing it was working on; a run kept before layout 15 has no trigger and no stalls named, and no command was kept before layout 16; a command kept before layout 17 has no step and no word from Device Sentinel, and a stall kept before layout 18 has no steps. A budget step kept before layout 19 had the outline timed, the only way then. A budget step in an older file was watched at every look, the only way then, and an answer in an older file has no record of where a stall held it. Every run in an older file is an automation's. A layout-2 file's runs are brought up to date with each run that a stall held up counted as delayed, since layout 2 kept no stall a run caused. A file of an older layout is brought up to date when it is opened, keeping all it holds. A file of a newer layout, written by a later Latency Sentinel, is used as it is when it says this version can use it, and otherwise set aside as STOR-09 describes, never read wrongly.
- **Going back a version keeps the history, from 0.0.9 on.** Each file says the oldest layout that can read and write it, `readable_from_layout`: 19. A layout after 19 only adds columns, tables and keys, each with a default, so an older version uses what it knows, leaves the rest alone, and leaves the file's layout as it found it for the newer version to come back to. A change that could not be used so would raise that number, and is not made without James's ruling. James, 22 December 2026: "It is OK if we set the limit that you cannot downgrade below 0.0.9 and that it will work after that." 0.0.8 and older set a newer file aside (proven on James's own file, 22 December 2026).

*Proof:* [`test_database.py`](../tests/test_database.py).

### STOR-11 Removing Latency Sentinel Removes Its File

**When Latency Sentinel is removed from Home Assistant, its file and its folder are deleted,** apart from any damaged files set aside, which are left for the person to look at.

*Proof:* [`test_database.py`](../tests/test_database.py).

### STOR-12 "Last Saved At"

**The diagnostics say when the file was last written.** The time is kept in the file itself, written with each save, so it is still there after a restart or a power cut. After a power cut, what is in the file is what was saved by then, and nothing says Latency Sentinel stopped then (Device Sentinel's finding S10).

*Proof:* [`test_database.py`](../tests/test_database.py).

### STOR-13 Put in Order Each Week

**Once a week, after midnight's write, the file is put in order in a worker thread: SQLite refreshes what it knows of its tables, and a file at least a fifth empty is rewritten without the empty space.** James, 22 December 2026: "I would also propose that LS optimize its database once a week."
- **Only when a fifth is empty,** since space old records leave is used again by new ones. James's file, 25.8 MB, was 3% empty: rewriting it saved 1.3 MB and read no faster. After a busy spell had aged out, 146 MB, 83% empty, became 24.5 MB in 0.14 s on the build machine, another thread held at most 5.4 ms.
- **Only with room:** free disk of more than twice the file's size, since the file is copied as it is rewritten.
- **Never during a backup;** it waits for the next midnight (rule [STOR-07](#stor-07-writes-wait-for-a-backup)).
- **The day is kept in the file,** so restarts neither repeat it nor put it off. Its processor time counts in Latency Sentinel's own cost, and the diagnostics say when it was last done since loaded, how much was empty and what it saved, as `last_put_in_order`, and the day kept in the file as `put_in_order_on`.

*Proof:* [`test_database.py`](../tests/test_database.py).

### STOR-14 A Record That Cannot Be Read

**When the file is opened, each record holding a value of the wrong kind is taken out: a number that is none, a time or a date that is none, a list that is none. The rest is kept, the warning is logged once with how many, and the diagnostics count them as `unreadable_records_dropped`.** SQLite finds a file damaged as a file (rule [STOR-09](#stor-09-a-damaged-file)); one wrong value in a sound file it reads without a word, and it stopped the set-up, a view or the diagnostics.
- **Only the columns this version makes are judged,** so a later version's own are left alone (rule [STOR-10](#stor-10-the-files-own-version)).
- **A file that does not say its layout** is set aside as damaged.
- **Its cost:** SQLite looks through the file itself, in a worker thread: 80 ms for James's 25.8 MB file on the build machine, once at each start.
- **Nothing sound is taken:** 11 copies of James's file, 21 to 24 December 2026, lost no record.

*Proof:* [`test_database.py`](../tests/test_database.py).
