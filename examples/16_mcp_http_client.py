"""Call the HTTP server of 15_mcp_http_server.py with a bearer token.

Run the server first, then:

    STREAMGRAPH_MCP_TOKEN=<token> \
        uv run python examples/16_mcp_http_client.py \
        [http://127.0.0.1:8000/mcp]

Without the token (or with a wrong one) the server answers ``401``.
"""

import os
import sys
from pathlib import Path

import anyio
import httpx2
from dotenv import load_dotenv
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000/mcp"


async def main() -> None:
    """List the tools and call one."""
    token = os.environ.get("STREAMGRAPH_MCP_TOKEN", "")
    http = httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"})
    async with Client(streamable_http_client(URL, http_client=http)) as client:
        tools = (await client.list_tools()).tools
        print("tools:", [tool.name for tool in tools])
        result = await client.call_tool("add", {"a": 2, "b": 3})
        print("add:", result.content[0].text)


if __name__ == "__main__":
    anyio.run(main)
