# Latency Sentinel Rulebook: Automations and Scripts (AUTO)

*Version: rulebook, 23 December 2026, on Latency Sentinel 0.1.0. Index and how the IDs work: [Main__Rulebook.md](Main__Rulebook.md).*

This section covers how Latency Sentinel times each automation and script run, and names the stalls that delayed it and those it caused. How a stall of the whole of Home Assistant is seen is under [LOOP](Rulebook__02_LOOP_Main_Loop.md); time a command spends on a device is under CMD, not yet written.

### AUTO-01 Timed From Home Assistant's Own Trace

**Each run is timed from the trace Home Assistant already keeps for it: when it was triggered, each step, and when it finished.** Latency Sentinel reads the trace after the run has finished, so it adds no work to the run itself.
- **An automation with no id keeps no trace** in Home Assistant, and is passed over.
- **A trace is read, never changed.** If Home Assistant changes how a trace is kept, a run that cannot be read is let go and counted, never guessed.

*Proof:* [`test_automations.py`](../tests/test_automations.py).

### AUTO-02 Heard as It Starts, Read Once Finished

**Latency Sentinel hears each run from the event Home Assistant fires as the run's actions start, and reads its trace 5 seconds later, then each 5 seconds until the run has been finished for a second.** The second lets a stall that ended with the run be recorded first (rule [AUTO-08](#auto-08-delayed-or-delaying)).
- **The run's trace is found by the run id the event carries,** or, before Home Assistant 2026.11 added it, by the context the run and its trace share.
- **The timer runs only while a run is waiting to be read,** so a house where no automation runs gives it nothing to do.
- **A run still going after 6 hours is let go;** at most 500 runs wait to be read at once.
- **The trace is held from the run's start,** since Home Assistant keeps the last few traces of each automation, 5 unless set otherwise, and a burst replaces them before they are read: of 20 runs of a restarted motion light in 8 seconds, 6 were read without it, and all 20 with it. It is let go as soon as the run is read. A run whose trace cannot be found at all is let go and counted.
- **Each run is its own,** even when one run calls the same script again and again: the calls share a context, and are told apart by when they were heard.
- **While monitoring is off,** runs are not heard.

*Proof:* [`test_automations.py`](../tests/test_automations.py).

### AUTO-03 The Stages of a Run

