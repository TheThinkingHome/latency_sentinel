# Latency Sentinel Rulebook: Settings (CFG)

*Version: rulebook, 21 December 2026, on Latency Sentinel 0.0.9. Index and how the IDs work: [Main__Rulebook.md](Main__Rulebook.md).*

This section covers what a person sees and sets: the device and its entities, the Monitoring switch and the sensors.

### CFG-01 The Device and Its Entities

**Latency Sentinel appears as one service device, "Latency Sentinel", made by The Thinking Home, and each entity is named under it.** Home Assistant joins the device's name and the entity's: "Latency Sentinel Monitoring", "Latency Sentinel Worst stall today", "Latency Sentinel Last stall", "Latency Sentinel Own processor time per hour". Entity names use Home Assistant's sentence case.

*Proof:* [`test_switch.py`](../tests/test_switch.py), [`test_sensor.py`](../tests/test_sensor.py).

### CFG-02 The Monitoring Switch

**The Monitoring switch turns all of Latency Sentinel's watching on and off.** It is on at first install, and its state survives a restart.
- **A person must be an administrator to switch it.** A switch can be flipped from a wall tablet or a family member's phone. A call from a person who is not an administrator is refused. An automation that runs on its own carries no person and is allowed.

*Proof:* [`test_switch.py`](../tests/test_switch.py).

### CFG-03 The Sensors

**Two sensors show today's stalls: "Worst stall today", in seconds, and "Last stall", the time the last stall ended, with a "cause" attribute naming the integration that was running, or "unknown".** Start-up stalls are left out (rule [LOOP-04](Rulebook__02_LOOP_Main_Loop.md#loop-04-start-up-stalls-are-kept-apart)).
- **They update only when a stall is recorded and at midnight,** never on each check, so they add nothing to Home Assistant's history on a quiet day.
- **While monitoring is off,** both are unavailable, since nothing is being measured.
- **Before the first stall of the day,** Worst stall today reads 0 and Last stall has no value.

