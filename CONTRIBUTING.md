# Contributing to Latency Sentinel

A slow moment depends on the house it happens in: the hardware Home Assistant runs on, the integrations it runs, and the automations you've written. Latency Sentinel knows only the houses it has seen. Your house, your reports of slow moments and your opinion are what shape it, and you don't need to write a line of code to help.

## Your House Is What's Missing

These houses are wanted most:

- **Slow or busy hardware:** a Raspberry Pi, an ODROID or a small mini PC running many integrations.
- **Cloud integrations that update in bursts:** alarm systems, heating, energy meters and appliances that poll a cloud.
- **Large houses:** hundreds of devices, or many automations that fire together.
- **Installs not seen yet:** Home Assistant Container or Core instead of Home Assistant OS.

## Report a Slow Moment

When something in your house is slow, note the time it happened, as closely as you can. The time is how a slow moment is found in Latency Sentinel's record. Then open a [bug report](https://github.com/TheThinkingHome/latency_sentinel/issues/new/choose) with the time, what was slow, and what you expected, and attach your diagnostics download:

1. Go to **Settings > Devices and Services > Latency Sentinel**.
2. Open the three dots and choose **Download diagnostics**. The file covers the current day, so download it before midnight.
3. If you also run Device Sentinel, attach its download too. Together they show both sides of a slow command.

Nothing leaves your system unless you attach it yourself. Latency Sentinel sends nothing anywhere.

## What's in the File

Before you attach the file, open it in a text editor and read it. Here is what to expect.

**Never included:** passwords, tokens or other credentials, your home network addresses, the text of your templates, or the values an automation or a command carried.

**Included:** the names of your devices, entities, automations, scripts and integrations, the times things ran and how long they took, the speakers you chose for alerts, your time zone, and Home Assistant's own list of the custom integrations you run. Names are included because a name is how a slow moment is traced to what caused it.

## Tell Me What You Think

Open an issue titled "Review" and say what helped and what didn't. An opinion from someone who ran it for a week is worth more than a feature request.

## Pull Requests

Read the [rulebook](developer/Main__Rulebook.md) first. Each rule says what Latency Sentinel does and names the tests that prove it, and the code cites the rules by ID. A change to behaviour changes its rule first.

- Run `tools/setup_container.sh` from the repository's top folder to build the test environment, then the suite it prints.
- Add tests named for the rule they prove. A test about timing measures a real stall, never a frozen clock.
- Keep the suite passing on all three Home Assistant versions, and ruff clean.

## License

By contributing, you agree that your contribution is licensed under GPL-3.0-or-later, the licence of this repository.
