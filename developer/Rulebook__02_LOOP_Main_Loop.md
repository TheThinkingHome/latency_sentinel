# Latency Sentinel Rulebook: Main Loop (LOOP)

*Version: rulebook, 3 December 2026, on Latency Sentinel 0.0.2. Index and how the IDs work: [Main__Rulebook.md](Main__Rulebook.md).*

This section covers how Latency Sentinel sees that Home Assistant itself stalled: the check that runs once a second, the heartbeat that times each stall, what is recorded, and what it costs. What Home Assistant was running is under [CAUSE](Rulebook__05_CAUSE_Causes.md). The sensors that show it are under [CFG](Rulebook__08_CFG_Settings.md); the diagnostics download is under [STOR](Rulebook__09_STOR_Storage.md).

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

**A stall is recorded when the watchdog sees one callback hold the event loop for 0.1 seconds or more: when it ended, how long it lasted, and what Home Assistant was running.**
- **A late check the watchdog did not see is a stall too.** A check 0.1 seconds or more late, with no watchdog stall reported within half a second either side of it, is recorded as a stall seen by the check: its length is the check's lateness, a lower bound, and its cause is unknown. It was held where the watchdog could not look, such as inside compiled code, or was two shorter stalls back to back. Each stall says which saw it.
- **The 0.1-second floor is provisional.** The counts of lateness give the real spread, and the floor is set from them before anything is notified.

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

**At most 200 stalls are kept for today; past that, stalls are still counted and measured, but not listed one by one.** A house that stalls every second cannot grow Latency Sentinel's memory without limit.

*Proof:* [`test_loop_watch.py`](../tests/test_loop_watch.py).

### LOOP-08 Its Own Cost Is Counted

**Latency Sentinel measures its own cost and the diagnostics download reports it, so its cost on a real house is read, never estimated** (rule [REL-05](Rulebook__10_REL_Releases.md#rel-05-its-own-cost-measured-and-published)).
- **On the event loop:** the time each check and each heartbeat answer takes, with the count, the mean and the longest of each.
- **In the watchdog's thread:** the processor time the thread has used.
- **Writing the database:** the processor time each write takes in Home Assistant's worker thread.
- **The span:** each figure counts from when Latency Sentinel was loaded, and says so, apart from the "since monitoring started" counts, which start again each time monitoring is switched on.
- **Per hour and per minute:** on the hour, every hour, the processor time used over that hour, by the checks and the watchdog's thread together, is given as seconds per hour and per minute, the database's writes included. The first figure after monitoring starts covers the part of the hour it was on. Once an hour adds nothing to Home Assistant's history worth weighing.
- **What it leaves out:** the time the operating system spends waking the thread outside it. On the build machine the whole process's processor time was about a tenth more than the two figures together.

*Proof:* [`test_loop_watch.py`](../tests/test_loop_watch.py), [`test_watchdog.py`](../tests/test_watchdog.py), [`test_diagnostics.py`](../tests/test_diagnostics.py).

### LOOP-09 The Heartbeat Times Each Stall

**While monitoring is on, a watchdog thread asks Home Assistant's event loop for an answer each 0.1 seconds, and times how long the answer takes.** A loop that is free answers within a millisecond or two. A stalled loop answers when the stall ends, so the wait is the stall's length, short by at most one heartbeat.
- **The thread asks again only after the last question is answered,** so questions never pile up on a stalled loop.
- **The thread does nothing else while the loop answers,** apart from waiting.
- **Limit:** code that holds Python's lock inside a C library keeps the thread waiting too; the stall and its length are still recorded when it ends.

*Proof:* [`test_watchdog.py`](../tests/test_watchdog.py).
