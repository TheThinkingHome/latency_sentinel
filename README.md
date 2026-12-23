[![Stars](https://img.shields.io/github/stars/TheThinkingHome/latency_sentinel?label=Stars&color=41BDF5&logo=github&logoColor=white&style=flat)](https://github.com/TheThinkingHome/latency_sentinel/stargazers)
[![Version](https://img.shields.io/github/v/release/TheThinkingHome/latency_sentinel?label=Version&color=41BDF5)](https://github.com/TheThinkingHome/latency_sentinel/releases/latest)
[![License](https://img.shields.io/github/license/TheThinkingHome/latency_sentinel?label=License&color=41BDF5)](LICENSE)

<img alt="Latency Sentinel. Finds out why your smart home feels slow." src="https://raw.githubusercontent.com/TheThinkingHome/latency_sentinel/main/docs/images/latency-sentinel-banner.svg">

# Latency Sentinel

[![Tests](https://img.shields.io/github/actions/workflow/status/TheThinkingHome/latency_sentinel/test.yml?branch=main&label=Tests)](https://github.com/TheThinkingHome/latency_sentinel/actions/workflows/test.yml)
[![Validate](https://img.shields.io/github/actions/workflow/status/TheThinkingHome/latency_sentinel/validate.yml?branch=main&label=Validate)](https://github.com/TheThinkingHome/latency_sentinel/actions/workflows/validate.yml)
[![Lint](https://img.shields.io/github/actions/workflow/status/TheThinkingHome/latency_sentinel/lint.yml?branch=main&label=Lint)](https://github.com/TheThinkingHome/latency_sentinel/actions/workflows/lint.yml)
[![CodeQL](https://img.shields.io/github/actions/workflow/status/TheThinkingHome/latency_sentinel/codeql.yml?branch=main&label=CodeQL)](https://github.com/TheThinkingHome/latency_sentinel/actions/workflows/codeql.yml)

**Find out why your smart home occasionally feels sluggish.** Latency Sentinel catches slow moments in Home Assistant and your automations, records how long they lasted, and shows what was happening at the time.

## The Problem

You walk into a room, the motion sensor spots you, and the light turns on in under a second. Then, every now and then, that same light takes five seconds or more. By the time you go looking for the cause, everything is fast again.

Was Home Assistant busy doing something else? Did the automation get stuck on a condition or template? Or was the device itself slow to respond? Tracking it down usually means digging through automation traces and log files, and the slow run has often rolled off the list before you even look.

## What It Does

Latency Sentinel watches quietly in the background and keeps a record of every slow moment, so you can look it up later.

| What | What you get |
|---|---|
| **Stalls** | Each time Home Assistant stops answering for 0.1 s or more: when, how long, which integration was running and why, including Python's garbage collection. |
| **Each step inside a stall** | The states saved, templates rendered, automations set off and script steps that held it, and Python's garbage collection, drawn as an outline with their times, so a stall that names ESPHome can show the template sensor that really took the time. |
| **Automations and scripts** | Every run timed step by step: whether a stall held it up, whether it caused the stall, and whether it was waiting for its own previous run to finish. Delays and spoken announcements don't count against it. |
| **Slowdowns that aren't one stall** | Work piling up, all worker threads busy, history falling behind, and integration updates that fail or run longer than their interval. |
| **Commands to devices** | Who sent each one, from which step, and how long it spent in Home Assistant. With [Device Sentinel](https://github.com/TheThinkingHome/device_sentinel) 0.31.6 or later, the device's own time too. |
| **A dashboard** | Seven tabs (Stalls, Causes, When, Automations, Devices, Details, Alerts), any day of the last two weeks, live when you want it, and its settings under **⋮**. Find and sort on Automations and Devices, links from a command to its device and automation, and a link on each tab to the wiki. |
| **Alerts** | Off until you choose. Events for your automations, a voice assistant saying it out loud, or both. Each device and automation judged against its own alert floor, with margins you can set as in Device Sentinel. Quiet hours and **Send Test Alert**. |
| **Sensors and diagnostics** | "Worst stall today", "Last stall" and "Automations delayed or delaying today", plus a diagnostics download with the day in full. |
| **History** | 14 days of stalls, runs, commands, restarts, updates and backups, and a year of daily totals, kept across restarts. |

## Installation

Latency Sentinel is in the Home Assistant Marketplace, and in HACS before Home Assistant 2026.11. Requires Home Assistant 2026.10 or newer.

[![Open Latency Sentinel in your Home Assistant's Marketplace, or in HACS before 2026.11.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=TheThinkingHome&repository=latency_sentinel&category=integration)

### Home Assistant 2026.11 and Newer

1. Go to **Settings > Marketplace**, search for **Latency Sentinel**, and open it.
2. Select **Install**, then **Install** again in the dialog.
3. If the setup page doesn't open on its own, go to **Settings > Devices and Services > Add Integration** and search for **Latency Sentinel**. If Home Assistant asks for a restart first, use the repair under **Settings > System > Repairs**.

### Home Assistant 2026.10

1. Open **HACS**, search for **Latency Sentinel**, and open it.
2. Click **Download**, then restart Home Assistant.
3. Go to **Settings > Devices and Services > Add Integration** and search for **Latency Sentinel**.

## Your First Day

There is nothing to set up. Latency Sentinel starts watching as soon as you add it.

1. **Let it run for a day.** Home Assistant is always slow for a minute or two after a restart. The dashboard marks those stalls apart from the rest.
2. **Open Latency Sentinel in the sidebar.** The **Causes** tab shows what held Home Assistant up the longest. Start with the top row.
3. **When something feels slow, note the time.** Then find that time on the **Stalls** tab and press it to see what was running.
4. **Turn on Alerts if you want to hear about it.** They are off until you tick **On** on the **Alerts** tab and choose what you want to hear.
5. **Add [Device Sentinel](https://github.com/TheThinkingHome/device_sentinel).** Latency Sentinel times Home Assistant's side of a command. Device Sentinel times the device's side, so together they tell you whether to look at Home Assistant or at the light.

## Reading the Needle: Most of What You See Is Normal

Latency Sentinel is a tachometer, not a check-engine light.

When a car sits at a stoplight, the tachometer reads zero. Press the gas and the needle climbs through every RPM in between, doing ordinary work the engine was built to handle. It rarely touches the redline. Latency Sentinel watches Home Assistant's event loop the exact same way. It logs every stall it sees, beginning with stalls as short as 0.1 seconds. Most of those entries are just Home Assistant running: Python taking out the trash with garbage collection, an integration refreshing its data, or a template re-rendering.

Every machine has its own redline. A Raspberry Pi 4, for example, is a commuter car that redlines at 3,500 RPM; a more powerful mini-PC is built to rev up to 8,000. The same workload that barely nudges the needle on a mini-PC can rattle the dashboard on a Pi. Compare your house to itself, not to someone else's screenshot.

**Look for two things:**

1. **The redline.** Stalls long enough to feel, where a light answers late, a voice announcement drags, or an automation fires behind schedule.
2. **The odometer.** A single 0.2-second stall means nothing. Two thousand of them from the same integration or template add up to minutes of your day lost to *death by a thousand cuts*.

The wiki explains [how to read the tachometer and trace a stall to its real source](https://github.com/TheThinkingHome/latency_sentinel/wiki/How-Latency-Sentinel-Works).

## What It Has Already Caught

- A **command-line sensor** its owner thought ran once a day was running every 30 seconds. Each run during his hourly backup held Home Assistant up for as long as 4.5 seconds. One setting change later, those stalls were gone.
- A **template sensor** counting ESPHome devices was worked out again on every temperature reading, about 0.2 seconds each time on a Raspberry Pi 4. Its owner set it to run once a minute, and those stalls were gone.
- An **earthquake feed** accounted for 97 stalls and 81% of one house's stalled time in a single morning. It was removed.

Sometimes the answer is that nothing is wrong. The [wiki](https://github.com/TheThinkingHome/latency_sentinel/wiki) has more of what it has found, including the stalls that turned out to be useful work.

## Built to Stay Lightweight

A tool that watches for slowdowns should never cause them. Latency Sentinel tracks its own overhead and reports it on the **"Own processor time per hour"** sensor so you can verify its impact on your own system.

| Metric | Latency Sentinel's Cost |
|---|---|
| **Per minute** | About 0.12 seconds |
| **Per hour** | About 7 seconds |
| **Delay added to Home Assistant** | About 0.05 milliseconds, once per second |

*Measured with Latency Sentinel 0.0.9 on a real home running Home Assistant 2026.12.3 (Home Assistant OS on x86-64) on 23 December 2026, with all its detections on. Check the sensor for your own system's numbers.*

You stay in control with the **"Processor Time Budget"** setting (20 seconds per hour by default, or roughly half of one percent of a single CPU core). If Latency Sentinel goes over your limit, it automatically scales back detail until it is back under budget, giving up what saves the most first. Use **"Keep at Full Detail"** to choose which measurements stay at full detail the longest.

## What It Changes While Monitoring

To time work Home Assistant doesn't time itself, Latency Sentinel wraps a few of Home Assistant's own functions for the whole system while **"Monitoring"** is on. Each wrapper calls the original unchanged and only notes when it started and ended. If Home Assistant changes one of these places, Latency Sentinel leaves it alone and says so once in the log.

| What | Where | Why |
|---|---|---|
| `Entity.async_request_call` | `commands.py` | How long each command takes on Home Assistant's side |
| `Entity.async_device_update` | `updates.py` | Slow and failing entity updates |
| `DataUpdateCoordinator._async_refresh` | `updates.py` | Slow and failing coordinator updates |
| `_async_update` of Command Line's sensor, binary sensor, cover and switch entities | `updates.py` | Command Line runs its own timer rather than Home Assistant's polling |
| `StateMachine.async_set_internal` | `outline.py` | How long each state saved took, with every listener it called, inside a stall |
| `Template.async_render_to_info` | `outline.py` | How long each tracked template took to render inside a stall, and what it belongs to |
| `AutomationEntity.async_trigger` | `outline.py` | How long each automation set off held Home Assistant inside a stall, its waits left out |
| `_ScriptRun._async_step` | `outline.py` | How long each script step held Home Assistant inside a stall, its waits left out |

It also hooks in at three more places:

- A small marker task goes into the recorder's queue now and then, to measure how far behind history is (`recorder_watch.py`).
- A garbage collection callback (`gc.callbacks`) times Python's garbage collection (`watchdog.py`).
- A watchdog thread reads where the event loop and the worker threads are while Home Assistant is held (`watchdog.py`, `workers.py`), and when the processor budget asks, samples a stall's stack in place of the four stopwatches above (`outline.py`). It reads only and changes nothing.

Turning **"Monitoring"** off puts every original back, removes the callback, stops the watchdog thread and sends no more markers. If something in your system behaves oddly and you want to rule Latency Sentinel out, turn **"Monitoring"** off, with no restart needed.

## Documentation

The [wiki](https://github.com/TheThinkingHome/latency_sentinel/wiki) explains each tab and setting.

- [Installation and Setup](https://github.com/TheThinkingHome/latency_sentinel/wiki/Installation-and-Setup)
- [How Latency Sentinel Works](https://github.com/TheThinkingHome/latency_sentinel/wiki/How-Latency-Sentinel-Works)
- [The Dashboard](https://github.com/TheThinkingHome/latency_sentinel/wiki/The-Dashboard)
- [Looking Up a Slow Moment](https://github.com/TheThinkingHome/latency_sentinel/wiki/Looking-Up-a-Slow-Moment)
- [Alerts](https://github.com/TheThinkingHome/latency_sentinel/wiki/Alerts)
- [FAQ and Troubleshooting](https://github.com/TheThinkingHome/latency_sentinel/wiki/FAQ-and-Troubleshooting)

## Getting Help

- **Something isn't working:** open a [bug report](https://github.com/TheThinkingHome/latency_sentinel/issues/new/choose) and attach your diagnostics download (**Settings > Devices and Services > Latency Sentinel**, the three dots, **Download diagnostics**). It shows what was running when your house was slow, so most questions are answered the first time. It names your devices, entities and automations, so look through it before you attach it. [What's in the file](CONTRIBUTING.md#whats-in-the-file) lists the rest.
- **An idea:** open a [feature request](https://github.com/TheThinkingHome/latency_sentinel/issues/new/choose). Say what was slow in your house that it would have explained.
- **A security problem:** report it privately, as [SECURITY.md](SECURITY.md) describes. Don't open a public issue.

## Contributing

You don't need to write code to help. A real house with real slow moments is the most valuable thing you can share. See [CONTRIBUTING.md](CONTRIBUTING.md) to get started. The design rules Latency Sentinel follows are in the [`developer`](developer/Main__Rulebook.md) folder, and the code references them by name.

## Integration Status

| Area | Status | Notes |
|---|---|---|
| **Stalls and causes** | Stable | When, how long, and what was running. |
| **Steps inside a stall** | Working | Timed while the processor budget allows, sampled when it doesn't. |
| **Automations and scripts** | Working | Automations written in YAML need an `id` line to be timed. |
| **Commands** | Working | Home Assistant's side of each command. The device's side needs Device Sentinel 0.31.6 or later. |
| **Alerts** | Working | Judged against each device's and automation's own normal. The margins may be tuned as more houses report. |
| **History** | Stable | 14 days in detail and a year of daily totals. From 0.0.9 on, going back to an older version keeps it. |

Each Latest release is listed in the [changelog](CHANGELOG.md) and on the [releases page](https://github.com/TheThinkingHome/latency_sentinel/releases).

## AI Disclosure

Latency Sentinel is built with AI assistance under my direction. [AI_DISCLOSURE.md](AI_DISCLOSURE.md) explains exactly what the AI does and how every release is verified.

---

**License:** GPL-3.0-or-later. Copyright (C) 2026 James Lander, The Thinking Home.
