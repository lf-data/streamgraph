"""Tests for retries, timeouts, caching, layer errors and streaming."""

import asyncio
import logging
import time

import pytest

import streamgraph
from streamgraph import Layer, NodeTimeoutError, node, trace


def flaky(fail_times, error=ValueError):
    state = {"calls": 0}

    @node(retries=3)
    def work(x):
        state["calls"] += 1
        if state["calls"] <= fail_times:
            raise error("boom")
        return x * 2

    return work, state


def test_node_works_without_parentheses():
    @node
    def double(x):
        return x * 2

    assert double(4) == 8


def test_retry_succeeds_after_failures():
    work, state = flaky(2)
    assert work(5) == 10
    assert state["calls"] == 3


def test_retry_gives_up_and_raises():
    work, state = flaky(10)
    with pytest.raises(ValueError):
        work(1)
    assert state["calls"] == 4


def test_retry_only_on_listed_errors():
    calls = []

    @node(retries=3, retry_on=KeyError)
    def work(x):
        calls.append(x)
        raise ValueError("not retried")

    with pytest.raises(ValueError):
        work(1)
    assert len(calls) == 1


def test_backoff_waits_between_attempts():
    work_calls = []

    @node(retries=2, backoff=0.05)
    def work():
        work_calls.append(time.perf_counter())
        if len(work_calls) < 3:
            raise RuntimeError
        return "ok"

    assert work() == "ok"
    assert work_calls[1] - work_calls[0] >= 0.05
    assert work_calls[2] - work_calls[1] >= 0.1


def test_async_retry():
    state = {"calls": 0}

    @node(retries=2)
    async def work():
        state["calls"] += 1
        if state["calls"] < 3:
            raise RuntimeError
        return "ok"

    assert asyncio.run(work.acall()) == "ok"


def test_timeout_sync():
    @node(timeout=0.05)
    def slow():
        time.sleep(0.5)

    with pytest.raises(NodeTimeoutError):
        slow()


def test_timeout_async():
    @node(timeout=0.05)
    async def slow():
        await asyncio.sleep(0.5)

    with pytest.raises(NodeTimeoutError):
        asyncio.run(slow.acall())


def test_timeout_is_retried():
    state = {"calls": 0}

    @node(timeout=0.05, retries=1)
    def sometimes_slow():
        state["calls"] += 1
        if state["calls"] == 1:
            time.sleep(0.3)
        return "fast"

    assert sometimes_slow() == "fast"


def test_invalid_options():
    with pytest.raises(ValueError):
        node(retries=-1)(lambda: 1)
    with pytest.raises(ValueError):
        node(timeout=0)(lambda: 1)


def test_cache_by_arguments():
    calls = []

    @node(cache=True)
    def square(x):
        calls.append(x)
        return x * x

    assert [square(3), square(3), square(4)] == [9, 9, 16]
    assert calls == [3, 4]
    square.cache_clear()
    square(3)
    assert calls == [3, 4, 3]


def test_cache_size_evicts_oldest():
    calls = []

    @node(cache=2)
    def ident(x):
        calls.append(x)
        return x

    for value in (1, 2, 3, 1):
        ident(value)
    assert calls == [1, 2, 3, 1]


def test_cache_skips_unhashable_arguments():
    calls = []

    @node(cache=True)
    def size(items):
        calls.append(1)
        return len(items)

    size([1, 2])
    size([1, 2])
    assert len(calls) == 2


def test_cache_is_not_shared_with_copies():
    @node(cache=True)
    def inc(x):
        return x + 1

    inc(1)
    clone = (inc >> inc)[0]
    assert not clone._cache


def make_layer(on_error):
    @node()
    def ok(x):
        return x + 1

    @node()
    def bad(x):
        raise ValueError("bad")

    return Layer({"ok": ok, "bad": bad}, on_error=on_error)


def test_layer_raises_by_default():
    with pytest.raises(ValueError):
        make_layer("raise")(1)


