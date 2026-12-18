# Latency Sentinel Rulebook: Announcements (NOTE)

*Version: rulebook, 17 December 2026, on Latency Sentinel 0.0.8. Index and how the IDs work: [Main__Rulebook.md](Main__Rulebook.md).*

This section covers what Latency Sentinel tells the user as it happens: an event an automation can use, a voice announcement, or both, for each kind of slow moment the user chooses. Latency Sentinel sent nothing of the kind until 0.0.8 (James, 4 December 2026: "too intrusive"). James changed that on 9 December 2026: "I believe that hearing about a latency when it happens in this integration would be very helpful." On 17 December 2026 he ruled the settings a dashboard tab: "It should be easily configurable, have a disable at the top, and be highly configurable so that the user gets only the announcements he wants, when he wants, and at the threshold he wants." Then: "We need to try and keep this light. So dashboard first, then the events, then the voice."

### NOTE-01 Nothing Until Chosen

**Each kind can be sent as an event, spoken, both or neither, each with its own threshold. Everything starts off, and a kind with neither chosen costs nothing.** The settings are kept in the entry's options beside the others, read over the defaults: a kind added in a later release starts off, and one no longer offered is dropped. A change to them alone takes effect where they are read, without setting Latency Sentinel up again; the settings screen keeps them as they are. The diagnostics download lists them.
- **The kinds:** a slow device answer (the device's own answer time), a slow command (Home Assistant's side), Home Assistant stalled (how long it was held), an automation delayed and an automation delaying others (each by the length of the stall), updates failing, and history falling behind. The last two have no threshold: they are told when they start.
- **Thresholds:** 0.1 to 300 seconds, one for the event and one for the voice (James, 17 December 2026: "seperate thresholds").
- **Quiet hours:** one set, for voice only (James: "an automatoin can set its onw quiet hours"). 22:00 to 07:00 by default.
- **Voice:** spoken on one media player or voice assistant the user chooses; none chosen to begin with.

*Proof:* [`test_announcements.py`](../tests/test_announcements.py).

### NOTE-02 The Announcements View

**The dashboard's seventh view, at `/latency-sentinel/announcements`: the switch at the top, the voice assistant and the quiet hours, then a row for each kind with its event and voice choices and thresholds, and its count yesterday.** It has no period chip. A change is kept 0.6 seconds after the last one and said in the bar; a threshold out of range is put back and not kept. The view is read when it is opened and never redrawn by a live refresh, so a box being changed is never lost.

*Proof:* [`check_announcements.js`](../tools/panel_checks/check_announcements.js); [`check_frame.js`](../tools/panel_checks/check_frame.js) for the tabs.

### NOTE-03 What Each Choice Would Have Cost

**Beside each kind, how often it would have fired yesterday at the thresholds chosen, as events and as spoken announcements, counted from the rows Latency Sentinel already keeps, in a worker thread.** A run delayed or delaying is counted when the longest stall that ended inside it reached the threshold. The counts are read again with each change kept, so a threshold's cost is seen before it is chosen. On James's house on 16 December 2026, Home Assistant stalled for 0.5 seconds or more 138 times and never for 1 second.

*Proof:* [`test_announcements.py`](../tests/test_announcements.py).
