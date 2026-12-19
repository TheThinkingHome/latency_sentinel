# Latency Sentinel Rulebook: Announcements (NOTE)

*Version: rulebook, 19 December 2026, on Latency Sentinel 0.0.8. Index and how the IDs work: [Main__Rulebook.md](Main__Rulebook.md).*

This section covers the alerts Latency Sentinel sends as latency happens: an event an automation can use, a voice announcement, or both, for each kind the user chooses. Latency Sentinel sent nothing of the kind until 0.0.8 (James, 4 December 2026: "too intrusive"). James changed that on 9 December 2026: "I believe that hearing about a latency when it happens in this integration would be very helpful." On 17 December 2026 he ruled the settings a dashboard tab: "It should be easily configurable, have a disable at the top, and be highly configurable so that the user gets only the announcements he wants, when he wants, and at the threshold he wants." Then: "We need to try and keep this light. So dashboard first, then the events, then the voice."

### NOTE-01 Nothing Until Chosen

**Each kind can be sent as an event, spoken, both or neither, each with its own threshold. Everything starts off, and a kind with neither chosen costs nothing.** The settings are kept in the entry's options beside the others, read over the defaults: a kind added in a later release starts off, and one no longer offered is dropped. A change to them alone takes effect where they are read, without setting Latency Sentinel up again; the settings screen keeps them as they are. The diagnostics download lists them.
- **The kinds, each only where it causes latency** (James, 18 December 2026: "All we care about is the latency this step causes"), with James's titles and wording of 18 December:
  - **Device Latency:** "Latency caused by the device or its network." The device's answer time.
  - **Command Latency:** "Latency caused within Home Assistant while sending the command." Home Assistant's side of a command.
  - **Combined Latency:** "Latency caused within Home Assistant while sending the command and by the device executing it." The two added, for a command whose device answered.
  - **Home Assistant Latency:** "Latency caused when Home Assistant freezes, making everything wait until the freeze ends." A stall's length, pile-ups and busy workers included.
  - **Automations & Scripts Delayed:** "Latency caused when something elsewhere in Home Assistant holds up an automation or script." The length of the longest stall that held the run.
  - **Automations & Scripts Delaying Others:** "Latency caused when one of the automation's or script's actions freezes Home Assistant, holding up everything else." The length of the longest stall the run caused.
  - **Slow Updates:** "Latency caused when an integration takes longer than usual to update." No threshold: Latency Sentinel's own judgement against the integration's usual time. A failing update and the recorder falling behind cause no latency of their own and are not alerts; the dashboard still lists them.
- **Thresholds:** 0.1 to 300 seconds, one for the event and one for the voice (James, 17 December 2026: "seperate thresholds").
- **Quiet hours:** one set, for voice only (James: "an automatoin can set its onw quiet hours"). 22:00 to 07:00 by default.
- **Voice:** spoken on each media player or voice assistant the user ticks, listed by friendly name (James: "one or more, use the friendly name"); none ticked to begin with.
- **Restarts and backups:** two boxes, ticked to begin with, suppress every alert while Home Assistant restarts and while it makes a backup, since both stall Home Assistant as a matter of course. The dashboard still records it all.

*Proof:* [`test_announcements.py`](../tests/test_announcements.py).

### NOTE-02 The Alerts View

**The dashboard's seventh view, "Alerts", at `/latency-sentinel/alerts`: the switch at the top, the voice assistants, the quiet hours and the restart and backup boxes, then a row for each kind with its title in Title Case, its detail in sentence case, its event and voice choices and thresholds, and its count yesterday.** It has no period chip. A change is kept 0.6 seconds after the last one and said in the bar; a threshold out of range is put back and not kept. The view is read when it is opened and never redrawn by a live refresh, so a box being changed is never lost.
- **What can speak:** every voice assistant (`assist_satellite`), and each media player that takes announcements; a television that only plays media is left out. Two of one name are told apart by their area, or failing that by their entity. James, 19 December 2026, after his house listed 15, three of them named "[LG] webOS TV OLED65C3PSA": "yes" to listing only what can speak, with the area where two names match.
- **Device and Combined Latency are Device Sentinel's to time.** With Device Sentinel set up at a version the Devices view can read (rule [DASH-20](Rulebook__13_DASH_Dashboard.md)), each row carries a second line, "Timed by Device Sentinel for the devices it can time. See the Response Event section of Device Sentinel's Automation Events wiki.", linked to that section (James, 19 December 2026). Without it the rows stay, their boxes greyed and not to be chosen, and the line reads "Needs Device Sentinel, which times how long each device takes to carry out a command. Get Device Sentinel", linked to its page in the marketplace through Home Assistant. James, 19 December 2026: "I wouldn't leave them off. I would make the check boxes and # of seconds unselectible."

*Proof:* [`check_announcements.js`](../tools/panel_checks/check_announcements.js), [`test_announcements.py`](../tests/test_announcements.py); [`check_frame.js`](../tools/panel_checks/check_frame.js) for the tabs.

### NOTE-03 What Each Choice Would Have Cost

**Beside each kind, how often it would have fired yesterday at the thresholds chosen, as events and as spoken announcements, counted from the rows Latency Sentinel already keeps, in a worker thread.** A run delayed or delaying is counted when the longest stall that ended inside it reached the threshold. The counts are read again with each change kept, so a threshold's cost is seen before it is chosen. On James's house on 16 December 2026, Home Assistant stalled for 0.5 seconds or more 138 times and never for 1 second.

*Proof:* [`test_announcements.py`](../tests/test_announcements.py).
