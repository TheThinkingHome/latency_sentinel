# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/device_states.py, Version: 1.5.2 (2026-12-30)

"""What Device Sentinel says about each device now (rule LOOP-20).

Device Sentinel announces when a device has a problem, when it clears or
is set aside, and when a hub, bridge, broker or Wi-Fi network carrying
devices goes down and comes back. Latency Sentinel keeps the latest of
each, so the Devices view can say a device had stopped reporting, and a
command sent to it meanwhile can say so too. Only names, kinds and times
are kept. Latency Sentinel never asks Device Sentinel anything: it only
hears what Device Sentinel announces to every listener.
"""

from __future__ import annotations

import contextlib
import json
import re
from collections import deque
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any

from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.util import dt as dt_util

EVENT_FAULT = "device_sentinel_fault"
EVENT_RECOVERED = "device_sentinel_recovered"
EVENT_WITHDRAWN = "device_sentinel_withdrawn"
EVENT_UPSTREAM_DOWN = "device_sentinel_upstream_down"
EVENT_UPSTREAM_RESTORED = "device_sentinel_upstream_restored"
EVENTS = (EVENT_FAULT, EVENT_RECOVERED, EVENT_WITHDRAWN, EVENT_UPSTREAM_DOWN, EVENT_UPSTREAM_RESTORED)

# Happenings kept for the Stalls list (rule EVT-02).
UPSTREAM_DOWN = "ds_upstream_down"
UPSTREAM_RESTORED = "ds_upstream_restored"

# Device Sentinel's kinds, worst first; the first four mean the device
# has stopped reporting, the rest that it still reports.
STOPPED_KINDS = ("unavailable", "frozen", "unknown", "never_reported")
KIND_WORDS = {
    "unavailable": "unavailable",
    "frozen": "stopped reporting",
    "unknown": "state unknown",
    "never_reported": "never reported",
    "low_battery": "low battery",
    "falling_battery": "battery falling",
    "short_drop_outs": "short drop-outs",
    "railed_signal": "signal stuck at its limit",
}
# How many outages and devices are kept at most, against a flood.
KEPT_AT_MOST = 2000
# The last announcements heard, kept across a restart, so one can be
# confirmed from the diagnostics after Home Assistant restarts.
LAST_HEARD = 20
WORD = re.compile(r"[a-z0-9_]{1,64}")


def stopped_words(state: str) -> str:
    """A command's kept state in words: the device's own problem, or the
    hub or network that was down (rule LOOP-20)."""
    if not state:
        return ""
    if state.startswith("upstream:"):
        return f"while {state.removeprefix('upstream:')} was down"
    return f"the device was {KIND_WORDS.get(state, state.replace('_', ' '))}"


