# Latency Sentinel

> [!CAUTION]
> **Do not install Latency Sentinel yet.** It already records stalls and automation runs, but it is still being built, and what it records may change from one version to the next. This page will say when it is ready to use.

![Version](https://img.shields.io/github/v/release/TheThinkingHome/latency_sentinel?include_prereleases&label=Version&color=41BDF5)
![License](https://img.shields.io/github/license/TheThinkingHome/latency_sentinel?label=License&color=41BDF5)
![Tests](https://img.shields.io/github/actions/workflow/status/TheThinkingHome/latency_sentinel/test.yml?branch=main&label=Tests)
![Validate](https://img.shields.io/github/actions/workflow/status/TheThinkingHome/latency_sentinel/validate.yml?branch=main&label=Validate)
![Lint](https://img.shields.io/github/actions/workflow/status/TheThinkingHome/latency_sentinel/lint.yml?branch=main&label=Lint)
![CodeQL](https://img.shields.io/github/actions/workflow/status/TheThinkingHome/latency_sentinel/codeql.yml?branch=main&label=CodeQL)

**Latency Sentinel tells you when Home Assistant or one of your automations is slow, how long it took, and what Home Assistant was doing at the time.**

## The Problem

You walk into a room, the motion sensor sees you, and the light comes on in under a second. Then, once in a while, the same light takes five seconds or more. By the time you look, everything works again.

The cause could be Home Assistant itself, busy with something else. It could be the automation, waiting on a condition or a template. Or it could be the device. Finding out means reading automation traces and log files, and the slow run is usually gone from both by the time you look.

## What It Does Today

Latency Sentinel watches quietly in the background and keeps a record of each slow moment.

**Home Assistant stalls.** When Home Assistant stops answering for a tenth of a second or more, Latency Sentinel records when, for how long, and the integration that was running. That includes stalls that hold up all of Home Assistant at once, such as Python clearing out memory.

**Automations and scripts, stage by stage.** Each run is timed from trigger to finish: how long it took to start, its conditions, its actions, and its three slowest steps. Time you asked it to wait is left out. A stall during a run is named in one of two ways: it delayed the run, because Home Assistant was busy with something else, or the run caused it. A script an automation waits for counts as part of that automation's run.

**What you see.** Sensors for "Worst stall today", "Last stall" and "Automations delayed or delaying today", and a diagnostics download with the day's stalls and runs in full.

**What it keeps.** Each stall and each run for 14 days, and each day's totals for a year, so the record carries on after a restart.

**It sends no notifications.** It keeps a record for you to look at.

## What's Planned

| Area | Status |
|---|---|
| **Home Assistant stalls and what was running** | Working |
| **Automations and scripts, stage by stage** | Working |
| **Its own cost, within a budget you set** | Working |
| **Work waiting its turn inside Home Assistant** | Planned |
| **Home Assistant's history falling behind** | Planned |
| **Timers that fire late** | Planned |
| **Integrations slow to update** | Planned |
| **Commands slow to leave Home Assistant** | Planned |
| **A slow device, mesh or network** | Planned: Latency Sentinel will name it as the likely cause, and [Device Sentinel](https://github.com/TheThinkingHome/device_sentinel) is the place to look further |
| **A dashboard** | Planned, once the record is complete |

## When It's Finished

When a light comes on late, you'll look up the moment and see why: Home Assistant was busy, the automation was slow, the command took its time, or the device was. You won't have to catch it in the act.

Over days, the record shows patterns: the same automation late five times this week, slowdowns that start the day an integration updated, or a camera automation that holds up the rest of the house every evening. That tells you what to fix, what to report to an integration's author, and whether the fix worked.

## What It Costs

A tool that watches for slowness must not cause any. Latency Sentinel measures its own cost and shows it on the "Own processor time per hour" sensor, so you can read it on your own system.

| | Latency Sentinel's own cost |
|---|---|
| **Per minute** | about 0.1 seconds |
| **Per hour** | about 5.9 seconds |
| **Delay added to Home Assistant** | about 0.05 thousandths of a second, once a second |

*Measured on a real house: Home Assistant 2026.12.0 on Home Assistant OS, on an x86-64 machine, 3 December 2026. Your own system's figure is on the sensor.*

You set the most it may use: "Processor Time Budget" in its settings, 20 seconds an hour by default, about half of one percent of one processor core. If it goes over, it watches in less detail until it is back within the budget. "Keep at Full Detail" chooses what gives way last.

## Installation

Latency Sentinel installs from the Marketplace in Home Assistant, by its link.

1. Go to **Settings > Marketplace** and select **Add from link**.
2. Under **GitHub link**, enter `TheThinkingHome/latency_sentinel` and select **Add**. If you're asked for the type, choose **Integration**.
3. Open Latency Sentinel's page, select **Install**, check the version, and select **Install** again.
4. Go to **Settings > Devices and Services > Add Integration** and search for Latency Sentinel. If Home Assistant asks for a restart first, use the repair under **Settings > System > Repairs**.

On Home Assistant 2026.10, add the same link under **Custom repositories** in HACS instead.

*(Requires Home Assistant 2026.10 or newer)*

## Getting Help

- **Something isn't working:** open a [bug report](https://github.com/TheThinkingHome/latency_sentinel/issues/new/choose).
- **An idea:** open a [feature request](https://github.com/TheThinkingHome/latency_sentinel/issues/new/choose). Say what was slow in your house that it would have explained.
- **A security problem:** report it privately, as [SECURITY.md](SECURITY.md) describes. Don't open a public issue.

## Contributing

You don't need to write code to help. A house with slow moments is the most useful thing you can share. [CONTRIBUTING.md](CONTRIBUTING.md) explains how. The rules Latency Sentinel follows are in the [`developer`](developer/Main__Rulebook.md) folder, and the code refers to them by name.

## AI Disclosure

Latency Sentinel is built with AI assistance under my direction. [AI_DISCLOSURE.md](AI_DISCLOSURE.md) explains exactly what the AI does and how each release is checked.

---

**License:** GPL-3.0-or-later. Copyright (C) 2026 James Lander, The Thinking Home.
