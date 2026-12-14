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
        The model can also build its own pipelines from the tools.
    serve(*tools, name, transport, ...): Build the server and run it, over
        stdio or HTTP (see `streamgraph.mcp_http`).
"""

import json
import logging
import re
from typing import Any, Dict, List, Optional, Sequence, Set, Union

from .components import Base
from .compose import PIPELINE_SCHEMA, PIPELINE_SYNTAX, build_pipeline
from .schema import Tool, Toolkit, ToolInputError, describe_error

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

logger = logging.getLogger(__name__)
_VALID_NAME = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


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


_NAME_SCHEMA = {
    "type": "string",
    "description": "Letters, digits, underscores and dashes only.",
}


def _compose_tools() -> List["types.Tool"]:
    """Describe the tools that let the model build its own pipelines."""
    pipeline = dict(PIPELINE_SCHEMA)
    return [
        types.Tool(
            name="run_pipeline",
            description=(
                "Assemble a pipeline from the other tools of this server "
                "and run it once. " + PIPELINE_SYNTAX
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "pipeline": pipeline,
                    "arguments": {
                        "type": "object",
                        "description": (
                            "Arguments of the first step of the pipeline."
                        ),
                    },
                },
                "required": ["pipeline"],
                "additionalProperties": False,
            },
        ),
        types.Tool(
            name="create_pipeline",
            description=(
                "Assemble a pipeline from the other tools of this server "
                "and save it as a new tool that can be called by name "
                "(until the server stops). " + PIPELINE_SYNTAX
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "name": _NAME_SCHEMA,
                    "description": {
                        "type": "string",
                        "description": "What the new tool does.",
                    },
                    "pipeline": pipeline,
                },
                "required": ["name", "pipeline"],
                "additionalProperties": False,
            },
        ),
        types.Tool(
            name="delete_pipeline",
            description="Delete a tool made with create_pipeline.",
            input_schema={
                "type": "object",
                "properties": {"name": _NAME_SCHEMA},
                "required": ["name"],
                "additionalProperties": False,
            },
        ),
    ]


_COMPOSE_NAMES = ("run_pipeline", "create_pipeline", "delete_pipeline")

_COMPOSE_INSTRUCTIONS = (
    "You can combine the tools of this server into new pipelines with "
    "run_pipeline (run once) and create_pipeline (save as a new tool). "
    + PIPELINE_SYNTAX
)


class _Composer:
    """Runs and stores the pipelines a model builds from the tools."""

    def __init__(self, kit: Toolkit) -> None:
        self.kit = kit
        self.created: Set[str] = set()

    async def run(self, arguments: Dict[str, Any]) -> Any:
        spec = _required(arguments, "pipeline")
        pipeline = build_pipeline(spec, self.kit)
        tool = Tool(pipeline, name=getattr(pipeline, "name", None) or "run")
        return await tool.acall(arguments.get("arguments"))

    def create(self, arguments: Dict[str, Any]) -> str:
        name = _required(arguments, "name")
        if not isinstance(name, str) or not _VALID_NAME.match(name):
            raise ToolInputError(
                "'name' must be 1-64 letters, digits, underscores or dashes"
            )
        if name in self.kit or name in _COMPOSE_NAMES:
            raise ToolInputError(
                f"A tool called {name!r} already exists; pick another name"
            )
        pipeline = build_pipeline(_required(arguments, "pipeline"), self.kit)
        description = arguments.get("description")
        self.kit.add(Tool(pipeline, name=name, description=description))
        self.created.add(name)
        return f"Created tool {name!r}: {self.kit[name].description}"

    def delete(self, arguments: Dict[str, Any]) -> str:
        name = _required(arguments, "name")
        if name not in self.created:
            raise ToolInputError(
                f"{name!r} was not created with create_pipeline; created: "
                + (", ".join(sorted(self.created)) or "none")
            )
        self.kit.remove(name)
        self.created.discard(name)
        return f"Deleted tool {name!r}"


def _required(arguments: Dict[str, Any], key: str) -> Any:
    """Return a required argument or raise a message the model can use."""
    if key not in arguments:
        raise ToolInputError(f"missing required: {key}")
    return arguments[key]


def build_server(
    tools: Union[Toolkit, Sequence[Union[Base, Tool]]],
    name: str = "streamgraph",
    instructions: Optional[str] = None,
    version: str = "",
    compose: bool = True,
) -> "Server":
    """Build an MCP server whose tools run StreamGraph chains.

    Calls use the async path (`acall`): async nodes are awaited and
    sync nodes run in worker threads, so slow chains never block the
    server and several calls can run at once. Errors are returned to the
    client as tool errors (``isError``) naming the node that failed, so
    the model can fix its arguments or try something else instead of the
    session breaking.

    With ``compose=True`` the server also offers ``run_pipeline``,
    ``create_pipeline`` and ``delete_pipeline``: the model assembles new
    pipelines from your tools with sequences, parallel steps, conditions
    and loops (see `streamgraph.compose`), and can save them as tools.

    Args:
        tools (Union[Toolkit, Sequence[Union[Base, Tool]]]): Nodes,
            chains, `Tool` objects or a `Toolkit`.
        name (str): The server name shown to clients.
        instructions (Optional[str]): Optional guidance for the model on
            how to use the tools.
        version (str): The server version shown to clients.
        compose (bool): Let the model build its own pipelines.

    Returns:
        mcp.server.Server: The server; run it with any MCP transport.
    """
    kit = Toolkit(list(_as_toolkit(tools)))
    composer = _Composer(kit) if compose else None
    if composer is not None:
        clash = [tool.name for tool in kit if tool.name in _COMPOSE_NAMES]
        if clash:
            raise ValueError(
                f"Tool names reserved for composition: {', '.join(clash)}"
            )
        instructions = "\n\n".join(
            part for part in (instructions, _COMPOSE_INSTRUCTIONS) if part
        )

    async def list_tools(ctx, params) -> "types.ListToolsResult":
        listed = [types.Tool(**tool.definition("mcp")) for tool in kit]
        if composer is not None:
            listed += _compose_tools()
        return types.ListToolsResult(tools=listed)

    async def call_tool(ctx, params) -> "types.CallToolResult":
        try:
            if composer is not None and params.name in _COMPOSE_NAMES:
                result = await _call_compose(composer, ctx, params)
            else:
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


async def _call_compose(composer: _Composer, ctx: Any, params: Any) -> Any:
    """Run one of the composition tools."""
    arguments = dict(params.arguments or {})
    if params.name == "run_pipeline":
        return await composer.run(arguments)
    if params.name == "create_pipeline":
        result = composer.create(arguments)
    else:
        result = composer.delete(arguments)
    try:  # tell clients that cache the tool list to refresh it
        await ctx.connection.send_tool_list_changed()
    except Exception:  # noqa: BLE001 - not every transport can notify
        logger.debug("Could not send tools/list_changed", exc_info=True)
    return result


def serve(
    *tools: Union[Base, Tool, Toolkit],
    name: str = "streamgraph",
    instructions: Optional[str] = None,
    transport: str = "stdio",
    compose: bool = True,
    **http_options: Any,
) -> None:
    """Run an MCP server exposing the given nodes and chains.

    With the default ``stdio`` transport the process speaks MCP on its
    standard input and output, which is what Claude Desktop, Claude Code
    and most MCP clients launch. Keep ``print`` out of your nodes when
    using stdio: standard output belongs to the protocol (logging goes to
    standard error and is safe).

    With ``transport="http"`` it serves Streamable HTTP, secure by
    default: it listens on ``127.0.0.1`` only, and a network address
    needs a bearer token, ``allowed_hosts`` and TLS. See
    `streamgraph.mcp_http.serve_http` for the options.

    Args:
        *tools (Union[Base, Tool, Toolkit]): What to expose.
        name (str): The server name shown to clients.
        instructions (Optional[str]): Optional guidance for the model.
        transport (str): ``"stdio"`` or ``"http"``.
        compose (bool): Let the model build its own pipelines from the
            tools (see `build_server`).
        **http_options (Any): For ``transport="http"``: ``host``,
            ``port``, ``path``, ``auth_token``, ``token_verifier``,
            ``allowed_hosts``, ``allowed_origins``, ``ssl_certfile``,
            ``ssl_keyfile``, ``behind_tls_proxy``,
            ``allow_unauthenticated``.

    Raises:
        ValueError: If the transport is unknown, if HTTP options are used
            with stdio, or if an HTTP configuration is insecure.
    """
    if transport == "http":
        from .mcp_http import serve_http

        serve_http(
            *tools,
            name=name,
            instructions=instructions,
            compose=compose,
            **http_options,
        )
        return
    if transport != "stdio":
        raise ValueError("transport must be 'stdio' or 'http'")
    if http_options:
        raise ValueError(
            "These options are only for transport='http': "
            + ", ".join(http_options)
        )
    if len(tools) == 1 and isinstance(tools[0], Toolkit):
        kit = tools[0]
    else:
        kit = Toolkit([t for t in tools if not isinstance(t, Toolkit)])
    server = build_server(
        kit, name=name, instructions=instructions, compose=compose
    )

    async def main() -> None:
        from mcp.server.stdio import stdio_server

        async with stdio_server() as (read_stream, write_stream):
            await server.run(
                read_stream,
                write_stream,
                server.create_initialization_options(),
            )

    anyio.run(main)
