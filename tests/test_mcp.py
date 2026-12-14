"""Tests for the MCP server (skipped without the mcp SDK)."""

import pytest

pytest.importorskip("mcp")
anyio = pytest.importorskip("anyio")

from mcp import Client  # noqa: E402

from streamgraph import node  # noqa: E402
from streamgraph.mcp_server import build_server  # noqa: E402


@node()
def add(a: int, b: int = 1) -> dict:
    """Add two integers.

    Args:
        a: The first number.
        b: The second number.
    """
    return {"sum": a + b}


@node()
def fail(x: int):
    """Raise an error every time."""
    raise RuntimeError("nope")


@node()
def double(sum):  # noqa: A002 - receives the dict key from `add`
    """Double the sum."""
    return sum * 2


def _run(coro_fn):
    return anyio.run(coro_fn)


def test_list_and_call_tools():
    """Tools are listed with their schema and can be called."""
    server = build_server([add, add >> double | "add_double", fail])

    async def scenario():
        async with Client(server) as client:
            listed = await client.list_tools()
            names = {tool.name: tool for tool in listed.tools}
            assert set(names) == {"add", "add_double", "fail"}
            schema = names["add"].input_schema
            assert schema["required"] == ["a"]
            assert schema["properties"]["a"]["type"] == "integer"

            result = await client.call_tool("add", {"a": 2, "b": 3})
            assert not result.is_error
            assert result.structured_content == {"sum": 5}

            result = await client.call_tool("add_double", {"a": 2})
            assert not result.is_error
            assert result.content[0].text == "6"

            result = await client.call_tool("fail", {"x": 1})
            assert result.is_error
            assert "Node 'fail' failed: RuntimeError: nope" in (
                result.content[0].text
            )

            result = await client.call_tool("add", {"b": 3})
            assert result.is_error
            assert "missing required: a" in result.content[0].text

    _run(scenario)


def test_async_tool_over_mcp():
    """Async nodes are awaited by the server."""

    @node()
    async def slow_echo(text: str) -> str:
        """Echo after a pause."""
        await anyio.sleep(0.01)
        return text

    server = build_server([slow_echo])

    async def scenario():
        async with Client(server) as client:
            result = await client.call_tool("slow_echo", {"text": "hi"})
            assert result.content[0].text == "hi"

    _run(scenario)
