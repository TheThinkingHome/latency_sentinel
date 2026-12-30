# Changelog

Each Latest release of Latency Sentinel is listed here, newest first. Pre-releases are on the [releases page](https://github.com/TheThinkingHome/latency_sentinel/releases).

## [1.5.2](https://github.com/TheThinkingHome/latency_sentinel/releases/tag/1.5.2), December 2026

A device that Device Sentinel reported as recovered no longer stays marked "stopped reporting".

## [1.5.1](https://github.com/TheThinkingHome/latency_sentinel/releases/tag/1.5.1), December 2026

"Felt by Someone" on a past day counts only that day's automations, not the next day's too, and an update being installed is never counted as felt. A device's alert floor no longer learns from an answer so late that it may have been someone at the switch, and the range beside it is only yesterday's. For a short time 0.1.5 was published as 1.5 by mistake, and the number 1.5.1 makes sure everyone is offered the update.

## [0.1.5](https://github.com/TheThinkingHome/latency_sentinel/releases/tag/0.1.5), December 2026

On the Stalls tab, each line that took time shows how long, and pressing its time opens it in full.

## [0.1.4](https://github.com/TheThinkingHome/latency_sentinel/releases/tag/0.1.4), December 2026

A command an app sent says so, a device sent command after command is pointed out, and a line about history falling behind names what filled it.

## [0.1.3](https://github.com/TheThinkingHome/latency_sentinel/releases/tag/0.1.3), December 2026

A busy network connection is no longer listed as work piling up when nothing was waiting.

## [0.1.2](https://github.com/TheThinkingHome/latency_sentinel/releases/tag/0.1.2), December 2026

Latency Sentinel uses less processor time: a reading it made ten times a second is made twice a second. A garbage collection that lets Home Assistant work for a while in the middle is two stalls, each with its own length and only its own part of the collection, and the time between them is counted in neither. A command that an integration sent itself, such as a thermostat integration setting a valve, names that integration as its sender on Devices, on Stalls and in alerts, where it used to say "Not known".

Co-authored with @Masterz69, [Masterz69](https://github.com/Masterz69), who asked who "Not known" was.

## [0.1.1](https://github.com/TheThinkingHome/latency_sentinel/releases/tag/0.1.1), December 25, 2026

The steps inside a stall are only its own: work Home Assistant ran just before or just after it is no longer drawn under it, on Details or in Where the Time Went on Causes. Each stall is stamped with when it ended, so an automation is listed under the stall that held it when two come close together. A template on a dashboard card is named as an open dashboard's. An automation that talks or waits is no longer told as slow. Announcements and delays are left out of an automation's own time however the steps are written, including side by side in a `parallel` where only one of the speakers is to talk. When a `queued` automation or script has to wait for its own previous run to finish, the Automations tab says so and for how long, where it used to look like a slow run. Commands keep the name of the automation that sent them in one rare case where it was lost. Every run in a burst is timed, however many come at once, and so is each call when one automation calls the same script several times. A run during which the clock was put right is left out instead of taking an hour. When the computer gives Home Assistant no processor time, the stall is named "Home Assistant paused" and no code is blamed. When Python's garbage collection takes half of a stall or more, the stall is named for it instead of the integration that happened to be running, one collection is one stall, and Details explains what garbage collection is and how to make it shorter. The list of whose work was waiting in a pile-up adds up to the most waiting. A record in the database that can't be read is taken out by itself, and the rest is kept. Bug reports take the diagnostics download on the GitHub issue, and the README says what is in it.

Co-authored with @Masterz69, [Masterz69](https://github.com/Masterz69), who found the steps that didn't belong to a stall and the pile-up list that didn't add up.

## [0.0.9](https://github.com/TheThinkingHome/latency_sentinel/releases/tag/0.0.9), December 23, 2026

Each stall now shows the steps that ran inside it. Details draws them as an outline, each step under the one that called it and joined to it by a line, with its time in milliseconds: each state saved, template rendered, automation set off and script step, Python's garbage collection, and the integration's own code. Causes splits each cause's time the same way. When Latency Sentinel needs to save processor time, it gives up what saves the most first; the steps can be sampled instead of timed, and "Stall outline" in Keep at Full Detail decides how long they are kept. Alert floors work at both ends, as Device Sentinel's freeze window does, from four new delta settings; time spent speaking is left out of an automation's own time; and Slow Updates says how slow. The Automations and Devices tabs gain Find and sortable headings, a command's line links to its device and its automation, the figures at the top of Stalls open what they count, each tab links to its wiki page, and a restart on a busy house reads today back far faster. A run counts as held up only when a stall held it for a hundredth of a second or more, the database is tidied once a week, and from this version on, going back to an older version keeps your history.

## [0.0.8](https://github.com/TheThinkingHome/latency_sentinel/releases/tag/0.0.8), December 19, 2026

Latency Sentinel adds alerts, off until chosen, as events your automations can use, spoken on your speakers, or both: Device Latency, Command Latency, Combined Latency, Home Assistant Latency, Automations & Scripts Delayed, Automations & Scripts Delaying Others, and Slow Updates. Each device, automation and script is judged against its own alert floor, learned each night from yesterday, with a percentage to move the floors of a kind together, quiet hours, holds during restarts and backups, and Send Test Alert. The dashboard gains a Settings page under ⋮, changes take effect without a restart, more commands are traced to the step that sent them, and garbage collection and other causes that are no integration are named in plain words.

## [0.0.7](https://github.com/TheThinkingHome/latency_sentinel/releases/tag/0.0.7), December 16, 2026

A new Devices tab lists every device that got a command, with each integration's totals and each device's commands: who sent each, the action, and a bar split into Home Assistant's part, any stall's hold and the device's own time, which comes from Device Sentinel 0.31.6 or later. Every command is saved for 14 days, fast or slow, with names only, never what it asked for.

## [0.0.6](https://github.com/TheThinkingHome/latency_sentinel/releases/tag/0.0.6), December 13, 2026

Latency Sentinel finds the delays that are not a single stall. Work piling up in Home Assistant's queue is one row, named for whose work was waiting; all 64 worker threads busy is a purple line; history falling behind the recorder is a teal line, and a red line and a repair card say when it stops saving. Integration updates that fail, time out or take longer than their interval are told once when they start and once when they recover, with daily counts. Each command to a device is timed in three parts, and one Home Assistant held for 0.5 s or more is listed with who sent it; with Device Sentinel 0.31.6 or later, a device that took 1 s or more, gave no answer or refused is listed too, with Home Assistant's own part taken out. Clock triggers are timed from the moment Home Assistant chose, a called script has its own line on Automations, a stall says what the integration was doing, and each kind of line has a fixed colour and a key. Runs and commands are checked against all of a busy day's stalls, and a run held up before it started reads delayed, not delaying.

## [0.0.5](https://github.com/TheThinkingHome/latency_sentinel/releases/tag/0.0.5), December 8, 2026

Latency Sentinel has its own dashboard in the sidebar, laid out like Device Sentinel's, with five tabs: Stalls, Causes, When, Automations and Details. Step back day by day through two weeks, or choose the last 24 hours, 7 days or 14 days; narrow the stalls by length, kind and what was running; open an integration's page, or an automation's traces when Home Assistant has one, from its name. Refresh lights up when there is new data, and monitoring can be turned off and on from the page. Restarts, integrations loading or failing, reloads, updates and backups are kept beside the stalls for 14 days, and memory cleared in the middle of a stall is noted beside it. Details lists each time Latency Sentinel stepped down to stay within its budget and each time it went back to full detail, a restart included. The diagnostics download shows how long Latency Sentinel took to set up and how much of that was its own work.

## [0.0.4](https://github.com/TheThinkingHome/latency_sentinel/releases/tag/0.0.4), December 7, 2026

You choose the most processor time Latency Sentinel may use each hour, 20 seconds by default, and what keeps its full detail longest. When it uses more, it first times only the automation runs a stall touched, then pauses automation timing, then watches for stalls less often, one step each 15 minutes, and takes each step back after an hour well under the budget. "Own processor time per hour" shows the cost over the last 15 minutes, the figure the budget works from, with the budget, the share of it used and the last full hour beside it. Each stall records how often stalls were being watched for when it was caught, and each step is kept for 14 days.

## [0.0.3](https://github.com/TheThinkingHome/latency_sentinel/releases/tag/0.0.3), December 6, 2026

Each stall is named and kept for 14 days, with daily totals for a year, and the stalls that hold up all of Home Assistant at once, such as Python clearing out memory, are recorded too. Each automation and script run is timed stage by stage, with its three slowest steps, and a stall during a run says whether something else held the run up or the run held up everything else. A script an automation waits for counts as part of that automation's run.
