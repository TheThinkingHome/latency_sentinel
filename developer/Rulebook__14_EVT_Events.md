# Latency Sentinel Rulebook: Events (EVT)

*Version: rulebook, 27 December 2026, on Latency Sentinel 0.1.4. Index and how the IDs work: [Main__Rulebook.md](Main__Rulebook.md).*

This section covers what Latency Sentinel keeps of what happened in Home Assistant, so a stall can be lined up with a restart, a reload or an update (James, 8 December 2026: "I feel all of these should be inside the database because they will be needed later to corolate stalls").

### EVT-01 Heard, Never Looked For

**Latency Sentinel keeps only what Home Assistant announces, from setup until unload, whether or not Monitoring is on. Nothing is checked on a timer.** Unloading removes every listener.

*Proof:* [`test_events.py`](../tests/test_events.py).

### EVT-02 What Is Kept

**Kept, each with its time:**
- Home Assistant started, and stopping; a restart or stop asked for.
- An integration loaded, unloaded, failing to load (with whether it is retrying) or failing to unload.
- A reload of any kind: automations, scripts, scenes, a YAML integration, the core configuration, or all of it.
- An update to Home Assistant or to a custom integration, a step back to an older version ("rolled back"), an install and a removal, found at each start by comparing the versions with those seen at the last start. The first start keeps none.
- Monitoring switched on or off.
- A backup starting and finishing.
- An integration's updates starting to fail or to be slow, and working or at their usual pace again (rule [LOOP-15](Rulebook__02_LOOP_Main_Loop.md#loop-15-slow-and-failing-updates)).
- A command Home Assistant held for half a second or more (rule [LOOP-16](Rulebook__02_LOOP_Main_Loop.md#loop-16-commands-home-assistant-held)).
- An entity sent command after command, as it begins and when it is over (rule [LOOP-21](Rulebook__02_LOOP_Main_Loop.md#loop-21-one-entity-sent-command-after-command)).
- A device slow to answer a command, silent, or refusing it, as Device Sentinel measured (rule [LOOP-17](Rulebook__02_LOOP_Main_Loop.md#loop-17-the-devices-answer-from-device-sentinel)).
- History falling 5 seconds behind or more, and the recorder stopping, found by the watchdog (rule [LOOP-14](Rulebook__02_LOOP_Main_Loop.md#loop-14-the-recorder-falling-behind)).

Each is kept 14 days (rule [STOR-06](Rulebook__09_STOR_Storage.md#stor-06-how-long-each-is-kept)), is read back after a restart, appears in the diagnostics download, and is shown on the dashboard in plain words. Each automation and script run is kept already (rule [AUTO-06](Rulebook__03_AUTO_Automations_and_Scripts.md#auto-06-runs-are-kept)), so a run starting or stopping is not kept again.

*Proof:* [`test_events.py`](../tests/test_events.py), [`test_dashboard.py`](../tests/test_dashboard.py).

### EVT-03 Start-Up

**While Home Assistant starts, every integration loads at once, so only failures are kept then. When it has started, each integration that took a second or more to set up is kept, slowest first, with its time. While it stops, only the stop is kept: an integration that fails as it is shut down is no fault.** Latency Sentinel's own loading and set-up are never kept, and a set-up an earlier build kept is not told.
- **On the dashboard a start is one line:** "Home Assistant started. Slowest to set up:" and the three slowest with their times, then how many more.

*Proof:* [`test_events.py`](../tests/test_events.py).

### EVT-04 One Change, One Event

**An integration is kept when its state changes, not each time Home Assistant announces it.** A change of title or options leaves the state alone and keeps nothing.
- **A retrying integration is kept once.** Each retry passes through setting up on its way back to retrying, which is no change; it is kept again when it loads or fails another way.
- **An integration that keeps failing the same way is told once,** until it loads or unloads or Home Assistant starts or stops; each failure is still kept. This also tells, once, the retries a build before EVT-04 kept.
- **One integration with several entries** that does the same thing for each within a second is told as one line with how many: "Wyoming Protocol failed to load, retrying (4)". Each entry is still kept.

*Proof:* [`test_events.py`](../tests/test_events.py).

### EVT-05 The Cost of Listening

**The only listener that hears often is the one on service calls. Its filter looks at the service's domain and name, and lets everything but a reload or a restart go before any work is done.** Reloading one integration's entry is left out, since its unload and load are kept.

*Proof:* [`test_events.py`](../tests/test_events.py).

### EVT-06 Domains, Never Titles

**An integration is kept by its domain, never by its entry's title.** A title is a person's own words and can hold a name or an address, so it never reaches the file or the diagnostics download.

*Proof:* [`test_events.py`](../tests/test_events.py).