class DeviceStates:
    """Hears Device Sentinel's problem and outage announcements and keeps
    the latest for each device and each outage (rule LOOP-20)."""

    def __init__(self, hass: HomeAssistant, note: Callable[[str, str, str], None] | None = None) -> None:
        self.hass = hass
        # Each device with a problem now: its kinds worst first, since
        # when, and its name.
        self.faults: dict[str, dict[str, Any]] = {}
        # Each outage now, by its kind and name: since when, how many
        # devices, and which, when Device Sentinel names them.
        self.outages: dict[str, dict[str, Any]] = {}
        self.heard = 0
        self.last_heard: deque[dict[str, Any]] = deque(maxlen=LAST_HEARD)
        self._note = note
        self._unsubs: list[CALLBACK_TYPE] = []

    @callback
    def start(self) -> None:
        if not self._unsubs:
            self._unsubs = [self.hass.bus.async_listen(name, self._heard) for name in EVENTS]

    @callback
    def stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs = []

    # ------------------------------------------------------------ hearing

    @callback
    def _heard(self, event: Event) -> None:
        with contextlib.suppress(Exception):
            self._read(str(event.event_type), event.data)

    def _read(self, kind: str, data: Mapping[str, Any]) -> None:
        self.heard += 1
        self.last_heard.append(_heard_line(kind, data))
        if kind in (EVENT_UPSTREAM_DOWN, EVENT_UPSTREAM_RESTORED):
            self._upstream(kind, data)
            return
        device_id = data.get("device_id")
        if not isinstance(device_id, str) or not device_id:
            return
        if kind == EVENT_FAULT:
            kinds = [k for k in data.get("kinds") or [] if isinstance(k, str)]
            if not kinds:
                return
            if device_id not in self.faults and len(self.faults) >= KEPT_AT_MOST:
                return
            self.faults[device_id] = {
                "kinds": kinds, "since": str(data.get("since") or dt_util.utcnow().isoformat()),
                "name": str(data.get("name") or ""),
            }
            return
        fault = self.faults.get(device_id)
        if fault is None:
            return
        # A recovery clears one kind; a problem set aside clears those
        # it names, or all of them when it names none.
        cleared = [data["kind"]] if kind == EVENT_RECOVERED and isinstance(data.get("kind"), str) else (
            [k for k in data.get("kinds") or [] if isinstance(k, str)] if kind == EVENT_WITHDRAWN else []
        )
        self._clear(device_id, cleared or fault["kinds"])

    def _clear(self, device_id: str, cleared: list[str]) -> None:
        """End these problems of a device. The kinds that mean silence
        are one condition: Device Sentinel changes one for another without
        a word while the device stays silent, so the end of any of them
        ends them all, or the one announced first would stay for ever."""
        fault = self.faults[device_id]
        if any(kind in STOPPED_KINDS for kind in cleared):
            cleared = [*cleared, *STOPPED_KINDS]
        remaining = [kind for kind in fault["kinds"] if kind not in cleared]
        if remaining:
            fault["kinds"] = remaining
        else:
            del self.faults[device_id]

    @callback
    def answered(self, device_id: str, reported: datetime) -> None:
        """A device confirmed a command, so it reports: a stop it was
        still marked with is over, however its end was missed. Not one
        that began after the answer (rule LOOP-20)."""
        fault = self.faults.get(device_id)
        if fault is None or not any(kind in STOPPED_KINDS for kind in fault["kinds"]):
            return
        since = dt_util.parse_datetime(str(fault.get("since") or ""))
        if since is not None and dt_util.as_utc(since) > dt_util.as_utc(reported):
            return
        self._clear(device_id, list(STOPPED_KINDS))

    def _upstream(self, kind: str, data: Mapping[str, Any]) -> None:
        upstream_kind = str(data.get("kind") or "")
        name = str(data.get("name") or upstream_kind or "an upstream")
        key = f"{upstream_kind}|{name}"
        count = data.get("devices")
        ids = data.get("device_ids")
        if kind == EVENT_UPSTREAM_DOWN:
            if key not in self.outages and len(self.outages) >= KEPT_AT_MOST:
                return
            self.outages[key] = {
                "kind": upstream_kind, "name": name,
                "since": str(data.get("since") or dt_util.utcnow().isoformat()),
                "devices": count if isinstance(count, int) else None,
                # An outage that does not name its devices: not known,
                # not none (rule LOOP-20).
                "device_ids": sorted(i for i in ids if isinstance(i, str))[:KEPT_AT_MOST]
                if isinstance(ids, list) else None,
            }
            if self._note is not None:
                self._note(UPSTREAM_DOWN, name, f"{upstream_kind}|{count if isinstance(count, int) else ''}")
        else:
            self.outages.pop(key, None)
            seconds = data.get("for_seconds")
            if self._note is not None:
                self._note(
                    UPSTREAM_RESTORED, name,
                    f"{upstream_kind}|{count if isinstance(count, int) else ''}|"
                    f"{round(seconds) if isinstance(seconds, (int, float)) else ''}",
                )

    # ------------------------------------------------------------ reading

    def state_of(self, device_id: str) -> str:
        """What Device Sentinel says of a device now, kept with a command
        sent to it: the kind of its stop when it has stopped reporting, or
        "upstream:<name>" when what carries it is down; empty otherwise."""
        if not device_id:
            return ""
        fault = self.faults.get(device_id)
        if fault is not None and fault["kinds"] and fault["kinds"][0] in STOPPED_KINDS:
            return str(fault["kinds"][0])
        for outage in self.outages.values():
            if outage["device_ids"] is not None and device_id in outage["device_ids"]:
                return f"upstream:{outage['name']}"
        return ""

    def now_of(self, device_id: str) -> dict[str, str] | None:
        """What the Devices view says beside a device: its worst problem in
        words and since when, or the outage that covers it."""
        fault = self.faults.get(device_id)
        if fault is not None and fault["kinds"]:
            return {"words": KIND_WORDS.get(fault["kinds"][0], fault["kinds"][0].replace("_", " ")),
                    "since": fault["since"], "stopped": "1" if fault["kinds"][0] in STOPPED_KINDS else ""}
        for outage in self.outages.values():
            if outage["device_ids"] is not None and device_id in outage["device_ids"]:
                return {"words": f"{outage['name']} down", "since": outage["since"], "stopped": "1"}
        return None

    # ------------------------------------------------------------ keeping

    def dumps(self) -> str:
        """Kept in the file with each write, so a restart keeps what
        Device Sentinel said (rule STOR-08)."""
        return json.dumps(
            {"faults": self.faults, "outages": self.outages, "last_heard": list(self.last_heard)}, sort_keys=True
        )

    def restore(self, text: str | None) -> None:
        with contextlib.suppress(Exception):
            if text:
                kept = json.loads(text)
                faults, outages = kept.get("faults") or {}, kept.get("outages") or {}
                for device_id, fault in faults.items():
                    self.faults.setdefault(device_id, fault)
                for key, outage in outages.items():
                    self.outages.setdefault(key, outage)
                heard_now = list(self.last_heard)
                self.last_heard.clear()
                for line in [*(kept.get("last_heard") or []), *heard_now]:
                    if isinstance(line, dict):
                        self.last_heard.append(line)

    def as_dict(self) -> dict[str, Any]:
        """For the diagnostics: counts only, names stay in the house."""
        return {
            "listening": bool(self._unsubs),
            "heard": self.heard,
            "devices_with_a_problem": len(self.faults),
            "stopped_reporting": sum(1 for f in self.faults.values() if f["kinds"] and f["kinds"][0] in STOPPED_KINDS),
            "outages": len(self.outages),
            "outages_naming_devices": sum(1 for o in self.outages.values() if o["device_ids"] is not None),
            "last_heard": list(reversed(self.last_heard)),
        }