**A run is timed in stages:**
- **Trigger to start:** from the moment the run was due to the moment the automation began: the change that triggered it, a state change or an event; for a trigger that waits on purpose, the end of its wait; for a time or a time pattern, the moment it was set for (rule [AUTO-10](#auto-10-late-timers)).
- **Conditions:** from the moment it began to the moment its actions started, its variables and conditions included.
- **Actions:** from the moment its actions started to the moment it finished.
- **Each step:** from the step's own moment in the trace to the start of the next step that is not one of its own sub-steps, and the last with the run. A condition of a `choose` or `if` ends where its branch begins; ending it with the whole `choose` gave a condition the time of a 30-second wait in its branch. The three longest steps are kept, longest first, each by where it is in the automation and what it was: the action it called, such as `light.turn_on`, or "step" for any other. The longest is the slowest step. An action named by a template is named by the action the template gave when it ran, from what Home Assistant recorded of the call; when Home Assistant recorded none, it is a "templated action", never the template's text, which can hold names and values.
- **Steps in `parallel`:** the branches run side by side, so a step never ends at another branch's step. A step whose end is found only outside its block is known to end only by then: it is marked "at most". The longest step is the slowest, whether its end is known exactly or only "at most"; ranking exact steps first named a condition of a thousandth of a second as the slowest step of a 58-second run.

*Proof:* [`test_automations.py`](../tests/test_automations.py).

### AUTO-04 Waiting on Purpose Is Not Counted

**A `delay`, a `wait_template` or a `wait_for_trigger` is time the automation waits on purpose, and is left out of its own time.** What it is, is read from the automation's own configuration at the step's place in it. Steps that only hold others, such as `choose` or `if`, are never the slowest step.
- **However the step is written:** Home Assistant puts a list around a single step written without one, and a sequence around a branch of `parallel` written as one step, and its trace counts them. The step is found all the same.
- **Side by side:** the trace doesn't say when a branch's last step ended, only that it had by the end of the block. Such a step does not turn another branch's wait into work. A condition ends by the next step of any branch, since nothing else runs while it is looked at.
- **A delay's length** is the one Home Assistant recorded for it.
- **Its own time:** trigger to start, conditions and actions together, less the time when some step waited on purpose and none worked, so a branch working while another waits counts as working.
- **Speaking is waited for:** a step that speaks an announcement, any `tts` action, `assist_satellite.announce` or `assist_satellite.start_conversation`, is left out of the run's own time as a wait is, and so is speaking inside a script it calls. It stays among the run's steps. James, 22 December 2026, of Litter Box taking 62.8 s because it spoke: "yes. this is good." A phone notification or `media_player.play_media` is not taken for speaking.

*Proof:* [`test_automations.py`](../tests/test_automations.py).

### AUTO-05 Its Normal Is Kept Beside It

**An automation's normal is the middle of the own times of its last 30 runs, once it has run at least 10 times, and each run keeps the normal it was measured against.** A run is never flagged for its time alone: being slower than usual is shown beside the normal, and what flags a run is a stall (rule [AUTO-08](#auto-08-delayed-or-delaying)). James dropped the test of "three times its normal" on 4 December 2026, since some automations normally take over 20 seconds.
- **Until it has run 10 times,** a run has no normal.
- **The run's normal is taken before it joins the normal.**

*Proof:* [`test_automations.py`](../tests/test_automations.py).

### AUTO-06 Runs Are Kept

**Each run is written to the database with the stalls,** kept 14 days (rule [STOR-06](Rulebook__09_STOR_Storage.md#stor-06-how-long-each-is-kept)). When Home Assistant starts, each automation's last 30 runs are read back for its normal, and today's runs for today's counts.
- **Each automation's runs are read by its index,** newest first, so the read stays short however many runs are kept. Measured on a copy of James's file with 266,480 runs: 0.40 to 0.52 s reading every run, 0.02 s by the index, with the same normals.

*Proof:* [`test_database.py`](../tests/test_database.py), [`test_automations.py`](../tests/test_automations.py).

### AUTO-07 What Is Shown

**The "Automations delayed or delaying today" sensor counts today's runs that a stall delayed or that caused one, and starts again at midnight.** Its attributes describe the last such run: the automation, when it started, its own time, its normal, its slowest step, the integrations that delayed it, and those it caused to stall.
- **A script run counts here when nothing called it**, such as one started from a dashboard. One an automation waited for is counted through that automation, never twice (rule [AUTO-09](#auto-09-scripts-on-their-own-and-within-their-caller)).
- **The diagnostics download lists** today's automation and script runs and how many were delayed or delaying, the slowest run today, and up to 100 such runs with all their stages.
- **It updates only when such a run is found, and at midnight,** never on a timer or for a run with no stall, so it adds nothing to Home Assistant's history on a day without one.

*Proof:* [`test_sensor.py`](../tests/test_sensor.py), [`test_automations.py`](../tests/test_automations.py), [`test_diagnostics.py`](../tests/test_diagnostics.py).

### AUTO-08 Delayed or Delaying

**The purpose of timing automations is to show whether a run was delayed because Home Assistant was busy with something else, or held something else up (James, 4 December 2026). Each stall of the whole of Home Assistant during a run's own time, from its trigger to its end, is named by its cause, in one of two lists.**
- **Delaying:** the stall was the run's own doing: in the automation's or a script's own code, such as a template, or in the integration of a step the run was running then, such as `llmvision` during an `llmvision.image_analyzer` step. A step's integrations are its action's and the integration behind each entity it names, so `switch.turn_on` on a template switch is Template's as well as Switch's (found on the developer's house, 12 December 2026: the test package's own turn-on was told as delayed by Template).
- **Delayed by:** any other stall. The run was waiting on Home Assistant, not working slowly.
- **Waiting to start is not the run's own time for its own code:** a stall in automation or script code that began before the run started, such as another script's template while the run waited behind it, delayed the run. Found by the test package at 14:00 on 12 December 2026: 300 runs that waited 1.72 s to start behind a script's stall were told as delaying it; ruled for a fix by James at 14:10 ("build the fix.").
- **By a hundredth of a second or more:** a stall that shared less than that with a run did not hold it up, and the run is not counted as held (found on James's house, 22 December 2026: 53 of the 114 runs called held up since the 17th had no hold anyone could measure).
- **Not while it only waits:** a stall wholly inside time the run spent only waiting on purpose delayed nothing, and is left out.

*Proof:* [`test_automations.py`](../tests/test_automations.py).

### AUTO-09 Scripts, on Their Own and Within Their Caller

**Each script run is timed the same way as an automation run: from its own trace, in steps, with its waits left out, its own normal, and the stalls during it named. When an automation, or another script, called it by name and waited for it, the script's run is also part of the caller's (James, 4 December 2026: "It should be timed on its own, but contribute to the automation that called it because it is part of the automation too").**
- **Tied by the shared context:** Home Assistant runs a script an automation calls under the automation's own context. A script run under that context, started within the caller's step that names it, is that step's script.
- **The step ends with the script:** the caller's step is timed to the script's own finish, so it is exact even as the last step of a `parallel` branch, and shows the script's own slowest step inside it.
- **Its waits are the caller's waits,** and its steps are the caller's steps when a stall is judged: a stall in an integration the script was using then is one the caller caused.
- **`script.turn_on` does not wait,** so the script it starts stands on its own: the caller's step is the start alone.
- **A script is read before the run that called it,** and counted and kept once that run has been read.
- **Counted once, shown twice:** the day's counts and the sensors count a called script through its caller. On the dashboard it also has its own line, with who called it, and its own held-up or holding run (rule [DASH-17](Rulebook__13_DASH_Dashboard.md#dash-17-automations); James, 9 December 2026: "a script that causes latency that is run inside another script, should get its own line").

*Proof:* [`test_scripts.py`](../tests/test_scripts.py).

### AUTO-10 Late Timers

**A run started by a time, a time pattern or a trigger that waits on purpose is timed from the moment it was due, so a timer that ran late shows its lateness as trigger to start, and a stall in that time is named as one that held the run up (rule [AUTO-08](#auto-08-delayed-or-delaying); James, 9 December 2026: "so this is the logical place to start").**
- **A fixed time or a time pattern:** Home Assistant runs each at a point 0.05 to 0.5 s into its second, chosen at random when the automation starts, and keeps that point only on its own timer. Latency Sentinel reads it from that timer once the run has finished, so the lateness is exact (James, 9 December 2026: "Latency Sentinel is being built to be exact").
- **When that timer cannot be read,** because Home Assistant has changed how it keeps its timers, the run's due moment is known only to be no earlier than 0.05 s past the whole second it was set for: trigger to start is shown as "at most", it is left out of the run's own time, and one message goes to the log asking for it to be reported (James: "instead of breaking if the HA team changes things, can we then default back to A and put a message in the logs").
- **A time set from a helper holding a date, or from a timestamp sensor:** Home Assistant hands the run the exact moment it was set for.
- **A trigger that waits on purpose, `for:` a while:** the moment the state changed, plus its wait.
- **Looked for up to 60 seconds back:** a run that began more than 60 seconds after it was due has no figure.
- **Sun, calendar and other triggers** do not record when they were due, and have no figure.
- **Nothing more runs while an automation runs:** the timer and the due moment are read once the run has finished, from the trace Latency Sentinel already reads.

*Proof:* [`test_automations.py`](../tests/test_automations.py), [`test_timers.py`](../tests/test_timers.py).

### AUTO-11 What Set a Run Off, and What Held It

**Each run keeps what set it off, in Home Assistant's own words ("state of binary_sensor.hall_motion", "event 'zha_event'", "time pattern"), and each stall that fell in its own time: whose it was, what it was working on (rule [CAUSE-09](Rulebook__05_CAUSE_Causes.md#cause-09-the-entity-or-service-call-it-was-working-on)), why (rule [CAUSE-10](Rulebook__05_CAUSE_Causes.md#cause-10-why-in-plain-words)), how long it held the run, the step running then, and whether the run's own step caused it (rule [AUTO-08](#auto-08-delayed-or-delaying)).** James, 14 December 2026: "If an automation, which automation and which step, and why. did something else, like a script stall the automation, or a template sensor, etc."
- **A hold under 0.01 s is not named:** too short for anyone to notice (seen on the developer's house, 14 December 2026: a stall that held a start-up run 0.001 s).
- **The step** is the working step that overlapped the stall most, by its place and what it ran ("action/1 light.turn_on"); a step inside a script the run called is named within the script ("Hall script: sequence/0 light.turn_on").
- **Someone may be waiting** on a run that a person or a device's change set off: a state of a light, switch, button, lock, cover, door or motion sensor and the like, an event, a tag, an MQTT message, a voice or a phone. No one waits on a run a clock, the sun, a reading (a temperature, a number) or Home Assistant starting set off. This decides where felt words go (rule [LOOP-18](Rulebook__02_LOOP_Main_Loop.md#loop-18-what-someone-felt)).
- **Shown** on Automations, with each held run: what set it off, each stall that held it, and the felt words; and in the diagnostics.
- **Read** from the event Home Assistant fires as a run starts and from the trace Latency Sentinel already reads once the run has finished: nothing more runs while an automation runs.

*Proof:* [`test_automations.py`](../tests/test_automations.py) (a template switch whose turn-on rendered a heavy template: caused by the run, at its step, rendering a template, on the switch), [`test_dashboard.py`](../tests/test_dashboard.py), [`check_views.js`](../tools/panel_checks/check_views.js).

### AUTO-12 Waiting for Its Own Previous Run

**A run of an automation or script in `queued` mode that starts while its previous run is still going waits in line until that run finishes. The wait is not the run's own time, and it is said: "Waiting for its own previous run".** James, 23 December 2026.
- **Where it is read:** Home Assistant holds the run after its actions have begun and before its first step, so the trace has no step for it. It is the time from the run's start to the finish of the last run that had started before it, or to its own first step if that comes first. The finishes come from the runs heard, the last 50 of each queued automation or script, and from the traces Home Assistant keeps. Without such a run, that time is the run's own.
- **From 0.01 s it is kept,** among the run's slowest steps. From half a second the run is listed on Automations with the held-up runs, and counted under Held Up (rule [DASH-17](Rulebook__13_DASH_Dashboard.md#dash-17-automations)). The sensors and the day's counts stay for stalls alone.
- **It does not alert:** it is how the automation was written, not a slowdown.

*Proof:* [`test_automations.py`](../tests/test_automations.py), [`test_dashboard.py`](../tests/test_dashboard.py), [`check_views.js`](../tools/panel_checks/check_views.js).

### AUTO-13 A Clock Moved During a Run

**A run is not timed when Home Assistant's clock was moved while it went on; it is counted as `runs_the_clock_moved_under` in the diagnostics.** A trace's times are by that clock. A clock put right by an hour made a run of 1.2 seconds one of 3,601 seconds, which could alert, or one of no time at all. It is likeliest on a small computer with no clock of its own, which starts after a power cut with the wrong time.
- **How it is told:** the difference between Home Assistant's clock and the machine's own, which nothing sets, is taken when the run is heard and again when it is read. More than a second apart, and a thousandth of the time between for a clock being kept to time, it was moved.
- **Nothing else changes:** stalls and commands are timed by the machine's own clock.

*Proof:* [`test_automations.py`](../tests/test_automations.py).
