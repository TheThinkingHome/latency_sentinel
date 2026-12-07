# Changelog

Each Latest release of Latency Sentinel is listed here, newest first. Pre-releases are on the [releases page](https://github.com/TheThinkingHome/latency_sentinel/releases).

## [0.0.4](https://github.com/TheThinkingHome/latency_sentinel/releases/tag/0.0.4), December 7, 2026

You choose the most processor time Latency Sentinel may use each hour, 20 seconds by default, and what keeps its full detail longest. When it uses more, it first times only the automation runs a stall touched, then pauses automation timing, then watches for stalls less often, one step each 15 minutes, and takes each step back after an hour well under the budget. "Own processor time per hour" shows the cost over the last 15 minutes, the figure the budget works from, with the budget, the share of it used and the last full hour beside it. Each stall records how often stalls were being watched for when it was caught, and each step is kept for 14 days.

## [0.0.3](https://github.com/TheThinkingHome/latency_sentinel/releases/tag/0.0.3), December 6, 2026

Each stall is named and kept for 14 days, with daily totals for a year, and the stalls that hold up all of Home Assistant at once, such as Python clearing out memory, are recorded too. Each automation and script run is timed stage by stage, with its three slowest steps, and a stall during a run says whether something else held the run up or the run held up everything else. A script an automation waits for counts as part of that automation's run.
