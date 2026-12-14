"""Tools and structured output together.

The model calls your nodes as many times as needed and then answers with
data that matches the schema.

Run it with ``uv run python examples/13_llm_tools_and_structured.py``.
"""

import asyncio
import dataclasses
from typing import List

from _env import require_key

from streamgraph import Layer, node
from streamgraph.llm import llm_node

MODEL = require_key()

PRICES = {"coffee": 1.2, "croissant": 1.8, "juice": 3.0}


@node()
def price(item: str) -> float:
    """Return the unit price of a menu item."""
    return PRICES[item.lower()]


@node()
def multiply(a: float, b: float) -> float:
    """Multiply two numbers."""
    return round(a * b, 2)


@dataclasses.dataclass
class Line:
    """One line of the order."""

    item: str
    quantity: int
    amount: float


@dataclasses.dataclass
class Order:
    """A priced order."""

    lines: List[Line]
    total: float


price_order = llm_node(
    "Price this order, using the tools for every number: {order}",
    MODEL,
    name="price_order",
    tools=[price, multiply],
    output_schema=Order,
    system="Never compute prices yourself.",
)

if __name__ == "__main__":
    order = "2 coffees and 3 croissants"
    print(price_order(order))
    print(asyncio.run(price_order.acall("1 juice")))

    # Several agents at the same time in a layer.
    both = Layer({"first": price_order, "second": price_order})
    print(both("1 coffee"))
