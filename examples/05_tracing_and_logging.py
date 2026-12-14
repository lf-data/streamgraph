"""Tracing, run ids and logs.

Run it with ``uv run python examples/05_tracing_and_logging.py``.
"""

import json

from streamgraph import (
    Layer,
    current_run_id,
    enable_logging,
    ifnode,
    node,
    trace,
)


@node()
def load(n: int) -> list:
    """Build numbers."""
    return [list(range(n))]


@node()
def total(numbers: list) -> int:
    """Add them up."""
    return sum(numbers)


@node()
def biggest(numbers: list) -> int:
    """Find the largest."""
    return max(numbers)


@node()
def whoami(x: int) -> str:
    """Return the id of the running execution."""
    return current_run_id() or "none"


@ifnode(true_node=whoami, false_node=whoami)
def always(x: int) -> bool:
    """Return whether the condition is always true."""
    return True


if __name__ == "__main__":
    pipeline = load >> Layer({"total": total, "biggest": biggest})

    with trace(capture_io=True) as t:
        pipeline(5)
    print(t.summary())  # indented tree with durations
    print(json.dumps(t.to_dict(), indent=2)[:400], "...")

    # Errors are recorded too.
    with trace() as failing:
        try:
            (load >> node(lambda numbers: 1 / 0))(3)
        except ZeroDivisionError:
            pass
    print(failing.summary())

    # One id per execution; logs carry it as "trace_id".
    print("outside:", current_run_id())
    print("inside:", always(1))

    enable_logging()  # colored JSON on stderr
    pipeline(3)
