# Latency Sentinel Rulebook: Automations and Scripts (AUTO)

*Version: rulebook, 3 December 2026, on Latency Sentinel 0.0.3. Index and how the IDs work: [Main__Rulebook.md](Main__Rulebook.md).*

This section covers how Latency Sentinel times each automation run and judges it against its own normal. How a stall of the whole of Home Assistant is seen is under [LOOP](Rulebook__02_LOOP_Main_Loop.md); time a command spends on a device is under CMD, not yet written.

### AUTO-01 Timed From Home Assistant's Own Trace

**Each run is timed from the trace Home Assistant already keeps for it: when it was triggered, each step, and when it finished.** Latency Sentinel reads the trace after the run has finished, so it adds no work to the run itself.
- **An automation with no id keeps no trace** in Home Assistant, and is passed over.
- **A trace is read, never changed.** If Home Assistant changes how a trace is kept, a run that cannot be read is let go and counted, never guessed.

*Proof:* [`test_automations.py`](../tests/test_automations.py).

### AUTO-02 Heard as It Starts, Read Once Finished

**Latency Sentinel hears each run from the event Home Assistant fires as the run's actions start, and reads its trace 5 seconds later, then each 5 seconds until the run has been finished for a second.** The second lets a stall that ended with the run be recorded first (rule [AUTO-08](#auto-08-a-stall-that-held-it-up)).
- **The run's trace is found by the run id the event carries,** or, before Home Assistant 2026.11 added it, by the context the run and its trace share.
- **The timer runs only while a run is waiting to be read,** so a house where no automation runs gives it nothing to do.
- **A run still going after 6 hours is let go;** at most 500 runs wait to be read at once.
- **Home Assistant keeps the last few traces of each automation,** 5 unless set otherwise. A run whose trace was replaced before it was read is let go and counted.
- **While monitoring is off,** runs are not heard.

*Proof:* [`test_automations.py`](../tests/test_automations.py).

### AUTO-03 The Stages of a Run

**A run is timed in stages:**
- **Trigger to start:** from the change that triggered it, a state change or an event, to the moment the automation began. A trigger that waits on purpose, `for:` a while, or one with no change behind it, such as a time, has no figure here.
- **Conditions:** from the moment it began to the moment its actions started, its variables and conditions included.
- **Actions:** from the moment its actions started to the moment it finished.
- **Each step:** from the step's own moment in the trace to the next step's, the last to the end of the run. The slowest step is kept, by where it is in the automation and what it was: the action it called, such as `light.turn_on`, or "step" for any other.

*Proof:* [`test_automations.py`](../tests/test_automations.py).

### AUTO-04 Waiting on Purpose Is Not Counted

**A `delay`, a `wait_template` or a `wait_for_trigger` is time the automation waits on purpose, and is left out of its own time.** What it is, is read from the automation's own configuration at the step's place in it. Steps that only hold others, such as `choose` or `if`, are never the slowest step.
- **Its own time:** trigger to start, conditions and actions together, less the waiting.

*Proof:* [`test_automations.py`](../tests/test_automations.py).

### AUTO-05 Judged Against Its Own Normal

**An automation's normal is the middle of the own times of its last 30 runs, once it has run at least 10 times. A run is late when its own time is at least three times its normal and at least half a second more than it.**
- **Each automation has its own normal,** so a slow one is never late for being slow, only for being slower than it usually is.
- **Until it has run 10 times,** a run has no normal and is never late.
- **The run is judged before it joins the normal.**

*Proof:* [`test_automations.py`](../tests/test_automations.py).

### AUTO-06 Runs Are Kept

**Each run is written to the database with the stalls,** kept 14 days (rule [STOR-06](Rulebook__09_STOR_Storage.md#stor-06-how-long-each-is-kept)). When Home Assistant starts, each automation's last 30 runs are read back for its normal, and today's runs for today's counts.

*Proof:* [`test_database.py`](../tests/test_database.py), [`test_automations.py`](../tests/test_automations.py).

### AUTO-07 What Is Shown

**The "Late automations today" sensor counts today's late runs, and starts again at midnight.** Its attributes describe the last late run: the automation, when it started, its own time, its normal, its slowest step and any stall that held it up.
- **The diagnostics download lists** today's runs and late runs, the slowest run today, and up to 100 late runs with all their stages.
- **It updates only when a late run is found, and at midnight,** never on a timer or for a run on time, so it adds nothing to Home Assistant's history on a day with no late run.

*Proof:* [`test_sensor.py`](../tests/test_sensor.py), [`test_automations.py`](../tests/test_automations.py), [`test_diagnostics.py`](../tests/test_diagnostics.py).

### AUTO-08 A Stall That Held It Up

**When a stall of the whole of Home Assistant overlapped a run, from its trigger to its end, the run names the stall's cause.** A run held up by another integration's stall is then explained by it, not blamed on the automation.

*Proof:* [`test_automations.py`](../tests/test_automations.py).
