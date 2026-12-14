"""Talk to the MCP server of 08_mcp_server.py like an AI client would.

Lists the tools, calls one, then builds, saves, uses and deletes a
pipeline, and shows what errors look like.

Run it with ``uv run python examples/09_mcp_client.py``.
"""

import importlib.util
import json
from pathlib import Path

import anyio
from mcp import Client


def load_server():
    """Import 08_mcp_server.py (its name is not a valid module name)."""
    path = Path(__file__).with_name("08_mcp_server.py")
    spec = importlib.util.spec_from_file_location("mcp_server_example", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.make_server()


def show(title, result):
    """Print a tool result."""
    text = result.content[0].text
    print(f"{title}{' [error]' if result.is_error else ''}: {text}")


async def main() -> None:
    """Run the scenario."""
    async with Client(load_server()) as client:
        tools = (await client.list_tools()).tools
        print("tools:", [tool.name for tool in tools])

        text = "the cat and the dog and the bird"
        show("tokenize", await client.call_tool("tokenize", {"text": text}))

        pipeline = {
            "sequence": [
                "tokenize",
                {"parallel": {"counts": "count_words", "top": "longest"}},
            ]
        }
        show(
            "run_pipeline",
            await client.call_tool(
                "run_pipeline",
                {"pipeline": pipeline, "arguments": {"text": text}},
            ),
        )

        show(
            "create_pipeline",
            await client.call_tool(
                "create_pipeline",
                {
                    "name": "word_report",
                    "description": "Count words and find the longest one.",
                    "pipeline": pipeline,
                },
            ),
        )
        show(
            "word_report",
            await client.call_tool("word_report", {"text": text}),
        )
        print(
            "schema:",
            json.dumps(
                next(
                    t.input_schema
                    for t in (await client.list_tools()).tools
                    if t.name == "word_report"
                )
            ),
        )
        show(
            "delete_pipeline",
            await client.call_tool("delete_pipeline", {"name": "word_report"}),
        )

        # Errors are results the model can read, not crashes.
        show(
            "bad name",
            await client.call_tool("run_pipeline", {"pipeline": "x"}),
        )
        show("bad args", await client.call_tool("tokenize", {}))


if __name__ == "__main__":
    anyio.run(main)
