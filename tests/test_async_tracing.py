"""Tests for async execution, tracing and loop limits."""

import asyncio
import time

import pytest

from streamgraph import Layer, ifnode, loopnode, node, trace


@node()
async def fetch(x):
    """Pretend to fetch something."""
    await asyncio.sleep(0.05)
    return x + 1


@node()
def double(x):
    """Double a number."""
    return x * 2


@node()
def total(*values):
    """Sum values."""
    return sum(values)


def test_async_node_runs_synchronously():
    """Async nodes work in sync chains via asyncio.run."""
    assert fetch(1) == 2
    assert (fetch >> double)(1) == 4


def test_async_node_inside_loop_requires_acall():
    """Calling a sync chain with async nodes inside a loop is an error."""

    async def scenario():
        with pytest.raises(RuntimeError, match="acall"):
            (fetch >> double)(1)

    asyncio.run(scenario())


def test_acall_chain_and_layer_run_concurrently():
    """Await async nodes and gather layer members with acall."""
    chain = fetch >> [fetch, fetch, fetch, double] >> total

    async def scenario():
        start = time.perf_counter()
        result = await chain.acall(1)
        return result, time.perf_counter() - start

    result, elapsed = asyncio.run(scenario())
    assert result == 3 + 3 + 3 + 4
    assert elapsed < 0.14  # two sequential sleeps, not four


def test_acall_conditionals():
    """Run IfNode and LoopNode with acall."""

    @ifnode(true_node=fetch, false_node=double)
    def small(x):
        return x < 10

    @loopnode(loop_node=fetch >> double)
    def big(x):
        return x > 20

    async def scenario():
        return await small.acall(1), await small.acall(50), await big.acall(0)

    assert asyncio.run(scenario()) == (2, 100, 30)


def test_loop_max_iterations():
    """A loop with max_iterations stops with an error."""

    @loopnode(loop_node=double, max_iterations=5)
    def never(x):
        return False

    with pytest.raises(RuntimeError, match="5 iterations"):
        never(1)


def test_trace_records_nested_spans():
    """trace() records a span per node, chain and layer."""
    chain = (double >> Layer([double, double]) >> total) | "pipeline"
    with trace(capture_io=True) as t:
        assert chain(1) == 8
    kinds = [(span.kind, span.name) for span in t.spans]
    assert kinds[0] == ("Chain", "pipeline")
    assert ("Layer", "Layer") in kinds
    assert len([k for k in kinds if k == ("Node", "double")]) == 3
    by_id = {span.span_id: span for span in t.spans}
    layer_children = [
        span
        for span in t.spans
        if span.parent_id is not None and by_id[span.parent_id].kind == "Layer"
    ]
    assert len(layer_children) == 2  # context follows worker threads
    assert t.spans[0].output == 8
    assert all(span.duration_ms is not None for span in t.spans)
    assert "Chain pipeline" in t.summary()
    assert t.to_dict()[0]["output"] == 8


def test_trace_records_errors():
    """Failed spans keep the error message."""

    @node()
    def boom(x):
        raise ValueError("bad")

    with trace() as t:
        with pytest.raises(ValueError):
            (double >> boom)(1)
    assert t.errors[0].name == "boom"
    assert t.errors[0].error == "ValueError: bad"


def test_trace_async():
    """Tracing works with acall."""

    async def scenario():
        with trace() as t:
            await (fetch >> double).acall(1)
        return t

    t = asyncio.run(scenario())
    assert [span.name for span in t.spans] == ["Chain", "fetch", "double"]


def test_no_trace_by_default():
    """Without trace() nothing is recorded."""
    with trace() as t:
        pass
    double(1)
    assert len(t) == 0
