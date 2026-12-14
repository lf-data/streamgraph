"""Expose StreamGraph chains as tools of an MCP server.

Requires the optional dependency: ``pip install "streamgraph-python[mcp]"``
(the official ``mcp`` SDK, version 2 or later, Python 3.10+).

Example:
    >>> from streamgraph import node
    >>> from streamgraph.mcp_server import serve
    >>> @node()
    ... def add(a: int, b: int) -> int:
    ...     '''Add two integers.'''
    ...     return a + b
    >>> serve(add)  # stdio server for Claude Desktop, Claude Code, ...

Functions:
    build_server(tools, name, ...): Build an ``mcp`` low-level `Server`.
    serve(*tools, name, transport, ...): Build the server and run it.
"""

import json
from typing import Any, Optional, Sequence, Union

from .components import Base
from .schema import Tool, Toolkit, describe_error

try:
    import anyio
    import mcp_types as types
    from mcp.server import Server
except ImportError as exc:  # pragma: no cover - depends on the install
    raise ImportError(
        "streamgraph.mcp_server needs the MCP SDK: "
        'pip install "streamgraph-python[mcp]"'
    ) from exc

__all__ = ["build_server", "serve"]


def _as_toolkit(tools: Union[Toolkit, Sequence[Union[Base, Tool]]]) -> Toolkit:
    """Accept a Toolkit or a sequence of nodes, chains and tools."""
    if isinstance(tools, Toolkit):
        return tools
    return Toolkit(list(tools))


def _result_content(result: Any) -> "types.CallToolResult":
    """Build the MCP result for a successful call."""
    if isinstance(result, str):
        text = result
    else:
        text = json.dumps(result, ensure_ascii=False, default=str)
    structured = result if isinstance(result, dict) else None
    return types.CallToolResult(
        content=[types.TextContent(text=text)],
        structured_content=structured,
    )


def build_server(
    tools: Union[Toolkit, Sequence[Union[Base, Tool]]],
    name: str = "streamgraph",
    instructions: Optional[str] = None,
    version: str = "",
) -> "Server":
    """Build an MCP server whose tools run StreamGraph chains.

    Calls use the async path (`acall`): async nodes are awaited and
    sync nodes run in worker threads, so slow chains never block the
    server and several calls can run at once. Errors are returned to the
    client as tool errors (``isError``) naming the node that failed, so
    the model can fix its arguments or try something else instead of the
    session breaking.

    Args:
        tools (Union[Toolkit, Sequence[Union[Base, Tool]]]): Nodes,
            chains, `Tool` objects or a `Toolkit`.
        name (str): The server name shown to clients.
        instructions (Optional[str]): Optional guidance for the model on
            how to use the tools.
        version (str): The server version shown to clients.

    Returns:
        mcp.server.Server: The server; run it with any MCP transport.
    """
    kit = _as_toolkit(tools)

    async def list_tools(ctx, params) -> "types.ListToolsResult":
        return types.ListToolsResult(
            tools=[types.Tool(**tool.definition("mcp")) for tool in kit]
        )

    async def call_tool(ctx, params) -> "types.CallToolResult":
        try:
            result = await kit.acall(params.name, params.arguments)
        except Exception as exc:  # noqa: BLE001 - reported to the model
            return types.CallToolResult(
                content=[types.TextContent(text=describe_error(exc))],
                is_error=True,
            )
        return _result_content(result)

    return Server(
        name,
        version=version,
        instructions=instructions,
        on_list_tools=list_tools,
        on_call_tool=call_tool,
    )


def serve(
    *tools: Union[Base, Tool, Toolkit],
    name: str = "streamgraph",
    instructions: Optional[str] = None,
    transport: str = "stdio",
) -> None:
    """Run an MCP server exposing the given nodes and chains.

    With the default ``stdio`` transport the process speaks MCP on its
    standard input and output, which is what Claude Desktop, Claude Code
    and most MCP clients launch. Keep ``print`` out of your nodes when
    using stdio: standard output belongs to the protocol (logging goes to
    standard error and is safe).

    Args:
        *tools (Union[Base, Tool, Toolkit]): What to expose.
        name (str): The server name shown to clients.
        instructions (Optional[str]): Optional guidance for the model.
        transport (str): Only ``"stdio"`` is supported here; for HTTP,
            use `build_server` with the ``mcp`` SDK's HTTP app.
    """
    if transport != "stdio":
        raise ValueError(
            "serve() supports transport='stdio'; for HTTP use "
            "build_server(...).streamable_http_app()"
        )
    if len(tools) == 1 and isinstance(tools[0], Toolkit):
        kit = tools[0]
    else:
        kit = Toolkit([t for t in tools if not isinstance(t, Toolkit)])
    server = build_server(kit, name=name, instructions=instructions)

    async def main() -> None:
        from mcp.server.stdio import stdio_server

        async with stdio_server() as (read_stream, write_stream):
            await server.run(
                read_stream,
                write_stream,
                server.create_initialization_options(),
            )

    anyio.run(main)
