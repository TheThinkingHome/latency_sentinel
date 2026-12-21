# Latency Sentinel

![Version](https://img.shields.io/github/v/release/TheThinkingHome/latency_sentinel?include_prereleases&label=Version&color=41BDF5)
![License](https://img.shields.io/github/license/TheThinkingHome/latency_sentinel?label=License&color=41BDF5)
![Tests](https://img.shields.io/github/actions/workflow/status/TheThinkingHome/latency_sentinel/test.yml?branch=main&label=Tests)
![Validate](https://img.shields.io/github/actions/workflow/status/TheThinkingHome/latency_sentinel/validate.yml?branch=main&label=Validate)
![Lint](https://img.shields.io/github/actions/workflow/status/TheThinkingHome/latency_sentinel/lint.yml?branch=main&label=Lint)
![CodeQL](https://img.shields.io/github/actions/workflow/status/TheThinkingHome/latency_sentinel/codeql.yml?branch=main&label=CodeQL)

**Find out why your smart home occasionally feels sluggish.** Latency Sentinel catches slow moments in Home Assistant and your automations, records how long they lasted, and shows what was happening at the time.

## The Problem

You walk into a room, the motion sensor spots you, and the light turns on in under a second. Then, every now and then, that same light takes five seconds or more. By the time you go looking for the cause, everything is fast again.

Was Home Assistant busy doing something else? Did the automation get stuck on a condition or template? Or was the device itself slow to respond? Tracking it down usually means digging through automation traces and log files, and the slow run has often rolled off the list before you even look.

## What It Does Today

Latency Sentinel watches quietly in the background and saves a clear record of every slow moment so you can inspect it later.

- **Catches Home Assistant stalls.** Whenever Home Assistant stops responding for a tenth of a second or more, Latency Sentinel logs when it happened, how long it lasted, and which integration was running. This includes whole-system pauses such as Python's garbage collection, and a garbage collection in the middle of an integration's work is noted beside its stall.
- **Breaks down automations and scripts step by step.** Every run is timed from trigger to finish, a clock trigger from the moment Home Assistant chose to run it: startup delay, conditions, actions, and the three slowest steps, ignoring any delays you intentionally added. If a stall happens during a run, Latency Sentinel tells you whether Home Assistant held the automation up or the automation caused the stall. Scripts that an automation waits on are timed as part of that run.
- **Finds the slowdowns that aren't a single stall.** Work piling up in Home Assistant's queue, all 64 worker threads busy, history falling behind what happened, and integration updates that fail or take longer than their interval each get a line of their own, beside the stalls.
- **Times every command to your devices.** Each command to a light, switch, fan, cover or lock is saved with who sent it, the step of the automation or script that sent it, the action, and Home Assistant's own part. One Home Assistant held for half a second or more is listed with what held it. With [Device Sentinel](https://github.com/TheThinkingHome/device_sentinel) 0.31.6 or later installed, the device's own time to answer is shown beside it, and a device Device Sentinel says has stopped reporting, or whose bridge is down, is marked.
- **Shows it all on its own dashboard.** "Latency Sentinel" in the sidebar, for admins, laid out like [Device Sentinel](https://github.com/TheThinkingHome/device_sentinel)'s. Seven tabs: "Stalls", each stall with why it happened and what was happening in Home Assistant between them; "Causes", each cause's share of the time Home Assistant was held up; "When", hour by hour; "Automations", each one's runs, what set them off and what held them up; "Devices", every device that got a command, with Home Assistant's part and, from [Device Sentinel](https://github.com/TheThinkingHome/device_sentinel), the device's own time; "Details", one stall down to the line of code that was running; and "Alerts", where you choose what you're told about. Step back day by day through two weeks, or look at the last 24 hours, 7 days or 14 days. It reads its figures when you open it or press Refresh; press Refresh twice to keep it live, so new stalls and commands appear as they happen.
- **Gives you quick sensors and full details.** Check the **"Worst stall today"**, **"Last stall"**, and **"Automations delayed or delaying today"** sensors at a glance, or download the diagnostics file for the day's stalls and the runs they touched, in full.
- **Keeps history across restarts.** Detailed stalls, runs and commands are saved for 14 days, and daily totals are kept for a full year, so restarting Home Assistant won't wipe out your clues.
- **Keeps a record of what happened.** Restarts, integrations loading or failing, reloads, updates and backups are kept beside the stalls for 14 days, so a slowdown can be lined up with what changed. A stall during one of Home Assistant's own backups is marked "during a backup".
- **Tells you only what you choose.** Every alert starts off. On the "Alerts" tab, pick the kinds you want as events for your automations, spoken on a voice assistant, or both. Each device and automation is judged against its own usual time, so a blind that always takes two seconds stays quiet while a light that suddenly does is heard.

## Reading the Needle: Most of What You See Is Normal

Latency Sentinel is a tachometer, not a check-engine light.

When a car sits at a stoplight, the tachometer reads zero. Press the gas and the needle climbs through every RPM in between, doing ordinary work the engine was built to handle. It rarely touches the redline. Latency Sentinel watches Home Assistant's event loop the exact same way. It logs every stall it sees, beginning with stalls as short as 0.1 seconds. Most of those entries are just Home Assistant running: Python taking out the trash with garbage collection, an integration refreshing its data, or a template re-rendering.

Every machine has its own redline. A Raspberry Pi 4, for example, is a commuter car that redlines at 3,500 RPM; a more powerful mini-PC is built to rev up to 8,000. The same workload that barely nudges the needle on a mini-PC can rattle the dashboard on a Pi. Compare your house to itself, not to someone else's screenshot.

**Look for two things:**

1. **The redline.** Stalls long enough to feel, where a light answers late, a voice announcement drags, or an automation fires behind schedule.
2. **The odometer.** A single 0.2-second stall means nothing. Two thousand of them from the same integration or template add up to minutes of your day lost to *death by a thousand cuts*.

The wiki explains [how to read the tachometer and trace a stall to its real source](https://github.com/TheThinkingHome/latency_sentinel/wiki/How-Latency-Sentinel-Works).

## What's Planned

| Area | Status |
|---|---|
| **Home Assistant stalls and what was running** | Working |
| **Automations and scripts, stage by stage** | Working |
| **Self-monitoring within a processor budget you set** | Working |
| **A dashboard of its own** | Working |
| **Work backed up waiting its turn inside Home Assistant** | Working |
| **Home Assistant's history falling behind** | Working |
| **Timers firing late** | Working |
| **Integrations slow to update** | Working |
| **Commands slow to leave Home Assistant** | Working |
| **Slow devices** | Working with [Device Sentinel](https://github.com/TheThinkingHome/device_sentinel) 0.31.6 or later: the device's own answer time, apart from Home Assistant's |
| **Events your automations can use, and spoken announcements** | Working |

## The End Goal

When a light comes on late, you won't have to catch the slowdown in the act. You'll be able to look up that exact moment and see whether Home Assistant was busy, the automation was slow, the command took too long to leave, or the device itself lagged.

Over days and weeks, patterns will stand out: the same automation running late five times this week, slowdowns that started right after an integration update, or a camera automation slowing down the rest of the house every evening. You'll know what to fix, what to report to an integration's author, and whether a change actually helped.

## Built to Stay Lightweight

A tool that watches for slowdowns should never cause them. Latency Sentinel tracks its own overhead and reports it on the **"Own processor time per hour"** sensor so you can verify its impact on your own system.

| Metric | Latency Sentinel's Cost |
|---|---|
| **Per minute** | About 0.12 seconds |
| **Per hour** | About 7 seconds |
| **Delay added to Home Assistant** | About 0.05 milliseconds, once per second |

*Measured on a real home running Home Assistant 2026.12.2 (Home Assistant OS on x86-64) on 13 December 2026, with all its detections on. Check the sensor for your own system's numbers.*

You stay in control with the **"Processor Time Budget"** setting (20 seconds per hour by default, or roughly half of one percent of a single CPU core). If Latency Sentinel goes over your limit, it automatically scales back detail until it is back under budget. Use **"Keep at Full Detail"** to choose which measurements stay at full detail the longest.

## What It Changes While Monitoring

To time work Home Assistant doesn't time itself, Latency Sentinel wraps a few of Home Assistant's own functions for the whole system while **"Monitoring"** is on. Each wrapper calls the original unchanged and only notes when it started and ended. If Home Assistant changes one of these places, Latency Sentinel leaves it alone and says so once in the log.

| What | Where | Why |
|---|---|---|
| `Entity.async_request_call` | `commands.py` | How long each command takes on Home Assistant's side |
| `Entity.async_device_update` | `updates.py` | Slow and failing entity updates |
| `DataUpdateCoordinator._async_refresh` | `updates.py` | Slow and failing coordinator updates |
| `_async_update` of Command Line's sensor, binary sensor, cover and switch entities | `updates.py` | Command Line runs its own timer rather than Home Assistant's polling |

It also hooks in at three more places:

- A small marker task goes into the recorder's queue now and then, to measure how far behind history is (`recorder_watch.py`).
- A garbage collection callback (`gc.callbacks`) times Python's garbage collection (`watchdog.py`).
- A watchdog thread reads where the event loop and the worker threads are while Home Assistant is held (`watchdog.py`, `workers.py`). It reads only and changes nothing.

Turning **"Monitoring"** off puts every original back, removes the callback, stops the watchdog thread and sends no more markers. If something in your system behaves oddly and you want to rule Latency Sentinel out, turn **"Monitoring"** off, with no restart needed.

## Installation

Install Latency Sentinel from the Home Assistant Marketplace using its repository link:

1. Go to **Settings > Marketplace** and select **Add from link**.
2. Under **GitHub link**, enter `TheThinkingHome/latency_sentinel` and select **Add**. If prompted for the type, choose **Integration**.
3. Open Latency Sentinel's page, select **Install**, confirm the version, and select **Install** again.
4. Go to **Settings > Devices and Services > Add Integration** and search for **Latency Sentinel**. If Home Assistant asks for a restart first, use the repair under **Settings > System > Repairs**.

On Home Assistant 2026.10, add the same link under **Custom repositories** in HACS instead.

*(Requires Home Assistant 2026.10 or newer.)*

## Getting Help

- **Something isn't working:** Open a [bug report](https://github.com/TheThinkingHome/latency_sentinel/issues/new/choose).
- **Have an idea:** Open a [feature request](https://github.com/TheThinkingHome/latency_sentinel/issues/new/choose) and tell us what was slow in your house that it would have helped explain.
- **Security issue:** Please report it privately as described in [SECURITY.md](SECURITY.md) rather than opening a public issue.

## Contributing

You don't need to write code to help. A real house with real slow moments is the most valuable thing you can share. See [CONTRIBUTING.md](CONTRIBUTING.md) to get started. The design rules Latency Sentinel follows are in the [`developer`](developer/Main__Rulebook.md) folder, and the code references them by name.

## AI Disclosure

Latency Sentinel is built with AI assistance under my direction. [AI_DISCLOSURE.md](AI_DISCLOSURE.md) explains exactly what the AI does and how every release is verified.

---

**License:** GPL-3.0-or-later. Copyright (C) 2026 James Lander, The Thinking Home.
