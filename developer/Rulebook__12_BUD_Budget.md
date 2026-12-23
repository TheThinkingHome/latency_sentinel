# Latency Sentinel Rulebook: Budget (BUD)

*Version: rulebook, 22 December 2026, on Latency Sentinel 0.0.9. Index and how the IDs work: [Main__Rulebook.md](Main__Rulebook.md).*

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

**"Keep at Full Detail" on the settings screen is a checklist of the kinds of detection: "Stalls", "Automation and script timing" and "Stall outline". Stalls and automation timing are ticked at first; the stall outline is not. What saves the most gives way first, a kind not ticked before one that is.** James, 22 December 2026, to "Should the budget give up what costs the most first?": "yes."
- **Each step down is chosen when it is taken,** from what each kind used over the last 15 minutes: of each kind's next step, one not ticked before one that is, then the one that saves the most. Looking for stalls less often saves only the looks not made.
- **A step that would save under 5% of the budget waits until no other is left:** it gives up detail for nothing. In a simulated busy house reading automation runs used 16 to 23 seconds an hour and the outline half a second, yet the outline went first.
- **Between steps that save almost nothing,** the built-in order: the unticked before the ticked; within each, automation timing, then the stall outline, then stalls, since a stall is what Latency Sentinel is for and the outline describes stalls.
- **The ladder:** first the recorder and the worker threads are watched more lightly (rule [BUD-09](#bud-09-the-first-step-a-lighter-watch-on-the-recorder-and-the-workers)), whatever is ticked; then each kind gives way in two steps (rules [BUD-04](#bud-04-stall-watching-gives-way-by-looking-less-often), [BUD-05](#bud-05-automation-timing-gives-way-in-two-steps) and [BUD-11](#bud-11-the-stall-outline-gives-way-in-two-steps)), in the order chosen above; a kind's own two steps stay in order, and the last step taken is the first given back. The ladder has seven steps, or five with the outline switched off.
- **The stall outline, unticked as it starts,** gives way before the ticked kinds when it costs enough to matter, and after them when it does not; ticked, it keeps every step timed until the unticked kinds worth giving up have given way. James, 21 December 2026: "the budget is what decides to use the more accurate but proccessor heavy method, or the less accurate and lighter method."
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

**Each step down or back is recorded with its time, the step, the look, how the recorder and the workers are watched, how the stall outline is kept, the automation timing, the cost and the share of the budget. At the last step and still over, that is recorded too, at most once each 15 minutes.** The database keeps the steps 14 days (rule [STOR-06](Rulebook__09_STOR_Storage.md#stor-06-how-long-each-is-kept)).
- **After a restart or a reload,** the day's earlier steps are read back from the database, so the diagnostics list the whole day (James's house, 7 December 2026: the list had started again empty).

*Proof:* [`test_budget.py`](../tests/test_budget.py), [`test_database.py`](../tests/test_database.py).

### BUD-08 What Is Shown

**"Own processor time per hour" shows the budget's own figure, the last 15 minutes in seconds an hour, on the quarter hour. Beside it: the budget, the share of it used, the look, and the automation timing: "full", "stalled runs only" or "paused"** (rule [CFG-04](Rulebook__08_CFG_Settings.md#cfg-04-the-own-processor-time-sensor)). All are refreshed together on the quarter hour, so they always come from the same 15 minutes (James, 7 December 2026).
- **The diagnostics download** shows the budget, the ladder, the current step and today's steps.

*Proof:* [`test_budget.py`](../tests/test_budget.py), [`test_own_cost.py`](../tests/test_own_cost.py), [`test_diagnostics.py`](../tests/test_diagnostics.py).

### BUD-09 The First Step: A Lighter Watch on the Recorder and the Workers

**The first step down, before any detection gives way, looks at the recorder and the worker threads once a second while nothing waits, and at every look again as soon as something does: writes waiting for the recorder, or every worker busy with jobs waiting.** Stalls are still looked for every tenth of a second. It is the last step given back. James, 14 December 2026: "TIe it into the processor budget so that LS can decide when and how to lower LS's load." There is no setting of its own: the budget a person sets is the control.
- **What it costs in accuracy:** a wait for the workers that starts and ends between two of the once-a-second looks is not seen, and one that is seen may start up to a second before the first look that saw it, so its length is known to within a second at its start instead of a tenth (rule [LOOP-13](Rulebook__02_LOOP_Main_Loop.md#loop-13-waits-for-the-worker-threads)). History falling behind is noticed up to a second later, and a stopped recorder up to ten seconds later (rule [LOOP-14](Rulebook__02_LOOP_Main_Loop.md#loop-14-the-recorder-falling-behind)); history is told only from 5 seconds behind.
- **What it saves,** measured on the build machine with Home Assistant's real recorder (14 December 2026, four alternating 20-second windows of each): at 30 state changes a second, 100.2 to 90.7 microseconds of the watchdog's processor time a look, about 0.34 seconds an hour; at 300 a second, 109.8 to 105.3, about 0.16 seconds an hour and inside the spread of the windows, since a busy recorder often has writes waiting and is looked at every look. It is measured on a house before a figure for a house is given.
- **A further saving joins the ladder only once it is measured,** with its cost in accuracy written down here.

*Proof:* [`test_budget.py`](../tests/test_budget.py), [`test_database.py`](../tests/test_database.py).

### BUD-10 A Changed Setting

**A new Processor Time Budget is used from the next decision, at the step the detection stands on. A new Keep at Full Detail, or Stall Outline switched on or off, makes a new ladder, so the detection goes back to full detail and measures again from there.** The old step's number meant a place on the old ladder; on the new one it would name a different thing given up.
- **Recorded** as a step, "full detail after a settings change", when the detection had stepped down; shown on Details as "Back to full detail when Keep at Full Detail or Stall Outline changed", with no cost, as nothing was measured for it.
- **Nothing is set up again** (rule [CFG-05](Rulebook__08_CFG_Settings.md#cfg-05-the-settings-screen)).

*Proof:* [`test_settings.py`](../tests/test_settings.py).

### BUD-11 The Stall Outline Gives Way in Two Steps

**The stall outline gives way in two steps: from each step timed to the stall's stack sampled, then to none. When they come is chosen by what they save** (rule [BUD-03](#bud-03-what-is-kept-at-full-detail)). Timing costs a little on every state saved and template rendered, all day; sampling costs only while a stall lasts; none costs nothing. James, 21 December 2026: "we can do both depending on the budget that is set."
- **Sampled:** the stopwatch is taken away (rule [CAUSE-11](Rulebook__05_CAUSE_Causes.md#cause-11-the-steps-inside-a-stall-timed-or-sampled)), and once the watchdog has seen a callback running, it waits out each look in pieces of a hundredth of a second, reading the loop's stack at each while that callback still runs. At most 6,000 samples a stall. Its cost is in the watchdog's own processor time: about 75 µs a sample on the build machine, 15 ms over a 2-second stall.
- **None:** neither.
- **With Stall Outline switched off** (rule [CFG-07](Rulebook__08_CFG_Settings.md#cfg-07-stall-outline)), the ladder has no outline steps and nothing is timed or sampled.
- **Recorded** with each step as "timed", "sampled" or "off", and shown in the diagnostics as `outline`.

*Proof:* [`test_budget.py`](../tests/test_budget.py), [`test_outline.py`](../tests/test_outline.py).