def _heard_line(kind: str, data: Mapping[str, Any]) -> dict[str, Any]:
    """One announcement, as the diagnostics show it: when, which, the
    device's registry id and the kinds, never a device's or a network's
    name (rule LOOP-20). Only short words in lower case are kept, so no
    name can ride in on a field."""
    line: dict[str, Any] = {"at_utc": dt_util.utcnow().isoformat(), "event": kind.removeprefix("device_sentinel_")}
    if kind in (EVENT_UPSTREAM_DOWN, EVENT_UPSTREAM_RESTORED):
        line["kind"] = _word(data.get("kind"))
        line["devices"] = data.get("devices") if isinstance(data.get("devices"), int) else None
        line["names_devices"] = isinstance(data.get("device_ids"), list)
        return line
    line["device_id"] = _word(data.get("device_id"))
    if kind == EVENT_RECOVERED:
        line["kind"] = _word(data.get("kind"))
    else:
        line["kinds"] = [word for k in data.get("kinds") or [] if (word := _word(k))]
    if kind == EVENT_WITHDRAWN:
        line["reason"] = _word(data.get("reason"))
    return line


def _word(value: Any) -> str:
    """A value kept only when it is a short word of lower-case letters,
    digits and underscores, such as a kind or a registry id."""
    return value if isinstance(value, str) and WORD.fullmatch(value) else ""

