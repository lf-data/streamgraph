"""JSON Schema and tool definitions for nodes and chains.

This module turns any StreamGraph object (`Node`, `Chain`, `Layer`,
`IfNode`, `LoopNode`) into a *tool*: a name, a description and a JSON
Schema for its input, built from the type hints and the docstring of the
function that receives the input. The same definition can be exported
in the format expected by MCP, by the Claude (Anthropic) Messages API or
by OpenAI-compatible function calling, and called with the JSON
arguments a model produces.

Only the standard library is used.

Classes:
    Tool: A StreamGraph object exposed as a tool.
    Toolkit: A set of tools that can be listed and called by name.
    ToolInputError: Raised when the arguments do not match the schema.

Functions:
    input_schema(obj): The JSON Schema of the input of a node or chain.
    to_jsonable(value): Convert a result into JSON-compatible data.
"""

import collections.abc
import dataclasses
import enum
import inspect
import json
import re
import sys
import typing
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from .components import Base, Chain, Layer, Node

if sys.version_info >= (3, 10):
    from types import UnionType as _UnionType
else:  # pragma: no cover
    _UnionType = None

__all__ = [
    "Tool",
    "Toolkit",
    "ToolInputError",
    "input_schema",
    "to_jsonable",
]

_NAME_PATTERN = re.compile(r"[^a-zA-Z0-9_-]+")
_DEFAULT_NAMES = {"Chain", "Layer"}
_FORMATS = ("mcp", "anthropic", "openai")


class ToolInputError(ValueError):
    """The arguments given to a tool do not match its input schema."""


# --------------------------------------------------------------------------
# Docstrings
# --------------------------------------------------------------------------


def _parse_docstring(doc: str) -> Tuple[str, Dict[str, str]]:
    """Split a docstring into a summary and per-parameter descriptions.

    Google style (``Args:`` sections) and reST style (``:param x:``)
    parameter descriptions are recognised.

    Args:
        doc (str): The docstring, possibly empty.

    Returns:
        Tuple[str, Dict[str, str]]: The text before the first section
        and a mapping from parameter name to its description.
    """
    doc = inspect.cleandoc(doc or "")
    if not doc:
        return "", {}
    params: Dict[str, str] = {}
    summary_lines: List[str] = []
    in_args = False
    in_section = False
    current: Optional[str] = None
    args_indent: Optional[int] = None
    section = re.compile(r"^[A-Z][A-Za-z ]*:\s*$")
    for line in doc.splitlines():
        stripped = line.strip()
        rest = re.match(r"^:param\s+(?:[^:]*\s)?(\w+):\s*(.*)$", stripped)
        if rest:
            in_section = True
            current = rest.group(1)
            params[current] = rest.group(2).strip()
            continue
        if section.match(stripped):
            in_section = True
            in_args = stripped[:-1].strip() in {
                "Args",
                "Arguments",
                "Parameters",
                "Params",
            }
            current = None
            args_indent = None
            continue
        if not in_section:
            summary_lines.append(line)
            continue
        if in_args and stripped:
            indent = len(line) - len(line.lstrip())
            item = re.match(
                r"^\*{0,2}(\w+)\s*(\([^)]*\))?\s*:\s*(.*)$", stripped
            )
            if item and (args_indent is None or indent <= args_indent):
                args_indent = indent
                current = item.group(1)
                params[current] = item.group(3).strip()
                continue
            if current is not None:
                params[current] = (params[current] + " " + stripped).strip()
        elif current is not None and stripped and stripped[0] != ":":
            params[current] = (params[current] + " " + stripped).strip()
    summary = "\n".join(summary_lines).strip()
    return summary, params


# --------------------------------------------------------------------------
# Types -> JSON Schema
# --------------------------------------------------------------------------


