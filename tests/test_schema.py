"""Tests for tool schemas, the Toolkit and result conversion."""

import dataclasses
import enum
from typing import Dict, List, Literal, Optional, Tuple

import pytest

from streamgraph import Layer, Tool, Toolkit, ToolInputError, node
from streamgraph.schema import input_schema, to_jsonable


class Color(enum.Enum):
    RED = "red"
    BLUE = "blue"


@dataclasses.dataclass
class Point:
    x: float
    y: float = 0.0


@node()
def search(
    query: str,
    limit: int = 5,
    lang: Literal["it", "en"] = "it",
    tags: Optional[List[str]] = None,
):
    """Search documents.

    Args:
        query (str): Text to search for.
        limit (int): Maximum number of results,
            between 1 and 50.
        lang: Language code.
    """
    return {"query": query, "limit": limit, "lang": lang, "tags": tags}


@node()
def shout(text: str) -> str:
    """Upper-case a text.

    :param text: The text to transform.
    """
    return text.upper()


@node()
def count(query, limit, lang, tags):
    """Count fields."""
    return 4


@node()
def total(*values: int) -> int:
    """Add all values."""
    return sum(values)


def test_function_schema():
    """Types, defaults, required and docstrings become JSON Schema."""
    schema = input_schema(search)
    props = schema["properties"]
    assert schema["required"] == ["query"]
    assert schema["additionalProperties"] is False
    assert props["query"] == {
        "type": "string",
        "description": "Text to search for.",
    }
    assert props["limit"]["type"] == "integer"
    assert props["limit"]["default"] == 5
    assert props["limit"]["description"] == (
        "Maximum number of results, between 1 and 50."
    )
    assert props["lang"]["enum"] == ["it", "en"]
    assert props["tags"]["anyOf"][0] == {
        "type": "array",
        "items": {"type": "string"},
    }


def test_rest_docstring():
    """Read reST ':param' descriptions."""
    props = input_schema(shout)["properties"]
    assert props["text"]["description"] == "The text to transform."


def test_complex_types():
    """Enums, dataclasses, tuples and dicts are supported."""

    @node()
    def f(
        c: Color,
        p: Point,
        pair: Tuple[int, str],
        mapping: Dict[str, float],
    ):
        return None

    props = input_schema(f)["properties"]
    assert props["c"] == {"enum": ["red", "blue"]}
    assert props["p"]["required"] == ["x"]
    assert props["pair"]["prefixItems"] == [
        {"type": "integer"},
        {"type": "string"},
    ]
    assert props["mapping"]["additionalProperties"] == {"type": "number"}


def test_chain_schema_uses_first_node():
    """A chain's input is its first node's input."""
    assert input_schema(search >> count) == input_schema(search)


def test_layer_schema_merges_members():
    """A layer's input merges all members' properties."""
    schema = input_schema(Layer([search, shout]))
    assert set(schema["properties"]) == {
        "query",
        "limit",
        "lang",
        "tags",
        "text",
    }
    assert schema["required"] == ["query", "text"]


def test_tool_formats():
    """Definitions follow MCP, Anthropic and OpenAI formats."""
    tool = Tool(search >> count, name="search docs!")
    assert tool.name == "search_docs"
    assert tool.description.startswith("Search documents.")
    assert "Pipeline: search -> count" in tool.description
    assert set(tool.definition("mcp")) == {
        "name",
        "description",
        "inputSchema",
    }
    assert "input_schema" in tool.definition("anthropic")
    openai = tool.definition("openai")
    assert openai["type"] == "function"
    assert openai["function"]["parameters"] == tool.input_schema
    with pytest.raises(ValueError):
        tool.definition("other")


def test_chain_needs_a_name():
    """Chains with the default name must be named."""
    with pytest.raises(ValueError):
        Tool(search >> count)
    assert Tool((search >> count) | "lookup").name == "lookup"


def test_tool_call_and_validation():
    """Arguments are validated and results made JSON-safe."""
    tool = Tool(search)
    assert tool.call({"query": "x"}) == {
        "query": "x",
        "limit": 5,
        "lang": "it",
        "tags": None,
    }
    with pytest.raises(ToolInputError, match="missing required: query"):
        tool.call({})
    with pytest.raises(ToolInputError, match="unknown: foo"):
        tool.call({"query": "x", "foo": 1})


def test_var_positional_tool():
    """`*args` is exposed as an array argument."""
    tool = Tool(total)
    assert tool.input_schema["properties"]["values"] == {
        "type": "array",
        "items": {"type": "integer"},
    }
    assert tool.call({"values": [1, 2, 3]}) == 6


def test_toolkit():
    """A toolkit lists and calls tools by name."""
    kit = Toolkit([search, shout, (search >> count) | "count_fields"])
    assert len(kit) == 3
    assert [d["name"] for d in kit.definitions("anthropic")] == [
        "search",
        "shout",
        "count_fields",
    ]
    assert kit.call("shout", {"text": "hi"}) == "HI"
    assert kit.call_safe("nope")["ok"] is False
    with pytest.raises(ValueError):
        kit.add(shout)


def test_call_safe_reports_failing_node():
    """Errors name the innermost node that failed."""

    @node()
    def broken(x: int):
        """Fail."""
        raise KeyError("missing")

    kit = Toolkit([(shout >> broken) | "pipeline"])
    result = kit.call_safe("pipeline", {"text": "a"})
    assert result == {
        "ok": False,
        "error": "Node 'broken' failed: KeyError: 'missing'",
    }


def test_base_shortcuts():
    """Nodes and chains have as_tool and tool_definition helpers."""
    assert search.as_tool().name == "search"
    assert shout.tool_definition("anthropic")["name"] == "shout"


def test_to_jsonable():
    """Results are converted to JSON-compatible data."""
    assert to_jsonable(
        {"p": Point(1, 2), "c": Color.RED, "t": (1, {2}), 3: b"x"}
    ) == {"p": {"x": 1, "y": 2}, "c": "red", "t": [1, [2]], "3": "x"}
