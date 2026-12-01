# Latency Sentinel Rulebook: Storage (STOR)

*Version: rulebook, 1 December 2026, on Latency Sentinel 0.0.1. Index and how the IDs work: [Main__Rulebook.md](Main__Rulebook.md).*

This section covers what Latency Sentinel keeps and how it can be read. The database rules are written with the release that brings the database.

### STOR-01 Nothing Is Written to Disk Yet

**Latency Sentinel holds its record in memory only.** A restart starts it again, apart from the Monitoring switch's state, which Home Assistant keeps.

*Proof:* procedure, not code.

### STOR-02 The Diagnostics Download

**The diagnostics download answers any question about a running Latency Sentinel, and carries nothing that identifies a household.** It holds: Latency Sentinel's version; the Home Assistant version, install type, processor architecture and Python version; whether monitoring is on and since when; the check interval and the stall floor; the counts of lateness since monitoring started and for today; today's stalls, each with when it ended, its length, and whether Home Assistant was starting; and Latency Sentinel's own cost per check.
- **Times are in UTC,** so the download does not reveal the household's time zone.
- **No names of people, places, devices or networks** are in it.

*Proof:* [`test_diagnostics.py`](../tests/test_diagnostics.py).
