# Latency Sentinel Rulebook: Main Loop (LOOP)

*Version: rulebook, 1 December 2026, on Latency Sentinel 0.0.1. Index and how the IDs work: [Main__Rulebook.md](Main__Rulebook.md).*

This section covers how Latency Sentinel sees that Home Assistant itself stalled: the check that runs once a second, what it records, and what it costs. The sensors that show it are under [CFG](Rulebook__08_CFG_Settings.md); the diagnostics download is under [STOR](Rulebook__09_STOR_Storage.md).

### LOOP-01 The Once-a-Second Check

**While monitoring is on, a check is due on Home Assistant's event loop once a second, on a fixed schedule.** Each check is due one second after the one before, so the schedule does not drift with each late check. A check that runs more than a second late does not trigger a burst of catch-up checks: the next is due one second after it ran.
- **It is scheduled on the loop directly,** not through a Home Assistant timer helper, so the check costs one scheduled call a second and nothing else.

*Proof:* [`test_loop_watch.py`](../tests/test_loop_watch.py).

### LOOP-02 How Late It Ran Is the Measure

**A check records how late it ran: the loop's own clock when it ran, minus when it was due.** When Home Assistant stalls across the moment a check is due, the check runs when the stall ends, so its lateness is the part of the stall after that moment.
- **Lateness is a lower bound.** A stall that starts between two checks and ends before the next one is due is not seen, and the part of a stall before the due moment is not counted. With a check each second, a stall of a second or more is always seen.
- **Times use the loop's own monotonic clock,** never the wall clock, so a clock change is never read as a stall (rule [CODE-07](Rulebook__11_CODE_Code_and_Tests.md#code-07-timing-tests-use-real-clocks)).

*Proof:* [`test_loop_watch.py`](../tests/test_loop_watch.py).

### LOOP-03 What Is Recorded as a Stall

**A check that ran 0.1 seconds or more late is recorded as a stall: when it ended, and how long it lasted.** Every check, a stall or not, is counted in a range of lateness: under 1 ms, 1 to 10 ms, 10 to 50 ms, 50 to 100 ms, 100 to 250 ms, 250 to 500 ms, 0.5 to 1 s, 1 to 2 s, 2 to 5 s, and 5 s or more.
- **The 0.1-second floor is provisional.** No house has a measured spread of lateness yet. The counts give that spread, and the floor is set from them before anything is notified.

*Proof:* [`test_loop_watch.py`](../tests/test_loop_watch.py).

### LOOP-04 Start-Up Stalls Are Kept Apart

**A stall that happens while Home Assistant is still starting is recorded and marked as a start-up stall, and kept out of the sensors.** Every start stalls while integrations load, and a nightly restart would otherwise make each day's worst stall a start-up stall.

*Proof:* [`test_loop_watch.py`](../tests/test_loop_watch.py).

### LOOP-05 Today Ends at Local Midnight

**"Today" is the day in Home Assistant's own time zone, and the record of today starts again at local midnight.** The counts since monitoring started run on across midnight. Turning monitoring on again on a later day also starts today again.

*Proof:* [`test_loop_watch.py`](../tests/test_loop_watch.py).

### LOOP-06 Off Means Gone

**When monitoring is switched off, the check is cancelled and the midnight listener removed: Latency Sentinel then has nothing scheduled and nothing listening.** Unloading Latency Sentinel does the same.

*Proof:* [`test_loop_watch.py`](../tests/test_loop_watch.py), [`test_switch.py`](../tests/test_switch.py).

### LOOP-07 The Record Is Capped

**At most 200 stalls are kept for today; past that, stalls are still counted and measured, but not listed one by one.** A house that stalls every second cannot grow Latency Sentinel's memory without limit.

*Proof:* [`test_loop_watch.py`](../tests/test_loop_watch.py).

### LOOP-08 Its Own Cost Is Counted

**Each check measures the time it spends itself, and Latency Sentinel keeps the count of checks, the total, and the longest.** The diagnostics download reports them, so its cost on a real house is read, never estimated (rule [REL-05](Rulebook__10_REL_Releases.md#rel-05-its-own-cost-measured)).

*Proof:* [`test_loop_watch.py`](../tests/test_loop_watch.py), [`test_diagnostics.py`](../tests/test_diagnostics.py).
