"""Nodes and chains: the building blocks.

Covers ``@node``, ``>>`` and ``<<``, naming a chain, how a result becomes
the arguments of the next node, ``validate`` and the Mermaid diagram.

Run it with ``uv run python examples/01_basics.py``.
"""

from streamgraph import node


@node()
def clean(text: str) -> str:
    """Remove the spaces around a text."""
    return text.strip()


@node()
def words(text: str) -> list:
    """Split a text into words.

    A list result is spread into positional arguments, so the list of
    words is wrapped in another list to reach `count` as one argument.
    """
    return [text.split()]


@node()
def count(items: list) -> int:
    """Count the items."""
    return len(items)


@node()
def pair(a: int, b: int) -> tuple:
    """Return two numbers (a tuple is spread into positional arguments)."""
    return a, b


@node()
def add(a: int, b: int) -> int:
    """Add two numbers."""
    return a + b


@node()
def named(a: int, b: int) -> dict:
    """Return a dict (spread into keyword arguments)."""
    return {"a": a, "b": b}


if __name__ == "__main__":
    # A node is callable like the function it wraps.
    print("node:", clean("  hello  "))

    # ">>" builds a chain: each result is the input of the next node.
    pipeline = clean >> words >> count
    print("chain:", pipeline("  one two three  "))

    # "<<" is the same chain written from right to left.
    print("reversed:", (count << words << clean)("  a b  "))

    # A name makes a chain usable as a tool (see 07_tools_and_schemas.py).
    named_chain = (clean >> words) | "split_text"
    print("name:", named_chain.name)

    # Results become arguments: tuples positional, dicts by keyword.
    print("tuple:", (pair >> add)(1, 2))
    print("dict:", (named >> add)(3, 4))

    # Chains can be indexed, read and chained together.
    print("first node:", pipeline[0].name)
    print("chain of chains:", ((clean >> words) >> count)(" x y "))

    # validate() finds nodes that cannot receive what the previous returns.
    print("problems:", (count >> add).validate())

    # The pipeline as a Mermaid diagram.
    print(pipeline.show())