def _type_schema(tp: Any) -> Dict[str, Any]:
    """Convert a Python type annotation into a JSON Schema fragment.

    Unknown types produce an empty schema (any value is accepted).

    Args:
        tp (Any): The annotation.

    Returns:
        Dict[str, Any]: The JSON Schema fragment.
    """
    if tp is inspect.Parameter.empty or tp is Any or tp is object:
        return {}
    if tp is None or tp is type(None):
        return {"type": "null"}
    if tp is bool:
        return {"type": "boolean"}
    if tp is int:
        return {"type": "integer"}
    if tp is float:
        return {"type": "number"}
    if tp is str:
        return {"type": "string"}
    if tp is bytes:
        return {"type": "string", "contentEncoding": "base64"}
    if inspect.isclass(tp) and issubclass(tp, enum.Enum):
        return {"enum": [member.value for member in tp]}
    if inspect.isclass(tp) and dataclasses.is_dataclass(tp):
        return _dataclass_schema(tp)
    if inspect.isclass(tp) and hasattr(tp, "model_json_schema"):
        return tp.model_json_schema()  # pydantic v2 models
    if inspect.isclass(tp) and _is_typed_dict(tp):
        return _typed_dict_schema(tp)

    origin = typing.get_origin(tp)
    args = typing.get_args(tp)
    if origin is typing.Annotated:
        schema = dict(_type_schema(args[0]))
        notes = [meta for meta in args[1:] if isinstance(meta, str)]
        if notes:
            schema["description"] = " ".join(notes)
        return schema
    if origin is Union or (_UnionType is not None and origin is _UnionType):
        options = [_type_schema(arg) for arg in args]
        if any(not option for option in options):
            return {}
        return {"anyOf": options}
    if origin is typing.Literal:
        return {"enum": list(args)}
    if tp in (list, set, frozenset) or origin in (
        list,
        set,
        frozenset,
        collections.abc.Sequence,
        collections.abc.MutableSequence,
        collections.abc.Iterable,
        collections.abc.Set,
    ):
        array: Dict[str, Any] = {"type": "array"}
        if args:
            array["items"] = _type_schema(args[0])
        if tp in (set, frozenset) or origin in (set, frozenset):
            array["uniqueItems"] = True
        return array
    if tp is tuple or origin is tuple:
        if len(args) == 2 and args[1] is Ellipsis:
            return {"type": "array", "items": _type_schema(args[0])}
        if args:
            return {
                "type": "array",
                "prefixItems": [_type_schema(arg) for arg in args],
                "minItems": len(args),
                "maxItems": len(args),
            }
        return {"type": "array"}
    if tp is dict or origin in (
        dict,
        collections.abc.Mapping,
        collections.abc.MutableMapping,
    ):
        schema = {"type": "object"}
        if len(args) == 2:
            schema["additionalProperties"] = _type_schema(args[1])
        return schema
    return {}


def _is_typed_dict(tp: Any) -> bool:
    """Return True for TypedDict classes."""
    return isinstance(tp, type) and hasattr(tp, "__required_keys__")


def _typed_dict_schema(tp: type) -> Dict[str, Any]:
    """Build an object schema from a TypedDict."""
    hints = _type_hints(tp)
    return {
        "type": "object",
        "properties": {key: _type_schema(hint) for key, hint in hints.items()},
        "required": sorted(getattr(tp, "__required_keys__", ())),
    }


def _dataclass_schema(tp: type) -> Dict[str, Any]:
    """Build an object schema from a dataclass."""
    hints = _type_hints(tp)
    properties = {}
    required = []
    for field in dataclasses.fields(tp):
        properties[field.name] = _type_schema(hints.get(field.name, Any))
        if (
            field.default is dataclasses.MISSING
            and field.default_factory is dataclasses.MISSING
        ):
            required.append(field.name)
    schema: Dict[str, Any] = {"type": "object", "properties": properties}
    if required:
        schema["required"] = required
    return schema


def _type_hints(obj: Any) -> Dict[str, Any]:
    """Resolve type hints, falling back to raw annotations on failure."""
    try:
        return typing.get_type_hints(obj, include_extras=True)
    except Exception:  # noqa: BLE001 - unresolvable forward references
        return dict(getattr(obj, "__annotations__", {}) or {})


def _jsonable_default(value: Any) -> Any:
    """Return a JSON-safe default value, or raise TypeError."""
    converted = to_jsonable(value)
    json.dumps(converted)
    return converted


