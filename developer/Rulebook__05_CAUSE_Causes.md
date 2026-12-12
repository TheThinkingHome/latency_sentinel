# Latency Sentinel Rulebook: Causes (CAUSE)

*Version: rulebook, 12 December 2026, on Latency Sentinel 0.0.3. Index and how the IDs work: [Main__Rulebook.md](Main__Rulebook.md).*

This section covers how Latency Sentinel names what Home Assistant was running when it stalled. How a stall is seen and timed is under [LOOP](Rulebook__02_LOOP_Main_Loop.md).

### CAUSE-01 A Stall Names What Was Running

**When the watchdog sees the same callback at two looks in a row, its thread takes a snapshot of what Home Assistant's event loop is running at that moment, and the stall carries it.** While the stall lasts, it takes another each second, up to five, since a long stall can move through more than one piece of code.
- **The snapshot is taken while the loop is stuck,** never after, so it shows the code that held it.
- **A callback seen at one look only** is too short for the watchdog to time. The look that saw it takes a snapshot, which costs nothing while the loop is waiting, as it is at most looks; the last 8 are kept. A stall the check then records names what that look saw, when the look fell within it (rule [LOOP-03](Rulebook__02_LOOP_Main_Loop.md#loop-03-what-is-recorded-as-a-stall)).
- **A stall no look saw** is recorded with its cause unknown (rule [CAUSE-05](#cause-05-an-unknown-cause-is-said-to-be-unknown)).

*Proof:* [`test_watchdog.py`](../tests/test_watchdog.py).

### CAUSE-02 Named by Integration

**A cause is named by the integration whose code was running: the innermost code in a snapshot that belongs to a custom integration (`custom_components/<name>/`) or to one of Home Assistant's own (`homeassistant/components/<name>/`).** When more than one snapshot was taken, the integration seen most often is named.
- **Home Assistant's core:** when only Home Assistant's own code outside any integration is there, such as its template engine, the cause is named `homeassistant`, Home Assistant's own name for its core.
- **The library is named too:** walking out from the innermost line, the first library's package under `site-packages` met before any integration's or Home Assistant's own code. Python's own lines, such as `<frozen abc>` or its JSON decoder, are passed over.
- **Where:** the innermost five lines of the snapshot, as file, line and function, with each file named from its package, never its full path. After them, the named integration's own line nearest the event loop when it is not among the five: the job it was running, such as Marketplace's `async_get_category_repositories_from_catalog` (James, 12 December 2026: "Marketplace, what was being done? Automations: what automation?"). Names only, as every line (rule [CAUSE-04](#cause-04-names-never-values)).

*Proof:* [`test_cause.py`](../tests/test_cause.py), [`test_watchdog.py`](../tests/test_watchdog.py).

### CAUSE-03 Every Integration Is Named the Same Way

**Latency Sentinel and Device Sentinel are named like any other integration, with no special treatment either way.** If Latency Sentinel is the cause of a stall, it says so.

*Proof:* [`test_cause.py`](../tests/test_cause.py).

### CAUSE-04 Names, Never Values

**A snapshot keeps only file, line and function names.** It never keeps the values the code was working on, which could hold anything from the house.

*Proof:* [`test_cause.py`](../tests/test_cause.py).

### CAUSE-05 An Unknown Cause Is Said to Be Unknown

**When no snapshot was taken, or none shows an integration's code or Home Assistant's own, the stall's integration is recorded as unknown,** never guessed.

*Proof:* [`test_cause.py`](../tests/test_cause.py), [`test_watchdog.py`](../tests/test_watchdog.py).

### CAUSE-06 A Hold of All of Python Is Named on Waking

**When the whole of Python was held (rule [LOOP-10](Rulebook__02_LOOP_Main_Loop.md#loop-10-a-stall-that-holds-all-of-python)), the watchdog takes its snapshot the moment it wakes, and the stall is named from it as CAUSE-02 describes.** The code that held Python hands it back at its next step, so the snapshot is taken while that code is still running.
- **Another thread's hold is named as such.** The watchdog reads the event loop thread's own processor time at each look, about a quarter of a millionth of a second on the build machine. If the loop's thread used less than half of a hold, the code that held Python was on another thread, and the cause is `another_thread`, never what the loop ran next. Where a system cannot give a thread's processor time, a loop found waiting for its next event names another thread instead.
- **Recorded as seen by "held",** so the diagnostics show the cause was read on waking, not while the stall lasted.

*Proof:* [`test_watchdog.py`](../tests/test_watchdog.py).

### CAUSE-07 Python Clearing Out Memory

**Python reports when it starts and stops clearing out memory; Latency Sentinel times each clearing and keeps the last 16 that lasted 0.05 seconds or more. A hold of all of Python that a kept clearing overlapped is named `python`, with the library `gc`,** and the age of the memory cleared and how long it took, since no integration's code runs while Python clears memory.
- **Its cost:** two clock readings for each clearing, on whichever thread Python clears memory from. The diagnostics count the clearings heard, so the cost on a house can be worked out.
- **Named first:** a kept clearing names the hold even if the loop was waiting or running other code.
- **Known from its start:** a clearing still going when the watchdog wakes, 0.05 seconds or more so far, names the hold too. The watchdog can wake while Python's report of the end is being written down, or while code Python runs as part of the clearing is running; either way the clearing is the cause, not that code.
- **Never named itself:** the clock's own line is taken off the snapshot before the cause is named, so a hold is never blamed on Latency Sentinel's clock.

*Proof:* [`test_watchdog.py`](../tests/test_watchdog.py).

### CAUSE-08 Memory Cleared Inside a Stall

**A stall the watchdog timed, during which Python cleared out memory for 0.05 seconds or more, keeps how long the clearing took, and the dashboard says so beside it: "memory cleared 0.58 s".** The stall keeps the integration whose code was running as its cause; the clearing is said, not blamed, since Python clears memory when the code running has made enough new objects, and the code's own work and the clearing together are what held Home Assistant.
- **Why:** on James's house the earthquake feed held the loop about 0.4 seconds every five minutes, and about every 35 to 40 minutes for 0.8 to 1.1 seconds. The long ones are the feed's decode with a clearing inside it, set off by the decode's own objects.
- **Its cost:** one look through the 16 kept clearings when a stall ends, on the watchdog's thread.
- **Kept from layout 8;** an older stall has none.
