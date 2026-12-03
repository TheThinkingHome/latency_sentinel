# Latency Sentinel Rulebook: Causes (CAUSE)

*Version: rulebook, 3 December 2026, on Latency Sentinel 0.0.1 (third build). Index and how the IDs work: [Main__Rulebook.md](Main__Rulebook.md).*

This section covers how Latency Sentinel names what Home Assistant was running when it stalled. How a stall is seen and timed is under [LOOP](Rulebook__02_LOOP_Main_Loop.md).

### CAUSE-01 A Stall Names What Was Running

**When a heartbeat goes unanswered for 0.1 seconds, the watchdog's thread takes a snapshot of what Home Assistant's event loop is running at that moment, and the stall carries it.** While the stall lasts, it takes another each second, up to five, since a long stall can move through more than one piece of code.
- **The snapshot is taken while the loop is stuck,** never after, so it shows the code that held it.
- **A stall shorter than the moment of the first snapshot can end before it is taken,** and is then recorded with its cause unknown (rule [CAUSE-05](#cause-05-an-unknown-cause-is-said-to-be-unknown)).

*Proof:* [`test_watchdog.py`](../tests/test_watchdog.py).

### CAUSE-02 Named by Integration

**A cause is named by the integration whose code was running: the innermost code in a snapshot that belongs to a custom integration (`custom_components/<name>/`) or to one of Home Assistant's own (`homeassistant/components/<name>/`).** When more than one snapshot was taken, the integration seen most often is named.
- **Home Assistant's core:** when only Home Assistant's own code outside any integration is there, such as its template engine, the cause is named `homeassistant`, Home Assistant's own name for its core.
- **The library is named too:** walking out from the innermost line, the first library's package under `site-packages` met before any integration's or Home Assistant's own code. Python's own lines, such as `<frozen abc>` or its JSON decoder, are passed over.
- **Where:** the innermost five lines of the snapshot, as file, line and function, with each file named from its package, never its full path.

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
