# Latency Sentinel Rulebook: Budget (BUD)

*Version: rulebook, 12 December 2026, on Latency Sentinel 0.0.4. Index and how the IDs work: [Main__Rulebook.md](Main__Rulebook.md).*

This section covers the processor time Latency Sentinel allows itself, how it measures what it uses, and how it watches in less detail to stay within it (James, 6 December 2026).

### BUD-01 The Budget

**Latency Sentinel may use at most a set amount of processor time: "Processor Time Budget" on the settings screen, in seconds an hour, from 5 to 120, 20 by default.** 20 seconds an hour is about half of one percent of one processor core, and the settings screen says so once. A change takes effect at once (rule [CFG-05](Rulebook__08_CFG_Settings.md#cfg-05-the-settings-screen)).
- **Why 20:** in the developer's house, watching at full detail cost 5.5 to 7.1 seconds an hour (December 2026). 20 leaves room for a busier house before anything gives way.

*Proof:* [`test_budget.py`](../tests/test_budget.py), [`test_settings.py`](../tests/test_settings.py).

### BUD-02 How the Cost Is Measured

**On each clock minute, Latency Sentinel notes all the processor time it has used (rule [LOOP-08](Rulebook__02_LOOP_Main_Loop.md#loop-08-its-own-cost-is-counted)). The cost is the time used over the last 15 minutes, in seconds an hour, and the share of the budget is that cost over the budget, as a percentage.**
- **Nothing steps until 15 minutes have been measured,** after monitoring starts or is switched back on, so a busy start-up alone never moves it.
- **Why 15 minutes:** long enough that one heavy minute does not count as a trend, short enough that a house over its budget is brought back within the hour.

*Proof:* [`test_budget.py`](../tests/test_budget.py).

### BUD-03 What Is Kept at Full Detail

**"Keep at Full Detail" on the settings screen is a checklist of the kinds of detection: "Stalls" and "Automation and script timing". Both are ticked at first. A kind not ticked gives way first.**
- **Within the ticked, and within the unticked,** automation timing gives way before stalls, since a stall is what Latency Sentinel is for.
- **The ladder:** each kind gives way in two steps (rules [BUD-04](#bud-04-stall-watching-gives-way-by-looking-less-often) and [BUD-05](#bud-05-automation-timing-gives-way-in-two-steps)), so the ladder has four steps, the kinds in the order above.
- **A kind added in a later release arrives unticked.**

*Proof:* [`test_budget.py`](../tests/test_budget.py), [`test_settings.py`](../tests/test_settings.py).

### BUD-04 Stall Watching Gives Way by Looking Less Often

**Stall watching gives way by making the watchdog's look coarser: first 0.15 seconds, then 0.2. It is never stopped, and the look is never finer than 0.1 seconds** (rule [LOOP-09](Rulebook__02_LOOP_Main_Loop.md#loop-09-the-watchdog-times-each-stall)).
- **A stall of the whole of Python** is recognised by a look that comes two and a half looks late, whatever the look (rule [LOOP-10](Rulebook__02_LOOP_Main_Loop.md#loop-10-a-stall-that-holds-all-of-python)).
- **Each stall keeps the look it was seen at,** since a stall's length is known only to within one look.
- **Why not finer than 0.1** (James, 6 December 2026): a finer look would cost more on every house for detail no one has asked for.

*Proof:* [`test_budget.py`](../tests/test_budget.py), [`test_watchdog.py`](../tests/test_watchdog.py).

### BUD-05 Automation Timing Gives Way in Two Steps

**First only the runs a stall touched are timed: a finished run is read only when a stall overlapped it. Then automation timing is paused: no run is heard or read.**
- **While only stalled runs are timed,** the usual time of each automation is not learned, since an untouched run is not read. The runs passed over are counted in the diagnostics.
- **While paused,** Latency Sentinel does not listen for runs at all, so it costs nothing.

*Proof:* [`test_automations.py`](../tests/test_automations.py), [`test_budget.py`](../tests/test_budget.py).

### BUD-06 Stepping Down and Back

**Over the budget, the detection steps one step down the ladder, then holds for 15 minutes, so the measure sees the effect before the next step. Under 70 percent of the budget for a full hour, it steps one step back, then holds for an hour.**
- **Between 70 and 100 percent** it stays where it is.
- **After a restart or a reload,** it starts at full detail and measures again. When the last step recorded had left it below full detail, the step back is recorded, at the start, with no cost, since nothing was measured for it (James's house, 7 December 2026: three steps down and none back).

*Proof:* [`test_budget.py`](../tests/test_budget.py).

### BUD-07 Each Step Is Recorded

**Each step down or back is recorded with its time, the step, the look, the automation timing, the cost and the share of the budget. At the last step and still over, that is recorded too, at most once each 15 minutes.** The database keeps the steps 14 days (rule [STOR-06](Rulebook__09_STOR_Storage.md#stor-06-how-long-each-is-kept)).
- **After a restart or a reload,** the day's earlier steps are read back from the database, so the diagnostics list the whole day (James's house, 7 December 2026: the list had started again empty).

*Proof:* [`test_budget.py`](../tests/test_budget.py), [`test_database.py`](../tests/test_database.py).

### BUD-08 What Is Shown

**"Own processor time per hour" shows the budget's own figure, the last 15 minutes in seconds an hour, on the quarter hour. Beside it: the budget, the share of it used, the look, and the automation timing: "full", "stalled runs only" or "paused"** (rule [CFG-04](Rulebook__08_CFG_Settings.md#cfg-04-the-own-processor-time-sensor)). All are refreshed together on the quarter hour, so they always come from the same 15 minutes (James, 7 December 2026).
- **The diagnostics download** shows the budget, the ladder, the current step and today's steps.

*Proof:* [`test_budget.py`](../tests/test_budget.py), [`test_own_cost.py`](../tests/test_own_cost.py), [`test_diagnostics.py`](../tests/test_diagnostics.py).
