# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/fixtures/custom_components/slow_one/__init__.py, Version: 0.0.8 (2026-12-18)

"""A stand-in for a custom integration that holds the event loop, so a
test can check that the stall names it (rule CAUSE-02). It lives under a
`custom_components/<name>/` folder, as a real one does."""

import time


def hold_the_loop(seconds: float) -> None:
    """Compute for a while on the loop, as a slow integration does."""
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        pass


def wait_on_the_loop(seconds: float) -> None:
    """Wait on the loop without working, as a blocking network or disk
    call does: the loop is held, but uses no processor time."""
    time.sleep(seconds)


# Additions in each sample of `speed`: few enough that measuring holds
# the loop for a few thousandths of a second, never a stall's worth.
SAMPLE = 200_000


def speed() -> float:
    """How long a million additions take here, from the fastest of three
    samples: a sample slowed by another thread would make a hold too
    short."""
    fastest = float("inf")
    for _ in range(3):
        started = time.perf_counter()
        sum(range(SAMPLE))
        fastest = min(fastest, time.perf_counter() - started)
    return fastest * 1_000_000 / SAMPLE


def hold_all_of_python(seconds: float, per_million: float | None = None) -> float:
    """One long call into compiled code, which no other thread can
    interrupt, the watchdog's included (rule LOOP-10). Returns how long
    the call held Python, since its speed is only estimated. A test whose
    hold must begin the moment its callback does measures the speed
    first, in an earlier callback, and passes it."""
    if per_million is None:
        per_million = speed()
    started = time.perf_counter()
    sum(range(int(1_000_000 * seconds / per_million)))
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
