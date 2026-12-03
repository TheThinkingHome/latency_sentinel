# Latency Sentinel Rulebook: Storage (STOR)

*Version: rulebook, 1 December 2026, on Latency Sentinel 0.0.1 (second build). Index and how the IDs work: [Main__Rulebook.md](Main__Rulebook.md).*

This section covers what Latency Sentinel keeps and how it can be read. The database rules are written with the release that brings the database.

### STOR-01 Nothing Is Written to Disk Yet

**Latency Sentinel holds its record in memory only.** A restart starts it again, apart from the Monitoring switch's state, which Home Assistant keeps.

*Proof:* procedure, not code.

### STOR-02 The Diagnostics Download

**The diagnostics download answers any question about a running Latency Sentinel. Latency Sentinel's own part carries nothing that identifies a household.** It holds: Latency Sentinel's version; the Home Assistant version, install type, processor architecture and Python version; whether monitoring is on and since when; the check interval, the heartbeat and the stall floor; the counts of lateness since monitoring started and for today; today's stalls, each with when it ended, its length, whether Home Assistant was starting, and what it was running; and Latency Sentinel's own cost.
- **Latency Sentinel's own times are in UTC.**
- **Home Assistant wraps every diagnostics download with its own details,** including the household's time zone, the host and the custom integrations installed. Latency Sentinel cannot leave them out, so the download is sent to James directly, never attached to a public issue.
- **What Home Assistant was running is given as file, line and function names,** never the values the code was working on (rule [CAUSE-04](Rulebook__05_CAUSE_Causes.md#cause-04-names-never-values)).
- **The download does not hold the event loop:** building it only copies numbers already held.

*Proof:* [`test_diagnostics.py`](../tests/test_diagnostics.py).
