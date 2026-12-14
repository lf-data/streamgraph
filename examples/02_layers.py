"""Layers: run several nodes on the same input in parallel.

Covers lists and dicts of nodes, ``[a, b] >> c``, ``a >> [b, c]``,
``Layer(on_error=...)`` and what the next node receives.

Run it with ``uv run python examples/02_layers.py``.
"""

from streamgraph import Layer, node


@node()
def square(x: int) -> int:
    """Square a number."""
    return x * x


@node()
def double(x: int) -> int:
    """Double a number."""
    return x * 2


@node()
def negate(x: int) -> int:
    """Negate a number."""
    return -x


@node()
def total(a: int, b: int) -> int:
    """Add two numbers."""
    return a + b


@node()
def report(square: int, double: int) -> str:
    """Describe two results received by name."""
    return f"square={square} double={double}"


@node()
def broken(x: int) -> int:
    """Fail every time."""
    raise RuntimeError("down")


if __name__ == "__main__":
    # A list in a chain is a layer: results come back as a list, which
    # the next node receives as positional arguments.
    print("list layer:", (negate >> [square, double] >> total)(3))

    # A dict layer returns a dict, spread by keyword into the next node.
    named = Layer({"square": square, "double": double})
    print("dict layer:", (negate >> named >> report)(3))

    # The layer can also come first and be called directly.
    print("direct:", named(5))
    print("tuple form:", ((square, double) >> total)(3))

    # on_error="collect": a failing member returns its exception instead
    # of aborting the others.
    tolerant = Layer({"ok": square, "bad": broken}, on_error="collect")
    print("collect:", tolerant(4))
    try:
        Layer({"ok": square, "bad": broken})(4)
    except RuntimeError as exc:
        print("raise:", exc)
