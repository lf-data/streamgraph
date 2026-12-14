"""Turn nodes and chains into tools for any LLM API.

Covers ``input_schema``, ``Tool``, ``Toolkit``, the three definition
formats, validation, JSON-safe results and ``call_safe``.

Run it with ``uv run python examples/06_tools_and_schemas.py``.
"""

import dataclasses
import json
from enum import Enum
from typing import List, Literal, Optional

from streamgraph import Tool, Toolkit, ToolInputError, input_schema, node


class Unit(Enum):
    """Temperature unit."""

    CELSIUS = "c"
    FAHRENHEIT = "f"


@dataclasses.dataclass
class Reading:
    """A temperature reading."""

    city: str
    value: float


@node()
def convert(
    value: float,
    unit: Unit = Unit.CELSIUS,
    precision: Literal[0, 1, 2] = 1,
    notes: Optional[List[str]] = None,
) -> Reading:
    """Convert a temperature.

    Args:
        value: The temperature to convert.
        unit: The unit to convert to.
        precision: Decimal digits in the result.
        notes: Free text notes, ignored.
    """
    if unit is Unit.FAHRENHEIT:
        value = value * 9 / 5 + 32
    return Reading("somewhere", round(value, precision))


@node()
def describe(city: str, value: float) -> str:
    """Describe a reading."""
    return f"{value} degrees in {city}"


if __name__ == "__main__":
    print(json.dumps(input_schema(convert), indent=2))

    # A chain needs a name to be a tool.
    chain = (convert >> describe) | "convert_and_describe"
    tool = Tool(chain, description="Convert, then describe the reading.")
    for fmt in ("mcp", "anthropic", "openai"):
        print(fmt, "->", list(tool.definition(fmt)))

    kit = Toolkit([convert, chain])
    print("tools:", [t.name for t in kit])
    print("call:", kit.call("convert", {"value": 20, "unit": "f"}))

    # call_safe never raises: errors are data for the model.
    print(kit.call_safe("convert", {}))  # missing argument
    print(kit.call_safe("nope", {}))  # unknown tool
    print(kit.call_safe("convert", {"value": 1, "bogus": 2}))

    try:
        kit.call("convert", {})
    except ToolInputError as exc:
        print("raised:", exc)

    # Shortcut methods on any node or chain.
    print(convert.tool_definition("openai")["function"]["name"])
    print(chain.as_tool().name)

    # Use it with the Anthropic Messages API (not called here):
    #   client.messages.create(..., tools=kit.definitions("anthropic"))
    #   kit.call_safe(block.name, block.input)
