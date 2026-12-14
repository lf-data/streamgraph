"""Live test: a real model builds a pipeline through the MCP server."""

import pytest

pytest.importorskip("mcp")
anyio = pytest.importorskip("anyio")

from mcp import Client  # noqa: E402

from streamgraph import node  # noqa: E402
from streamgraph.llm import llm_node  # noqa: E402
from streamgraph.mcp_server import build_server  # noqa: E402


@node()
def add_one(x: int) -> int:
    """Add one to a number."""
    return x + 1


@node()
def double(x: int) -> int:
    """Double a number."""
    return x * 2


def test_model_uses_run_pipeline(model):
    """The model combines two tools with run_pipeline."""
    server = build_server([add_one, double])

    async def scenario():
        async with Client(server) as client:
            tools = (await client.list_tools()).tools
            names = {tool.name for tool in tools}
            assert "run_pipeline" in names

            async def run_pipeline(pipeline: dict, arguments: dict) -> str:
                """Build a pipeline from the server tools and run it."""
                result = await client.call_tool(
                    "run_pipeline",
                    {"pipeline": pipeline, "arguments": arguments},
                )
                return result.content[0].text

            ask = llm_node(
                "Compute add_one then double of {x}, in a single call "
                "of run_pipeline. Pipeline syntax: {syntax}",
                model,
                tools=[node()(run_pipeline)],
            )
            syntax = next(
                t.description for t in tools if t.name == "run_pipeline"
            )
            answer = await ask.acall("4", syntax)
            assert "10" in answer

    anyio.run(scenario)
