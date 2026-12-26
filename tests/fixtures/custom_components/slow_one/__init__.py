# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/fixtures/custom_components/slow_one/__init__.py, Version: 0.1.2 (2026-12-26)

"""A stand-in for a custom integration that holds the event loop, so a
test can check that the stall names it (rule CAUSE-02). It lives under a
`custom_components/<name>/` folder, as a real one does."""

import asyncio
import time

from homeassistant.helpers.event import async_track_state_change_event


def hold_the_loop(seconds: float) -> None:
    """Compute for a while on the loop, as a slow integration does."""
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        pass


def wait_on_the_loop(seconds: float) -> None:
    """Wait on the loop without working, as a blocking network or disk
    call does: the loop is held, but uses no processor time."""
    time.sleep(seconds)


def hold_all_of_python(seconds: float) -> float:
    """One long call into compiled code, which no other thread can
    interrupt, the watchdog's included (rule LOOP-10): the clock is read
    over and over, with no Python code run between two readings, until
    the time asked for has passed. However fast or busy the machine, the
    hold is never shorter than asked. Returns how long it held Python."""
    started = time.perf_counter()
    any(map((started + seconds).__le__, iter(time.perf_counter, None)))
    return time.perf_counter() - started


def small_piece(seconds: float) -> None:
    """One short piece of work, far shorter than a look."""
    hold_the_loop(seconds)


def pile_up(loop, pieces: int, each: float) -> None:
    """Queue many short pieces of work at once, as an integration
    handling a burst of messages does: none holds the loop for long, but
    the last waits for all the others (rule LOOP-12)."""
    for _ in range(pieces):
        loop.call_soon(small_piece, each)


def rolling_piece(loop, seconds: float, until: float, ran: list) -> None:
    """One short piece of work that queues another in its place until a
    set time: the queue stays full and never empties, as when messages
    keep arriving faster than they can be handled."""
    hold_the_loop(seconds)
    ran[:] = [loop.time()]
    if loop.time() < until:
        loop.call_soon(rolling_piece, loop, seconds, until, ran)


def rolling_pile_up(loop, pieces: int, each: float, until: float, ran: list) -> None:
    """Queue a pile-up that keeps going until a set time (rule LOOP-12)."""
    for _ in range(pieces):
        loop.call_soon(rolling_piece, loop, each, until, ran)


async def waits_for(future) -> None:
    """A task of this integration's, waiting on a result."""
    await future


async def done_at_once() -> None:
    """A task of this integration's that finishes without waiting."""


def busy_worker(release) -> None:
    """A job of this integration's that keeps a worker thread busy until
    it is let go."""
    release.wait(5)


async def turn_on(hass, entity_id: str, blocking: bool = True) -> None:
    """Send a command of this integration's own accord."""
    await hass.services.async_call("test", "turn_on", {"entity_id": entity_id}, blocking=blocking)


async def turn_everything_on(hass, context=None) -> None:
    """Ask for a general action, passed on to each entity's own."""
    await hass.services.async_call("everything", "turn_on", {}, blocking=True, context=context)


def follow_the_room(hass, sensor: str, entity_id: str) -> None:
    """Pass each new reading of the room on to a valve, as a thermostat
    integration does: from a state listener, through its own layers, by
    position, with no context and without waiting for the answer."""

    async def send(domain, service, data, target) -> None:
        await hass.services.async_call(domain, service, data, False, None, target, False)

    async def changed(event) -> None:
        await send("test", "turn_on", {}, {"entity_id": entity_id})

    async_track_state_change_event(hass, [sensor], changed)


async def turn_on_after_a_wait(hass, entity_id: str) -> None:
    """The same, after waiting for something else first."""
    await asyncio.sleep(0.01)
    await turn_on(hass, entity_id)


async def turn_on_side_by_side(hass, entity_id: str) -> None:
    """Two at once, as an integration with several valves sends them."""
    await asyncio.gather(turn_on(hass, entity_id), turn_on(hass, entity_id, False))


def turn_on_from_a_thread(hass, entity_id: str) -> None:
    """The same from a worker thread."""
    hass.services.call("test", "turn_on", {"entity_id": entity_id}, blocking=True)