- **"Automations delayed or delaying today"** counts the automation runs today that a stall delayed, or that caused one (rule [AUTO-07](Rulebook__03_AUTO_Automations_and_Scripts.md#auto-07-what-is-shown)).

*Proof:* [`test_sensor.py`](../tests/test_sensor.py), [`test_automations.py`](../tests/test_automations.py).

### CFG-04 The Own Processor Time Sensor

**"Own processor time per hour" shows how much processor time Latency Sentinel itself uses, in seconds per hour, so each house can see what watching costs it** (rule [LOOP-08](Rulebook__02_LOOP_Main_Loop.md#loop-08-its-own-cost-is-counted)).
- **Beside it:** the budget, the share of it used, the look and the automation timing (rule [BUD-08](Rulebook__12_BUD_Budget.md#bud-08-what-is-shown)); the time actually used in the last clock hour and the hour it covers; then the same figure in seconds per minute, and the delay each check adds to Home Assistant's event loop, the mean and the longest, in microseconds. The delay is the part that is latency; the processor time is load.
- **Updated on the quarter hour,** as the last 15 minutes in seconds per hour, the budget's own figure (James, 7 December 2026, replacing the hourly average of 1 December), with no value until 15 minutes have been measured after monitoring starts. Each hour's mean is in Home Assistant's statistics.
- **A diagnostic entity,** so it stays off dashboards unless added.
- **Unavailable while monitoring is off,** when Latency Sentinel uses nothing.

*Proof:* [`test_own_cost.py`](../tests/test_own_cost.py).

### CFG-05 The Settings Screen

**Latency Sentinel's settings screen, under Configure on its entry, holds four settings: Storage Write Interval, Processor Time Budget, Keep at Full Detail and Stall Outline.** A change takes effect at once.
- **The running watch takes the change, as Device Sentinel's does:** nothing is set up again, so the day is not read back and the dashboard is never taken down under the person using it. A new Storage Write Interval starts a new write timer from the change, or waits for Monitoring to come back on. A new budget or a new Keep at Full Detail is handled as rule [BUD-10](Rulebook__12_BUD_Budget.md#bud-10-a-changed-setting) says. James, 18 December 2026, 10:43, after a save on the Settings page took him to his default dashboard: "do it the way DS does because it works."
- **Storage Write Interval,** in minutes, from 1 to 20, 5 by default. It keeps Device Sentinel's name and option key, so anyone who has set up Device Sentinel knows it. The range is shorter than Device Sentinel's because a write here is small (James, 3 December 2026).
- **Processor Time Budget and Keep at Full Detail** are described under rules [BUD-01](Rulebook__12_BUD_Budget.md#bud-01-the-budget) and [BUD-03](Rulebook__12_BUD_Budget.md#bud-03-what-is-kept-at-full-detail).
- **Stall Outline** is described under rule [CFG-07](#cfg-07-stall-outline).
- **The screen says what each setting does** when it is set, and nothing more.

*Proof:* [`test_settings.py`](../tests/test_settings.py), [`test_settings_page.py`](../tests/test_settings_page.py).

### CFG-06 A Retired Sensor Is Cleared Away

**When a sensor is renamed, Latency Sentinel removes the old entity at start-up, and once Home Assistant has started, clears its long-term statistics.** Otherwise the old sensor stays "Unavailable" for good, and Home Assistant keeps its statistics with no entity to show them, which Spook reports as orphaned (the developer's house, 6 December 2026).
- **Retired so far:** "Late automations today", renamed "Automations delayed or delaying today" within 0.0.3 (rule [CFG-03](#cfg-03-the-sensors)).
- **The statistics go too** when the entity was already deleted by hand, found by the name Home Assistant gave it.
- **Nothing that exists again is touched:** statistics are cleared only when no entity and no state carries the old name.
- **Without the recorder,** only the entity is removed.

*Proof:* [`test_retired.py`](../tests/test_retired.py).

### CFG-07 Stall Outline

**"Stall Outline" on the settings screen keeps each stall's outline: the states saved and templates rendered inside it, by name, each with how long it took (rule [CAUSE-11](Rulebook__05_CAUSE_Causes.md#cause-11-the-steps-inside-a-stall-timed-or-sampled)). On at first.** James, 21 December 2026: "We can also have a checkbox for it."
- **Off,** nothing is timed or sampled, and the budget's ladder has no outline steps (rule [BUD-11](Rulebook__12_BUD_Budget.md#bud-11-the-stall-outline-gives-way-in-two-steps)). Switched on or off, it takes effect at once, as a new Keep at Full Detail does (rule [BUD-10](Rulebook__12_BUD_Budget.md#bud-10-a-changed-setting)).
- **How much detail it keeps is the budget's** (James, 21 December 2026: "the budget is what decides to use the more accurate but proccessor heavy method, or the less accurate and lighter method."): "Stall outline" is a choice in Keep at Full Detail, unticked at first (rule [BUD-03](Rulebook__12_BUD_Budget.md#bud-03-what-is-kept-at-full-detail)). This box only says whether there is an outline at all.
- **On the Settings page** as one box under Processor Budget, below Keep at Full Detail (rule [DASH-22](Rulebook__13_DASH_Dashboard.md#dash-22-the-settings-page)).

*Proof:* [`test_settings.py`](../tests/test_settings.py), [`test_settings_page.py`](../tests/test_settings_page.py).

### CFG-08 The Alert Floors' Deltas

**Four sliders set the curve each alert floor's grace comes from (rule [NOTE-04](Rulebook__06_NOTE_Announcements.md#note-04-each-ones-own-alert-floor)), named and shaped as Device Sentinel's freeze deltas: "Automations Delta Low (Fast-Automation Grace, Seconds)" and "Automations Delta High (Slow-Automation Grace, Seconds)", "Devices Delta Low (Fast-Device Grace, Seconds)" and "Devices Delta High (Slow-Device Grace, Seconds)".** James, 22 December 2026: "add these to settings for the user to tweak as he sees fit. Also for us to tweak as we test so that we can find the baseline. I suspect that similar wording to DS delta high and low would fit here too."; "do it the same way that DS does it so that anyone already familiar with DS will already know what to do."
- **Defaults and ranges, in seconds:** automations' delta-low 0.5 (0.1 to 2, steps of 0.1) and delta-high 30 (5 to 120, steps of 5), pinned at a 0.1 s and a 60 s run; devices' delta-low 0.3 (0.1 to 1, steps of 0.05) and delta-high 5 (1 to 30, steps of 1), pinned at a 0.1 s and a 10 s answer. A command with its answer (Combined) uses the devices' curve.
- **Where:** on Configure as sliders, and on the Settings page under its own heading, Alert Floors.
- **A change** works the alert floors out again at once from the days kept, with nothing set up again (rule [CFG-05](#cfg-05-the-settings-screen)).
- **The percentage** on the Alerts tab still moves every floor of a kind by a share of itself.

*Proof:* [`test_alerts.py`](../tests/test_alerts.py), [`test_settings.py`](../tests/test_settings.py), [`test_settings_page.py`](../tests/test_settings_page.py), [`check_settings_page.js`](../tools/panel_checks/check_settings_page.js).
