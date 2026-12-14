"""LLM nodes that call your nodes and chains as tools.

Run it with ``uv run python examples/11_llm_tools.py``.
"""

import asyncio

from _env import require_key

from streamgraph import Toolkit, node
from streamgraph.llm import llm_node

MODEL = require_key()

STOCK = {"apple": 12, "pear": 0, "plum": 40}


@node()
def stock_level(item: str) -> int:
    """Return how many units of an item are in stock."""
    if item.lower() not in STOCK:
        raise KeyError(f"unknown item {item!r}; known: {', '.join(STOCK)}")
    return STOCK[item.lower()]


@node()
def add(a: int, b: int) -> int:
    """Add two numbers."""
    return a + b


@node()
def double(x: int) -> int:
    """Double a number."""
    return x * 2


# A chain is a tool once it has a name.
add_then_double = (add >> double) | "add_then_double"

assistant = llm_node(
    "Answer using the tools: {question}",
    MODEL,
    name="assistant",
    tools=[stock_level, add_then_double],
    max_steps=8,
)

if __name__ == "__main__":
    print(assistant("How many apples and plums do we have, in total?"))
    print(assistant("Add 3 and 4 and double it."))

    # A tool error goes back to the model, which can recover from it.
    print(
        assistant("How many kiwis are in stock? Say if the item is unknown.")
    )

    # A Toolkit works too, and so does async (tools run concurrently).
    kit = Toolkit([stock_level, add])
    ask = llm_node("{question}", MODEL, tools=kit)
    print(asyncio.run(ask.acall("Stock of pear and of plum?")))
