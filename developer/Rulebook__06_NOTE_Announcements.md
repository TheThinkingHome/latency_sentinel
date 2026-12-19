# Latency Sentinel Rulebook: Announcements (NOTE)

*Version: rulebook, 19 December 2026, on Latency Sentinel 0.0.8. Index and how the IDs work: [Main__Rulebook.md](Main__Rulebook.md).*

This section covers the alerts Latency Sentinel sends as latency happens: an event an automation can use, a voice announcement, or both, for each kind the user chooses. Latency Sentinel sent nothing of the kind until 0.0.8 (James, 4 December 2026: "too intrusive"). James changed that on 9 December 2026: "I believe that hearing about a latency when it happens in this integration would be very helpful." On 17 December 2026 he ruled the settings a dashboard tab: "It should be easily configurable, have a disable at the top, and be highly configurable so that the user gets only the announcements he wants, when he wants, and at the threshold he wants." Then: "We need to try and keep this light. So dashboard first, then the events, then the voice."

### NOTE-01 Nothing Until Chosen

**Each kind can be sent as an event, spoken, both or neither, each with its own threshold. Everything starts off, and a kind with neither chosen costs nothing.** The settings are kept in the entry's options beside the others, read over the defaults: a kind added in a later release starts off, and one no longer offered is dropped. A change to them alone takes effect where they are read, without setting Latency Sentinel up again; the settings screen keeps them as they are. The diagnostics download lists them.
- **The kinds, each only where it causes latency** (James, 18 December 2026: "All we care about is the latency this step causes"), with James's titles and wording of 18 December:
  - **Device Latency:** "Latency caused by the device or its network." The device's answer time, against that device's own alert floor (rule [NOTE-04](#note-04-each-ones-own-alert-floor)).
  - **Command Latency:** "Latency caused within Home Assistant while sending the command." The time a stall held the command inside Home Assistant, never how long the action ran: on James's house in the week to 18 December 2026 every command over 2 seconds was an announcement, a camera recording, a gate script, an update install or an email, and the longest hold was 0.86 seconds.
  - **Combined Latency:** "Latency caused within Home Assistant while sending the command and by the device executing it." The two added, for a command whose device answered, against that device's own alert floor.
  - **Home Assistant Latency:** "Latency caused when Home Assistant freezes, making everything wait until the freeze ends." A stall's length, pile-ups included; a wait for the workers is not a freeze (rule [LOOP-13](Rulebook__02_LOOP_Main_Loop.md#loop-13-waits-for-the-worker-threads)).
  - **Automations & Scripts Delayed:** "Latency caused when something elsewhere in Home Assistant holds up an automation or script." The run's own time, against that automation's or script's own alert floor.
  - **Automations & Scripts Delaying Others:** "Latency caused when one of the automation's or script's actions freezes Home Assistant, holding up everything else." The length of the longest stall the run's own step caused.
  - **Slow Updates:** "Latency caused when an integration takes longer than usual to update." No threshold: Latency Sentinel's own judgement against the integration's usual time. A failing update and the recorder falling behind cause no latency of their own and are not alerts; the dashboard still lists them.
- **Thresholds:** one for the event and one for the voice (James, 17 December 2026: "seperate thresholds"). For Device, Combined and Delayed, a percentage of each one's alert floor, 0 % to begin with (rule NOTE-04). For the others, whose normal is no wait at all, 0.1 to 300 seconds: 1 second for the event and 3 for the voice to begin with.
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

**Beside each kind, how often it would have fired yesterday at the thresholds chosen, as events and as spoken announcements, counted from the rows Latency Sentinel already keeps, in a worker thread.** Device, Combined and Delayed are counted against each one's alert floor (rule NOTE-04), and their count opens to list, by name, the times that stood out at the event's percentage, longest first, 50 at most. A run delaying others is counted when the longest stall its own step caused reached the threshold. A stall while Home Assistant starts or stops is not counted while the box to suppress restarts is ticked. The counts are read again with each change kept, so a threshold's cost is seen before it is chosen. On James's house on 16 December 2026, Home Assistant stalled for 0.5 seconds or more 138 times and never for 1 second.

*Proof:* [`test_announcements.py`](../tests/test_announcements.py).

### NOTE-04 Each One's Own Alert Floor

**Device, Combined and Delayed are judged against each device's or each automation's and script's own normal, worked out once after midnight from yesterday's times, or from the last seven days for one with fewer than 10 times yesterday. One with fewer than 10 in seven days has no normal yet and is never told.** James, 19 December 2026: "we set the normal range from yesterday's data (and I like the use of yesterdays data because if the user makes a change to their system to improve things, it ages out quickly)". He rejected a share of the day's times ("top 30%") and a multiple of the usual time ("3 times 2 seconds is 6 seconds and that is much too much"), and pointed to Device Sentinel's Log-Normal Percentile: "it analyzes the data and filters out anomolous readings very well."
- **The method is Device Sentinel's** (its rule FRZ-04), read on single times: on the logarithm of each time, every time more than 2.5 spreads above or below the average is set aside, again until nothing more is; the spread is never taken below 0.15. The normal is the times kept.
- **The alert floor** is the edge the fit draws, 2.5 spreads above the typical time: above every time kept and below every time set aside above. On James's house in the week to 19 December 2026, the master bath sink light's times ran 0.09 to 0.54 seconds, its alert floor fell at 0.55, and its 3.85 and 9.43 seconds were set aside.
- **The percentage** moves every alert floor of a kind by that share of itself, 0 % to begin with. James, 19 December 2026: "if the floor is .55 seconds as in the master bat sing lights, we can add 10%, so it would be .6 now, or subtract 10% so it would be set to .5." It has no limit but two floors: no alert floor falls below the shortest time kept, nor below 0.2 seconds for anything (James: "nothing should be allowed to drop below .2 seconds, which is our global floor for detection"). A percentage below -100 reads as -100.
- **The row says** yesterday's range across all of a kind, then how the floors are set, in James's words: "Yesterday your devices took 0.06 to 2.31 seconds. Each device is assigned its own alert floor based on its individual statistics." For Delayed, "your automations and scripts" and "Each automation and script". Below it: "Be conservative. 0% already filters out normal latency." With no normal yet: "No alert floor yet: each needs 10 times in a day, or in seven days, before it can alert." A range under a hundredth of a second is said in thousandths.
- **Nothing new is stored.** The times are those already kept for 14 days (rule [STOR-06](Rulebook__09_STOR_Storage.md#stor-06-how-long-each-is-kept)); the normals are held in memory, worked out again at setup and after each midnight once yesterday is written. A daily normal kept for a device page is for later (James: "later not now").

*Proof:* [`test_alerts.py`](../tests/test_alerts.py), [`test_announcements.py`](../tests/test_announcements.py), [`check_announcements.js`](../tools/panel_checks/check_announcements.js).

### NOTE-05 The Events

**Each kind fires its own event, `latency_sentinel_<kind>`, when Alerts is on, the kind's Event box is ticked and the time passes its threshold or alert floor.** Nothing fires while Home Assistant starts or stops, nor while it makes a backup, when the boxes to suppress them are ticked; quiet hours are for voice alone. Each event carries names and times only, never what a command asked for:
- `latency_sentinel_device_latency` and `latency_sentinel_combined_latency`: `entity_id`, `name`, `seconds`, `home_assistant_seconds`, `device_seconds`, `alert_floor_seconds`, `typical_seconds`, `sent_by`.
- `latency_sentinel_command_latency`: `entity_id`, `name`, `seconds` held, `held_by`, `sent_by`.
- `latency_sentinel_home_assistant_latency`: `seconds`, `caused_by`.
- `latency_sentinel_automations_delayed`: `entity_id`, `name`, `seconds`, `alert_floor_seconds`, `typical_seconds`, `held_by`.
- `latency_sentinel_automations_delaying`: `entity_id`, `name`, `seconds`, `caused_by`.
- `latency_sentinel_slow_updates`: `integration`, `name`, `state` (`slow` when an integration's updates turn slow, `usual` when they come back), `seconds`, `usual_seconds`.

Each check is a few comparisons on what Latency Sentinel has already measured, and its time is added to Latency Sentinel's own (rule [LOOP-08](Rulebook__02_LOOP_Main_Loop.md#loop-08-its-own-cost-is-counted)). The diagnostics download lists how many of each kind have normals and how many events fired since the start. Voice comes in a later build.

*Proof:* [`test_alerts.py`](../tests/test_alerts.py).
