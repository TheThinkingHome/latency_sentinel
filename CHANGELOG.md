# Changelog

Each Latest release of Latency Sentinel is listed here, newest first. Pre-releases are on the [releases page](https://github.com/TheThinkingHome/latency_sentinel/releases).

## [0.0.5](https://github.com/TheThinkingHome/latency_sentinel/releases/tag/0.0.5), December 8, 2026

Latency Sentinel has its own dashboard in the sidebar, laid out like Device Sentinel's, with five tabs: Stalls, Causes, When, Automations and Details. Step back day by day through two weeks, or choose the last 24 hours, 7 days or 14 days; narrow the stalls by length, kind and what was running; open an integration's page, or an automation's traces when Home Assistant has one, from its name. Refresh lights up when there is new data, and monitoring can be turned off and on from the page. Restarts, integrations loading or failing, reloads, updates and backups are kept beside the stalls for 14 days, and memory cleared in the middle of a stall is noted beside it. Details lists each time Latency Sentinel stepped down to stay within its budget and each time it went back to full detail, a restart included. The diagnostics download shows how long Latency Sentinel took to set up and how much of that was its own work.

## [0.0.4](https://github.com/TheThinkingHome/latency_sentinel/releases/tag/0.0.4), December 7, 2026

You choose the most processor time Latency Sentinel may use each hour, 20 seconds by default, and what keeps its full detail longest. When it uses more, it first times only the automation runs a stall touched, then pauses automation timing, then watches for stalls less often, one step each 15 minutes, and takes each step back after an hour well under the budget. "Own processor time per hour" shows the cost over the last 15 minutes, the figure the budget works from, with the budget, the share of it used and the last full hour beside it. Each stall records how often stalls were being watched for when it was caught, and each step is kept for 14 days.

## [0.0.3](https://github.com/TheThinkingHome/latency_sentinel/releases/tag/0.0.3), December 6, 2026

Each stall is named and kept for 14 days, with daily totals for a year, and the stalls that hold up all of Home Assistant at once, such as Python clearing out memory, are recorded too. Each automation and script run is timed stage by stage, with its three slowest steps, and a stall during a run says whether something else held the run up or the run held up everything else. A script an automation waits for counts as part of that automation's run.