def _function_schema(func: Any) -> Dict[str, Any]:
    """Build the input schema of a single function.

    Args:
        func (Callable): The function.

    Returns:
        Dict[str, Any]: An object JSON Schema with one property for each
        parameter. ``*args`` becomes an array property and ``**kwargs``
        allows additional properties.
    """
    signature = inspect.signature(func)
    hints = _type_hints(func)
    _, docs = _parse_docstring(inspect.getdoc(func) or "")
    properties: Dict[str, Any] = {}
    required: List[str] = []
    additional = False
    for name, param in signature.parameters.items():
        if param.kind is param.VAR_KEYWORD:
            additional = True
            continue
        annotation = hints.get(name, param.annotation)
        if param.kind is param.VAR_POSITIONAL:
            prop: Dict[str, Any] = {"type": "array"}
            item = _type_schema(annotation)
            if item:
                prop["items"] = item
        else:
            prop = dict(_type_schema(annotation))
            if param.default is param.empty:
                required.append(name)
            else:
                try:
                    prop["default"] = _jsonable_default(param.default)
                except (TypeError, ValueError):
                    pass
        if name in docs and docs[name]:
            prop.setdefault("description", docs[name])
        properties[name] = prop
    schema: Dict[str, Any] = {"type": "object", "properties": properties}
    if required:
        schema["required"] = required
    schema["additionalProperties"] = additional
    return schema


def _entry_function(obj: Base) -> Any:
    """Return the function that receives the input of ``obj``."""
    loop_node = getattr(obj, "loop_node", None)
    if loop_node is not None:
        return _entry_function(loop_node)
    if isinstance(obj, Node):
        return obj.func
    if isinstance(obj, Chain):
        return _entry_function(obj._nodes[0])
    return None


def input_schema(obj: Base) -> Dict[str, Any]:
    """Return the JSON Schema of the input accepted by a node or chain.

    The schema describes the arguments of the first function that
    receives the input: the node's own function, the first node of a
    chain, the loop body of a `LoopNode`. For a `Layer`, which passes the
    same input to every member, the properties of all members are merged.

    Args:
        obj (Base): A node, chain or layer.

    Returns:
        Dict[str, Any]: An ``{"type": "object", ...}`` JSON Schema.
    """
    if isinstance(obj, Layer):
        members = (
            list(obj._nodes.values()) if obj._is_dict else list(obj._nodes)
        )
        merged: Dict[str, Any] = {"type": "object", "properties": {}}
        required: List[str] = []
        additional = False
        for member in members:
            schema = input_schema(member)
            for key, value in schema.get("properties", {}).items():
                merged["properties"].setdefault(key, value)
            for key in schema.get("required", []):
                if key not in required:
                    required.append(key)
            additional = additional or schema.get(
                "additionalProperties", False
            )
        if required:
            merged["required"] = required
        merged["additionalProperties"] = additional
        return merged
    if isinstance(obj, Chain) and isinstance(obj._nodes[0], Layer):
        return input_schema(obj._nodes[0])
    func = _entry_function(obj)
    if func is None:
        return {"type": "object", "properties": {}}
    return _function_schema(func)


# --------------------------------------------------------------------------
# Results -> JSON
# --------------------------------------------------------------------------


def to_jsonable(value: Any) -> Any:
    """Convert a result into data that `json.dumps` accepts.

    Handles dataclasses, pydantic models, enums, tuples, sets and objects
    with a ``to_dict``/``dict`` method; anything else becomes ``str``.

    Args:
        value (Any): The value to convert.

    Returns:
        Any: JSON-compatible data.
    """
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, enum.Enum):
        return to_jsonable(value.value)
    if isinstance(value, dict):
        return {str(key): to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_jsonable(item) for item in value]
    if isinstance(value, (set, frozenset)):
        items = [to_jsonable(item) for item in value]
        try:
            return sorted(items)
        except TypeError:
            return items
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return to_jsonable(dataclasses.asdict(value))
    for method in ("model_dump", "to_dict", "dict"):
        dump = getattr(value, method, None)
        if callable(dump):
            try:
                return to_jsonable(dump())
            except TypeError:
                continue
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


# --------------------------------------------------------------------------
# Tools
# --------------------------------------------------------------------------


