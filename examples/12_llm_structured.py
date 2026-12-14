"""LLM nodes that return structured data.

``output_schema`` accepts a dataclass, a TypedDict, a pydantic model or a
JSON Schema dict; the result is always a plain dict.

Run it with ``uv run python examples/12_llm_structured.py``.
"""

import dataclasses
from typing import List

from _env import require_key
from typing_extensions import TypedDict  # pydantic needs it before Python 3.12

from streamgraph import node
from streamgraph.llm import llm_node

MODEL = require_key()

TEXT = "Ada Lovelace (36) and Alan Turing (41) worked on early computers."


@dataclasses.dataclass
class Person:
    """A person."""

    name: str
    age: int


@dataclasses.dataclass
class People:
    """A list of people."""

    people: List[Person]


class Place(TypedDict):
    """A place."""

    city: str
    country: str


JSON_SCHEMA = {
    "type": "object",
    "properties": {"sentiment": {"enum": ["positive", "negative"]}},
    "required": ["sentiment"],
}


@node()
def oldest(people: list) -> str:
    """Return the name of the oldest person."""
    return max(people, key=lambda p: p["age"])["name"]


if __name__ == "__main__":
    extract = llm_node(
        "Extract the people from: {text}",
        MODEL,
        output_schema=People,
    )
    print("dataclass:", extract(TEXT))

    place = llm_node(
        "Where is the Colosseum? Reply with the city and country.",
        MODEL,
        output_schema=Place,
    )
    print("typeddict:", place())

    sentiment = llm_node(
        "Sentiment of: {text}",
        MODEL,
        output_schema=JSON_SCHEMA,
    )
    print("json schema:", sentiment("I love this library!"))

    # Structured output feeds the next node as keyword arguments.
    print("chain:", (extract >> oldest)(TEXT))
