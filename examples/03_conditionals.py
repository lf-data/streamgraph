"""Branches and loops: ``ifnode`` and ``loopnode``.

Run it with ``uv run python examples/03_conditionals.py``.
"""

from streamgraph import ifnode, loopnode, node


@node()
def double(x: int) -> int:
    """Double a number."""
    return x * 2


@node()
def add_one(x: int) -> int:
    """Add one."""
    return x + 1


@node()
def label(x: int) -> str:
    """Name a number."""
    return f"number {x}"


# The function decides; the chosen branch receives the same input.
@ifnode(true_node=double, false_node=add_one)
def is_small(x: int) -> bool:
    """Say if x is below 10."""
    return x < 10


# The body runs on its own previous result until the function says stop.
@loopnode(loop_node=double, max_iterations=20)
def is_big(x: int) -> bool:
    """Stop when x is above 100."""
    return x > 100


# Branches can be chains, and a branch can be another conditional.
@ifnode(
    true_node=(double >> double) | "quadruple",
    false_node=is_small,
)
def is_even(x: int) -> bool:
    """Say if x is even."""
    return x % 2 == 0


if __name__ == "__main__":
    print("if:", is_small(3), is_small(30))
    print("loop:", is_big(3))
    print("nested if:", is_even(2), is_even(3), is_even(31))
    print("in a chain:", (add_one >> is_big >> label)(1))

    try:
        loopnode(add_one, max_iterations=3)(lambda x: False)(0)
    except RuntimeError as exc:
        print("limit:", exc)