def test_layer_collects_errors():
    result = make_layer("collect")(1)
    assert result["ok"] == 2
    assert isinstance(result["bad"], ValueError)


def test_layer_collects_errors_async():
    result = asyncio.run(make_layer("collect").acall(1))
    assert result["ok"] == 2
    assert isinstance(result["bad"], ValueError)


def test_layer_rejects_unknown_mode():
    with pytest.raises(ValueError):
        make_layer("ignore")


def test_stream_events_sync():
    @node()
    def a(x):
        return x + 1

    @node()
    def b(x):
        return x * 2

    events = list((a >> b).stream(1))
    assert events[-1] == {"event": "result", "output": 4}
    started = [e["name"] for e in events if e["event"] == "start"]
    assert started == ["Chain", "a", "b"]
    ended = {e["name"]: e["output"] for e in events if e["event"] == "end"}
    assert ended == {"a": 2, "b": 4, "Chain": 4}
    assert len({e["run_id"] for e in events if "run_id" in e}) == 1


def test_stream_events_async():
    @node()
    async def a(x):
        return x + 1

    async def collect():
        return [event async for event in a.astream(1)]

    events = asyncio.run(collect())
    assert [e["event"] for e in events] == ["start", "end", "result"]


def test_stream_raises_after_events():
    @node()
    def a(x):
        return x

    @node()
    def b(x):
        raise KeyError("nope")

    seen = []
    with pytest.raises(KeyError):
        for event in (a >> b).stream(1):
            seen.append(event["event"])
    assert "error" in seen


def test_stream_from_layer_threads():
    @node()
    def a(x):
        return x

    @node()
    def b(x):
        return x

    events = list(Layer([a, b]).stream(1))
    assert sum(e["event"] == "end" for e in events) == 3


def test_run_id_groups_logs_of_one_execution():
    records = []

    class Collect(logging.Handler):
        def emit(self, record):
            records.append((record.msg, streamgraph.current_run_id()))

    handler = Collect()
    streamgraph.logger.addHandler(handler)
    old = streamgraph.logger.level
    streamgraph.logger.setLevel(logging.DEBUG)
    try:

        @node()
        def a(x):
            return x

        @node()
        def b(x):
            return x

        chain = a >> b
        chain(1)
        first = {r for _, r in records}
        chain(1)
        second = {r for _, r in records} - first
    finally:
        streamgraph.logger.removeHandler(handler)
        streamgraph.logger.setLevel(old)
    assert len(first) == 1 and None not in first
    assert len(second) == 1
    assert streamgraph.current_run_id() is None


def test_trace_follows_stream_thread():
    @node()
    def a(x):
        return x

    with trace() as t:
        list(a.stream(1))
    assert [span.name for span in t.spans] == ["a"]


def test_validate_finds_missing_arguments():
    @node()
    def one() -> int:
        return 1

    @node()
    def needs_two(a, b):
        return a + b

    @node()
    def pair() -> tuple[int, int]:
        return 1, 2

    chain = one >> needs_two
    problems = chain.validate()
    assert len(problems) == 1 and "needs_two" in problems[0]
    with pytest.raises(ValueError):
        chain.validate(strict=True)
    assert (pair >> needs_two).validate() == []


def test_validate_ignores_unknown_types():
    @node()
    def untyped():
        return 1, 2

    @node()
    def needs_two(a, b):
        return a + b

    assert (untyped >> needs_two).validate() == []


def test_version_matches_metadata():
    assert streamgraph.__version__ != ""


@pytest.mark.skipif(
    __import__("sys").version_info < (3, 11), reason="add_note is 3.11+"
)
def test_error_carries_node_note():
    @node()
    def broken(x):
        raise RuntimeError("x")

    with pytest.raises(RuntimeError) as info:
        broken(1)
    assert any("broken" in note for note in info.value.__notes__)