def _clean_name(name: str) -> str:
    """Make a string a valid tool name (``^[a-zA-Z0-9_-]{1,64}$``)."""
    cleaned = _NAME_PATTERN.sub("_", name).strip("_")[:64]
    if not cleaned:
        raise ValueError(f"Cannot build a tool name from {name!r}")
    return cleaned


def _pipeline_outline(obj: Base) -> str:
    """Describe the structure of a node or chain in one line."""
    if isinstance(obj, Chain):
        return " -> ".join(_pipeline_outline(item) for item in obj._nodes)
    if isinstance(obj, Layer):
        members = obj._nodes.items() if obj._is_dict else None
        if members is not None:
            parts = [f"{key}: {_pipeline_outline(m)}" for key, m in members]
        else:
            parts = [_pipeline_outline(m) for m in obj._nodes]
        return "[" + " | ".join(parts) + "]"
    if hasattr(obj, "loop_node"):
        return f"loop({_pipeline_outline(obj.loop_node)} until {obj.name})"
    true_node = getattr(obj, "true_node", None)
    if true_node is not None:
        false_node = obj.false_node  # type: ignore[attr-defined]
        return (
            f"if {obj.name} then {_pipeline_outline(true_node)} "
            f"else {_pipeline_outline(false_node)}"
        )
    return obj.name


def _default_description(obj: Base) -> str:
    """Build a description from docstrings and the pipeline structure."""
    func = _entry_function(obj)
    summary = ""
    if func is not None:
        summary, _ = _parse_docstring(inspect.getdoc(func) or "")
    if isinstance(obj, Node) and not hasattr(obj, "loop_node"):
        return summary or obj.name
    outline = "Pipeline: " + _pipeline_outline(obj)
    return f"{summary}\n\n{outline}" if summary else outline


