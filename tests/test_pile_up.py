# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_pile_up.py, Version: 0.1.3 (2026-12-26)

"""Work piling up: many short pieces of work, none a stall, that keep a
new piece waiting its turn. Timed as a stall is, named for whose work was
waiting, never counted twice with a stall, and switched off with one
message when Home Assistant's queue cannot be read (rule LOOP-12)."""

from __future__ import annotations

import asyncio
import functools
import gc
import importlib.util
import logging
import pathlib
import socket
from collections import deque
from types import SimpleNamespace

from homeassistant.core import HomeAssistant

from custom_components.latency_sentinel import watchdog as watchdog_module
from custom_components.latency_sentinel.cause import (
    EVENT_LOOP,
    FINISHED_WORK,
    LIBRARY_OWNER,
    MANY,
    SEEN_BY_QUEUE,
    owner_frames,
    owner_of,
    owners_of,
    piled_up,
)
from custom_components.latency_sentinel.watchdog import LOOK_SECONDS, QUEUE_ATTRIBUTE, QueueWatch

from .test_harness_timing import OVER_TOLERANCE_SECONDS

SLOW_ONE = pathlib.Path(__file__).parent / "fixtures" / "custom_components" / "slow_one" / "__init__.py"
WITHIN = LOOK_SECONDS + OVER_TOLERANCE_SECONDS