class Tool:
    """A StreamGraph object exposed as a tool for LLMs.

    Attributes:
        target (Base): The node, chain or layer that runs.
        name (str): The tool name, valid for MCP, Claude and OpenAI.
        description (str): What the tool does, shown to the model.
        input_schema (Dict[str, Any]): JSON Schema of the arguments.

    Example:
        >>> tool = Tool(chain, name="clean_text")
        >>> tool.definition("anthropic")  # pass to messages.create(tools=)
        >>> tool.call({"text": "Hello"})
    """

    def __init__(
        self,
        target: Base,
        name: Optional[str] = None,
        description: Optional[str] = None,
        schema: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Wrap a node or chain as a tool.

        Args:
            target (Base): The node, chain or layer to expose.
            name (Optional[str]): The tool name. Defaults to the name of
                the target; chains and layers that still have their
                default name must be given one, with this argument or
                with ``chain | "name"``.
            description (Optional[str]): Defaults to the docstring of the
                first function plus an outline of the pipeline.
            schema (Optional[Dict[str, Any]]): Overrides the generated
                input schema.

        Raises:
            TypeError: If ``target`` is not a StreamGraph object.
            ValueError: If no usable name is available.
        """
        if not isinstance(target, Base):
            raise TypeError("A Tool wraps a Node, Chain or Layer")
        if name is None:
            if getattr(target, "name", None) in _DEFAULT_NAMES:
                raise ValueError(
                    "Give this chain a tool name, for example "
                    "Tool(chain, name='my_tool') or chain | 'my_tool'"
                )
            name = target.name
        self.target = target
        self.name = _clean_name(name)
        self.description = description or _default_description(target)
        self.input_schema = schema or input_schema(target)

    def definition(self, fmt: str = "mcp") -> Dict[str, Any]:
        """Return the tool definition in a provider's format.

        Args:
            fmt (str): ``"mcp"`` (``inputSchema``), ``"anthropic"``
                (``input_schema``, for the Claude Messages API) or
                ``"openai"`` (``{"type": "function", ...}``).

        Returns:
            Dict[str, Any]: The definition.
        """
        if fmt == "mcp":
            return {
                "name": self.name,
                "description": self.description,
                "inputSchema": self.input_schema,
            }
        if fmt == "anthropic":
            return {
                "name": self.name,
                "description": self.description,
                "input_schema": self.input_schema,
            }
        if fmt == "openai":
            return {
                "type": "function",
                "function": {
                    "name": self.name,
                    "description": self.description,
                    "parameters": self.input_schema,
                },
            }
        raise ValueError(f"Unknown format {fmt!r}; use one of {_FORMATS}")

    def validate(self, arguments: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """Check the arguments against the schema's properties.

        Only missing required arguments and unknown argument names are
        checked, which are the mistakes models make most often; value
        types are left to the functions.

        Args:
            arguments (Optional[Dict[str, Any]]): The model's arguments.

        Returns:
            Dict[str, Any]: The arguments, never None.

        Raises:
            ToolInputError: If the arguments do not fit the schema.
        """
        arguments = dict(arguments or {})
        properties = self.input_schema.get("properties", {})
        missing = [
            key
            for key in self.input_schema.get("required", [])
            if key not in arguments
        ]
        unknown = []
        if not self.input_schema.get("additionalProperties", True):
            unknown = [key for key in arguments if key not in properties]
        problems = []
        if missing:
            problems.append("missing required: " + ", ".join(missing))
        if unknown:
            problems.append(
                "unknown: "
                + ", ".join(unknown)
                + " (expected: "
                + ", ".join(properties)
                + ")"
            )
        if problems:
            raise ToolInputError(
                f"Invalid arguments for tool '{self.name}': "
                + "; ".join(problems)
            )
        return arguments

    def _split_var_positional(
        self, arguments: Dict[str, Any]
    ) -> Tuple[List[Any], Dict[str, Any]]:
        """Turn a ``*args`` array argument back into positional values."""
        func = _entry_function(self.target)
        if func is None:
            return [], arguments
        params = inspect.signature(func).parameters.values()
        var = [p.name for p in params if p.kind is p.VAR_POSITIONAL]
        if var and var[0] in arguments:
            values = arguments.pop(var[0])
            fixed = [
                arguments.pop(p.name)
                for p in params
                if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
                and p.name in arguments
            ]
            return fixed + list(values or []), arguments
        return [], arguments

    def run(self, arguments: Optional[Dict[str, Any]] = None) -> Any:
        """Validate the arguments and run the target.

        Args:
            arguments (Optional[Dict[str, Any]]): The model's arguments.

        Returns:
            Any: The raw result of the target.
        """
        arguments = self.validate(arguments)
        args, kwargs = self._split_var_positional(arguments)
        return self.target(*args, **kwargs)

    async def arun(self, arguments: Optional[Dict[str, Any]] = None) -> Any:
        """Validate the arguments and run the target asynchronously.

        Args:
            arguments (Optional[Dict[str, Any]]): The model's arguments.

        Returns:
            Any: The raw result of the target.
        """
        arguments = self.validate(arguments)
        args, kwargs = self._split_var_positional(arguments)
        return await self.target.acall(*args, **kwargs)

    async def acall(self, arguments: Optional[Dict[str, Any]] = None) -> Any:
        """Run the tool asynchronously and return a JSON-compatible result.

        Args:
            arguments (Optional[Dict[str, Any]]): The model's arguments.

        Returns:
            Any: The result, converted with `to_jsonable`.
        """
        return to_jsonable(await self.arun(arguments))

    def call(self, arguments: Optional[Dict[str, Any]] = None) -> Any:
        """Run the tool and return a JSON-compatible result.

        Args:
            arguments (Optional[Dict[str, Any]]): The model's arguments.

        Returns:
            Any: The result, converted with `to_jsonable`.
        """
        return to_jsonable(self.run(arguments))

    def __repr__(self) -> str:
        """Return a short representation of the tool."""
        return f"Tool(name={self.name!r}, target={self.target!r})"


def describe_error(exc: BaseException) -> str:
    """Explain an exception in one line a model can act on.

    Args:
        exc (BaseException): The exception raised by a tool.

    Returns:
        str: For example ``"Node 'parse' failed: ValueError: bad date"``.
    """
    if isinstance(exc, ToolInputError):
        return str(exc)
    where = getattr(exc, "streamgraph_node", None)
    detail = f"{type(exc).__name__}: {exc}"
    return f"Node '{where}' failed: {detail}" if where else detail


class Toolkit:
    """A set of tools that can be listed and called by name.

    Useful with any tool-calling LLM API: pass ``definitions()`` as the
    tools and send every tool-use request to ``call``.

    Example:
        >>> kit = Toolkit([summarize | "summarize", translate])
        >>> client.messages.create(..., tools=kit.definitions("anthropic"))
        >>> kit.call(block.name, block.input)
    """

    def __init__(self, tools: Sequence[Union[Base, Tool]] = ()) -> None:
        """Create a toolkit from nodes, chains or `Tool` objects.

        Args:
            tools (Sequence[Union[Base, Tool]]): The tools to include.
        """
        self._tools: Dict[str, Tool] = {}
        for tool in tools:
            self.add(tool)

    def add(
        self,
        tool: Union[Base, Tool],
        name: Optional[str] = None,
        description: Optional[str] = None,
    ) -> Tool:
        """Add a node, chain or `Tool`.

        Args:
            tool (Union[Base, Tool]): What to add.
            name (Optional[str]): The tool name, for nodes and chains.
            description (Optional[str]): The description, for nodes and
                chains.

        Returns:
            Tool: The added tool.

        Raises:
            ValueError: If a tool with the same name is already present.
        """
        if not isinstance(tool, Tool):
            tool = Tool(tool, name=name, description=description)
        if tool.name in self._tools:
            raise ValueError(f"Duplicate tool name {tool.name!r}")
        self._tools[tool.name] = tool
        return tool

    def remove(self, name: str) -> Tool:
        """Remove and return a tool by name.

        Raises:
            ToolInputError: If there is no tool with that name.
        """
        self._get(name)
        return self._tools.pop(name)

    def __contains__(self, name: object) -> bool:
        """Return True if a tool with this name exists."""
        return name in self._tools

    def __iter__(self):
        """Iterate over the tools."""
        return iter(self._tools.values())

    def __len__(self) -> int:
        """Return the number of tools."""
        return len(self._tools)

    def __getitem__(self, name: str) -> Tool:
        """Return a tool by name."""
        return self._tools[name]

    def definitions(self, fmt: str = "mcp") -> List[Dict[str, Any]]:
        """Return all tool definitions in a provider's format."""
        return [tool.definition(fmt) for tool in self._tools.values()]

    def call(
        self, name: str, arguments: Optional[Dict[str, Any]] = None
    ) -> Any:
        """Call a tool by name and return its JSON-compatible result.

        Raises:
            ToolInputError: If the tool does not exist or the arguments
                are invalid.
        """
        if name not in self._tools:
            raise ToolInputError(
                f"Unknown tool {name!r}; available: " + ", ".join(self._tools)
            )
        return self._tools[name].call(arguments)

    def _get(self, name: str) -> Tool:
        """Return a tool by name or raise ToolInputError."""
        if name not in self._tools:
            raise ToolInputError(
                f"Unknown tool {name!r}; available: " + ", ".join(self._tools)
            )
        return self._tools[name]

    async def acall(
        self, name: str, arguments: Optional[Dict[str, Any]] = None
    ) -> Any:
        """Call a tool by name asynchronously.

        Raises:
            ToolInputError: If the tool does not exist or the arguments
                are invalid.
        """
        return await self._get(name).acall(arguments)

    async def acall_safe(
        self, name: str, arguments: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Call a tool asynchronously and never raise (see `call_safe`)."""
        try:
            return {"ok": True, "result": await self.acall(name, arguments)}
        except Exception as exc:  # noqa: BLE001 - reported to the model
            return {"ok": False, "error": describe_error(exc)}

    def call_safe(
        self, name: str, arguments: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Call a tool and never raise.

        Returns:
            Dict[str, Any]: ``{"ok": True, "result": ...}`` or
            ``{"ok": False, "error": "..."}``, ready to send back to a
            model as the tool result.
        """
        try:
            return {"ok": True, "result": self.call(name, arguments)}
        except Exception as exc:  # noqa: BLE001 - reported to the model
            return {"ok": False, "error": describe_error(exc)}