@functools.cache
def _slow_one():
    """The stand-in integration, loaded once, so that loading it never
    holds the loop inside a test."""
    spec = importlib.util.spec_from_file_location("slow_one_stand_in", SLOW_ONE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _timed_pile_up(hass: HomeAssistant, pieces: int, each: float) -> tuple[float, list[float]]:
    """Queue the pile-up and return how long the loop then takes to work
    through it, the wait of the newest piece."""
    slow_one = _slow_one()
    loop = hass.loop
    started = loop.time()
    slow_one.pile_up(loop, pieces, each)
    finished: list[float] = []
    loop.call_soon(lambda: finished.append(loop.time()))
    return started, finished


def test_asyncio_keeps_waiting_work_where_the_watchdog_reads_it() -> None:
    """The queue the watchdog reads is where this Python's event loop
    keeps its waiting work, and is a deque."""
    loop = asyncio.new_event_loop()
    try:
        assert isinstance(getattr(loop, QUEUE_ATTRIBUTE), deque)
        loop.call_soon(print)
        assert len(getattr(loop, QUEUE_ATTRIBUTE)) == 1
    finally:
        loop.close()


async def test_work_piling_up_is_timed_and_named(hass: HomeAssistant, loaded_entry) -> None:
    """3,000 pieces of 0.15 ms each: none is a stall, but the last waits
    about 0.45 s. One pile-up, timed to within a look, named for the
    integration whose work was waiting, with how much was waiting."""
    watch = loaded_entry.runtime_data
    _slow_one()
    gc.collect()
    # Python clearing memory mid-way would be a stall of its own.
    gc.disable()
    try:
        await asyncio.sleep(LOOK_SECONDS * 3)
        started, finished = _timed_pile_up(hass, 3000, 0.00015)
        await asyncio.sleep(1.2)
    finally:
        gc.enable()
    waited = finished[0] - started
    piles = [stall for stall in watch.today_stalls if stall.seen_by == SEEN_BY_QUEUE]
    assert len(piles) == 1, watch.today_stalls
    (pile,) = piles
    assert abs(pile.seconds - waited) <= WITHIN, (pile.seconds, waited)
    assert pile.cause.integration == "slow_one"
    assert pile.cause.where[0].startswith("slow_one: ")
    assert pile.waiting_peak is not None and 1000 <= pile.waiting_peak <= 3001
    assert [stall for stall in watch.today_stalls if stall.seen_by != SEEN_BY_QUEUE] == [], "not also a late check"
    # Kept in the file and read back, with whose work was waiting.
    await watch.async_write()
    kept = await hass.async_add_executor_job(watch.database._load_stalls_sync, pile.local_date)
    (record,) = [stall for stall in kept if stall.seen_by == SEEN_BY_QUEUE]
    assert record.waiting_peak == pile.waiting_peak and record.where == list(pile.cause.where)


async def test_a_short_burst_is_not_a_pile_up(hass: HomeAssistant, loaded_entry) -> None:
    """Work that is through in less than a look never waits at two looks."""
    watch = loaded_entry.runtime_data
    await asyncio.sleep(LOOK_SECONDS * 3)
    _timed_pile_up(hass, 200, 0.0001)
    await asyncio.sleep(0.6)
    assert [stall for stall in watch.today_stalls if stall.seen_by == SEEN_BY_QUEUE] == []


async def test_work_waiting_on_a_stall_is_not_counted_again(hass: HomeAssistant, loaded_entry) -> None:
    """One piece holding the loop 0.5 s with work queued behind it is one
    stall, the watchdog's, not a pile-up as well."""
    watch = loaded_entry.runtime_data
    await asyncio.sleep(LOOK_SECONDS * 3)
    slow_one = _slow_one()
    hass.loop.call_soon(slow_one.hold_the_loop, 0.5)
    for _ in range(50):
        hass.loop.call_soon(slow_one.small_piece, 0.0001)
    await asyncio.sleep(1.2)
    assert [stall.seen_by for stall in watch.today_stalls] == ["watchdog"]


async def test_an_unreadable_queue_is_said_once_and_stalls_are_still_recorded(
    hass: HomeAssistant, loaded_entry, monkeypatch, caplog
) -> None:
    """Home Assistant's queue not where it is expected: no pile-ups, one
    message asking for it to be reported, every other stall as before."""
    watch = loaded_entry.runtime_data
    monkeypatch.setattr(watchdog_module, "QUEUE_ATTRIBUTE", "_not_there")
    caplog.set_level(logging.WARNING)
    for _ in range(2):
        watch.watchdog.stop()
        await asyncio.sleep(LOOK_SECONDS * 2)
        watch.watchdog.start()
    assert watch.watchdog.queue is None
    said = [r for r in caplog.records if "queue of work waiting its turn" in r.getMessage()]
    assert len(said) == 1 and "/issues" in said[0].getMessage()
    await asyncio.sleep(LOOK_SECONDS * 3)
    _timed_pile_up(hass, 3000, 0.00015)
    slow_one = _slow_one()
    await asyncio.sleep(1.0)
    hass.loop.call_soon(slow_one.hold_the_loop, 0.4)
    await asyncio.sleep(1.0)
    assert SEEN_BY_QUEUE not in [stall.seen_by for stall in watch.today_stalls]
    assert "watchdog" in [stall.seen_by for stall in watch.today_stalls]


class _Work:
    """A stand-in for a piece of waiting work."""

    def __init__(self, callback, args: tuple = ()) -> None:
        self._callback = callback
        self._args = args


def test_the_queue_watch_times_a_wait_as_a_stall_is_timed() -> None:
    """Seen waiting at looks 1.0 and 1.1 and gone at 1.2, after a look
    at 0.9: between 0.1 and 0.3 s, so 0.2 s; the most seen waiting, and
    whose."""
    queue: deque = deque()
    watch = QueueWatch(queue)
    waiter = _Work(len)
    queue.extend([_Work(len), waiter])
    assert watch.look(1.0, 0.9, covered=False) is None
    queue.append(_Work(len))
    assert watch.look(1.1, 1.0, covered=False) is None
    queue.clear()
    seconds, peak, owners = watch.look(1.2, 1.1, covered=False)
    assert abs(seconds - 0.2) < 1e-9 and peak == 3 and owners == [("unknown", 3)]


def test_a_wait_seen_at_one_look_only_is_not_a_pile_up() -> None:
    queue: deque = deque([_Work(len)])
    watch = QueueWatch(queue)
    assert watch.look(1.0, 0.9, covered=False) is None
    queue.clear()
    assert watch.look(1.1, 1.0, covered=False) is None


def test_a_wait_during_a_stall_is_left_to_the_stall() -> None:
    queue: deque = deque([_Work(len)])
    watch = QueueWatch(queue)
    watch.look(1.0, 0.9, covered=False)
    watch.look(1.1, 1.0, covered=True)
    queue.clear()
    assert watch.look(1.2, 1.1, covered=False) is None


async def test_busy_connections_are_not_a_pile_up(hass: HomeAssistant, loaded_entry) -> None:
    """asyncio queues a connection's one piece of work again each time
    data comes. With two busy at once, one is in the queue at look after
    look while the other runs, though each runs hundreds of times and
    nothing waits (rule LOOP-12). The developer's house had 13 such
    pile-ups in a morning, each with 1 waiting."""
    watch = loaded_entry.runtime_data
    await asyncio.sleep(0.3)
    before = len(watch.today_stalls)
    pairs = [socket.socketpair() for _ in range(2)]
    reads = []

    def read(receiving: socket.socket) -> None:
        reads.append(receiving.recv(1))
        _slow_one().hold_the_loop(0.003)

    for receiving, sending in pairs:
        receiving.setblocking(False)
        sending.send(b"x" * 10_000)
        hass.loop.add_reader(receiving, read, receiving)
    waits = []
    try:
        for _ in range(100):
            started = hass.loop.time()
            await asyncio.sleep(0.02)
            waits.append(hass.loop.time() - started - 0.02)
    finally:
        for receiving, sending in pairs:
            hass.loop.remove_reader(receiving)
            receiving.close()
            sending.close()
    await asyncio.sleep(0.4)
    assert len(reads) > 100
    assert max(waits) < LOOK_SECONDS
    assert [s for s in watch.today_stalls[before:] if s.seen_by == SEEN_BY_QUEUE] == []


async def test_a_pile_up_beside_a_busy_connection_is_still_timed(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    receiving, sending = socket.socketpair()
    receiving.setblocking(False)
    sending.setblocking(False)
    sending.send(b"x" * 10_000)
    hass.loop.add_reader(receiving, lambda: receiving.recv(1))
    try:
        await asyncio.sleep(0.5)
        before = len(watch.today_stalls)
        started, finished = _timed_pile_up(hass, 100, 0.008)
        while not finished:
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.3)
    finally:
        hass.loop.remove_reader(receiving)
        receiving.close()
        sending.close()
    (stall,) = [s for s in watch.today_stalls[before:] if s.seen_by == SEEN_BY_QUEUE]
    assert stall.waiting_peak >= 80
    assert abs(stall.seconds - (finished[0] - started)) <= WITHIN


class _Selector:
    """The connections asyncio knows, each with what reads and writes."""

    def __init__(self, *kept: tuple) -> None:
        self.kept = dict(enumerate(SimpleNamespace(data=data) for data in kept))

    def get_map(self) -> dict:
        return self.kept


def test_other_work_is_watched_in_a_connections_place() -> None:
    """The newest work that is not a connection's is watched from the
    first look, whether the connection reads or writes, so its wait is
    timed whole (rule LOOP-12)."""
    reader, writer, work = (type("Piece", (), {})() for _ in range(3))
    queue = deque([work, reader, writer])
    watch = QueueWatch(queue, _Selector((None, None), (reader, writer), "not a connection's"))
    assert watch.look(10.0, 9.9, False) is None
    assert watch.waiter is work
    watch.look(10.1, 10.0, False)
    assert watch.piling and watch.peak == 3
    queue.remove(work)
    # What waited is timed; the connection's work after it adds nothing.
    ended = watch.look(10.2, 10.1, False)
    assert ended is not None and abs(ended[0] - 0.2) < 1e-6
    for look in (10.3, 10.4, 10.5):
        assert watch.look(look, look - 0.1, False) is None
        assert watch.waiter is None and not watch.piling
    # Closed, a connection's work is let go.
    queue.clear()
    watch._selector = None
    del reader, writer
    gc.collect()
    assert all(ref() is None for ref in watch._connections)


def test_with_no_connections_to_read_any_work_is_watched() -> None:
    """As before, where asyncio does not keep them as expected."""
    piece = SimpleNamespace()
    watch = QueueWatch(deque([piece]))
    watch.look(10.0, 9.9, False)
    assert watch.waiter is piece


def test_asyncio_keeps_a_connections_work_where_the_watchdog_looks() -> None:
    """The reader of a connection is one piece of work, kept as one of a
    pair with what writes, in this Python's event loop."""
    loop = asyncio.new_event_loop()
    receiving, sending = socket.socketpair()
    try:
        loop.add_reader(receiving, print)
        kept = getattr(loop, watchdog_module.SELECTOR_ATTRIBUTE).get_map()[receiving].data
        assert isinstance(kept, tuple) and isinstance(kept[0], asyncio.Handle)
        assert QueueWatch(deque(), loop._selector)._is_a_connections(kept[0])
        assert not QueueWatch(deque(), loop._selector)._is_a_connections(loop.call_soon(print))
        loop.remove_reader(receiving)
    finally:
        loop.close()
        receiving.close()
        sending.close()


def test_the_next_piece_is_watched_as_soon_as_the_last_has_gone() -> None:
    queue: deque = deque([_Work(len)])
    watch = QueueWatch(queue)
    watch.look(1.0, 0.9, covered=False)
    newer = _Work(len)
    queue.popleft()
    queue.append(newer)
    watch.look(1.1, 1.0, covered=False)
    assert watch.waiter is newer and watch.sightings == 1


def test_a_queue_that_changes_as_it_is_read_passes_the_look_over() -> None:
    class Changing(deque):
        def __len__(self) -> int:
            raise RuntimeError("deque mutated during iteration")

    watch = QueueWatch(Changing())
    assert watch.look(1.0, 0.9, covered=False) is None


async def test_waiting_work_is_named_for_the_code_it_will_run(hass: HomeAssistant) -> None:
    """A function, a partial of one, a bound method, and a task named for
    the code it is awaiting, not for asyncio's (rules LOOP-12, CAUSE-02)."""
    slow_one = _slow_one()

    async def outer() -> None:
        await asyncio.sleep(0)

    class Holder:
        def method(self) -> None:
            """A method."""

    task = hass.loop.create_task(outer())
    try:
        assert owner_frames(slow_one.small_piece)[0][0].endswith("slow_one/__init__.py")
        assert owner_frames(functools.partial(slow_one.small_piece, 0.1))[0][0].endswith("slow_one/__init__.py")
        assert owner_frames(Holder().method)[0][2] == "method"
        assert owner_frames(task.cancel)[-1][2] == "outer"
        assert owner_frames(None) == []
        assert owners_of([_Work(slow_one.small_piece), _Work(slow_one.small_piece), _Work(None)]) == [
            ("slow_one", 2), ("unknown", 1)]
    finally:
        await task


def test_a_pile_up_is_named_for_an_integration_with_half_the_work_waiting() -> None:
    """Named for an integration with at least half of the work counted,
    else many sources, each owner kept with its count (rule LOOP-12)."""
    cause = piled_up([("unknown", 40), ("mqtt", 25), ("automation", 3), ("zha", 1)])
    assert cause.integration == MANY
    assert cause.where == ("unknown: 40 waiting", "mqtt: 25 waiting", "automation: 3 waiting", "others: 1 waiting")
    # With as many as can be named and no more, the rest is none.
    assert piled_up([("mqtt", 5), ("zha", 3), ("hue", 2)]).where[-1] == "others: 0 waiting"
    assert piled_up([("mqtt", 5), ("zha", 3)]).where == ("mqtt: 5 waiting", "zha: 3 waiting")
    assert piled_up([("mqtt", 35), ("unknown", 30), ("zha", 5)]).integration == "mqtt"
    assert piled_up([]).integration is None


async def test_a_pile_up_that_keeps_going_is_one_pile_up(hass: HomeAssistant, loaded_entry) -> None:
    """Work that keeps arriving as fast as it is handled, so the queue
    never empties for over a second: one pile-up for its whole length,
    not one for each piece watched in turn."""
    watch = loaded_entry.runtime_data
    slow_one = _slow_one()
    gc.collect()
    # Python clearing memory mid-way would be a stall of its own, and the
    # work waiting on it that stall's: not what this test is about.
    gc.disable()
    try:
        await asyncio.sleep(LOOK_SECONDS * 3)
        loop = hass.loop
        ran: list[float] = []
        started = loop.time()
        slow_one.rolling_pile_up(loop, 3000, 0.00015, started + 1.2, ran)
        await asyncio.sleep(2.4)
    finally:
        gc.enable()
    assert [stall for stall in watch.today_stalls if stall.seen_by != SEEN_BY_QUEUE] == []
    piles = [stall for stall in watch.today_stalls if stall.seen_by == SEEN_BY_QUEUE]
    assert len(piles) == 1, [(round(stall.seconds, 3), stall.waiting_peak) for stall in piles]
    assert abs(piles[0].seconds - (ran[0] - started)) <= WITHIN, (piles[0].seconds, ran[0] - started)
    assert piles[0].cause.integration == "slow_one"


def test_a_pile_up_goes_on_while_each_watched_piece_waits() -> None:
    """Three pieces watched in turn, the queue never empty: one pile-up,
    from before the first look that saw work waiting to the look that
    found the last gone, the most seen waiting at any look."""
    first, second, third = _Work(len), _Work(len), _Work(len)
    queue: deque = deque([first])
    watch = QueueWatch(queue)
    assert watch.look(1.0, 0.9, covered=False) is None
    queue.extend([_Work(len), _Work(len)])
    assert watch.look(1.1, 1.0, covered=False) is None
    queue.clear()
    queue.append(second)
    assert watch.look(1.2, 1.1, covered=False) is None
    assert watch.look(1.3, 1.2, covered=False) is None
    queue.clear()
    queue.append(third)
    assert watch.look(1.4, 1.3, covered=False) is None
    queue.clear()
    seconds, peak, _owners = watch.look(1.5, 1.4, covered=False)
    # Between 1.4 - 1.0 and 1.5 - 0.9: the middle.
    assert abs(seconds - 0.5) < 1e-9 and peak == 3


def test_whose_work_is_read_again_when_the_queue_has_doubled() -> None:
    slow_one = _slow_one()
    queue: deque = deque([_Work(len), _Work(len)])
    watch = QueueWatch(queue)
    watch.look(1.0, 0.9, covered=False)
    watch.look(1.1, 1.0, covered=False)
    assert watch.owners == [("unknown", 2)]
    queue.appendleft(_Work(slow_one.small_piece))
    watch.look(1.2, 1.1, covered=False)
    assert watch.owners == [("unknown", 2)], "not yet doubled"
    queue.extendleft([_Work(slow_one.small_piece)] * 3)
    watch.look(1.3, 1.2, covered=False)
    assert watch.owners == [("slow_one", 4), ("unknown", 2)]


def test_a_stall_during_a_pile_up_ends_it_where_it_was_last_timed() -> None:
    """Work waiting from a stall's start is the stall's: the pile-up ends
    with the last piece found gone before it."""
    first, second = _Work(len), _Work(len)
    queue: deque = deque([first])
    watch = QueueWatch(queue)
    watch.look(1.0, 0.9, covered=False)
    watch.look(1.1, 1.0, covered=False)
    queue.clear()
    queue.append(second)
    assert watch.look(1.2, 1.1, covered=False) is None
    seconds, _peak, _owners = watch.look(1.3, 1.2, covered=True)
    assert abs(seconds - 0.2) < 1e-9
    queue.clear()
    assert watch.look(1.4, 1.3, covered=False) is None, "not counted again"


async def test_python_s_helpers_are_named_for_the_task_they_work_for(hass: HomeAssistant) -> None:
    """Clearing up after a finished task, and handing a result to a task
    waiting on it, are named for the integration whose task it is."""
    slow_one = _slow_one()
    loop = hass.loop
    finished = loop.create_task(slow_one.waits_for(loop.create_future()))
    await asyncio.sleep(0)
    finished.cancel()
    await asyncio.gather(finished, return_exceptions=True)
    assert owner_of(_Work(set().discard, (finished,))) == "slow_one"
    result = loop.create_future()
    waiting = loop.create_task(slow_one.waits_for(result))
    await asyncio.sleep(0)
    try:
        assert owner_of(_Work(set().discard, (result,))) == "slow_one"
    finally:
        result.set_result(None)
        await waiting


async def test_work_with_no_integration_is_named_for_what_it_is(hass: HomeAssistant) -> None:
    """Python's own event loop, a library, and clearing up after work
    that finished, rather than not known; none is a cause."""
    import attr  # noqa: PLC0415 - a library Home Assistant installs

    slow_one = _slow_one()
    at_once = asyncio.Task(slow_one.done_at_once(), loop=hass.loop, eager_start=True)
    assert at_once.done()
    assert owner_of(_Work(asyncio.sleep)) == EVENT_LOOP
    assert owner_of(_Work(attr.asdict)) == f"{LIBRARY_OWNER}attr"
    assert owner_of(_Work(set().discard, (at_once,))) == FINISHED_WORK
    assert owner_of(_Work(set().discard, ("not a task",))) == "unknown"
    assert piled_up([(EVENT_LOOP, 9), (FINISHED_WORK, 8), (f"{LIBRARY_OWNER}attr", 7)]).integration == MANY

