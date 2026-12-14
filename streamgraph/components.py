"""Main component of library.

This module defines a set of classes and decorators for
constructing and connecting computational chains.

Classes:
    Base: A foundational class that defines connection
          behavior using the `>>` and `<<` operators.
    Chain: Represents a sequence of layers or nodes connected together.
    Layer: Represents a collection of nodes, typically connected
           together to form a more complex operation
           or computational layer.
    Node: The basic unit of computation in the chain or layer.
          A Node represents a single operation or step.

Decorators:
    @node: A decorator to create a Node from a function.

Utility Functions:
    _reset_id: Resets the unique IDs for all nodes in the chain.
    _create_mermaid: Generates a Mermaid-compatible code block
                     that represents the chain and its nodes as a
                     graphical flowchart.
    _check_input_node: Verifies that the input nodes or objects are
                       valid instances of the Base class.
    _convert_paralle_node: Converts a list of Base-class objects into
                           a Layer object for parallel execution.
"""

import logging
import json
import base64
import asyncio
import contextvars
import copy
import inspect
import queue
import sys
import threading
import time
import typing
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, wait
from typing import (
    Any,
    AsyncIterator,
    Iterator,
    Optional,
    Type,
    TypeVar,
    Union,
    overload,
)
import html
import os
import urllib.error
import urllib.request
from .utils import (
    _input_args,
    _is_positional_or_keyword,
    _get_args,
    _get_docs,
    _id_counter,
    _deprecated_method,
)
from .utils import Callable, List, Dict, Tuple, CSS_MERMAID
from .tracing import _span, _record_output, _SINK

logger = logging.getLogger(__name__)

counter = _id_counter()

_B = TypeVar("_B", bound="Base")
_L = TypeVar("_L", bound="Layer")


def _reset_id(nodes: Union[List, Dict, Tuple]) -> Union[List, Dict, Tuple]:
    """Clone a collection of nodes, giving each clone a new unique ID.

    Every node is cloned with its own ``_clone`` method, which copies
    the node structure (nested chains, layers and branches) but never the
    wrapped functions or the objects they are bound to.

    Args:
        nodes (Union[List, Dict, Tuple]): A collection of nodes to
            be processed. Nodes must be instances of `Base`.

    Returns:
        Union[List, Dict]: The cloned collection with updated IDs.

    Raises:
        AssertionError: If any item in the collection
            is not an instance of `Base`.
    """
    items = nodes.values() if isinstance(nodes, dict) else nodes
    for item in items:
        assert isinstance(
            item, Base
        ), "The items in 'nodes' must be Base instances"
    if isinstance(nodes, dict):
        return {key: value._clone() for key, value in nodes.items()}
    return [item._clone() for item in nodes]


_MERMAID_JS = (
    "https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs"
)
_MERMAID_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{title}</title>
</head>
<body>
<pre class="mermaid">
{diagram}
</pre>
<script type="module">
import mermaid from "{script}";
mermaid.initialize({{ startOnLoad: true }});
</script>
</body>
</html>
"""


def _spread(value: Any) -> Tuple[tuple, dict]:
    """Turn a node result into the arguments of the next node.

    Lists and tuples become positional arguments, dicts become keyword
    arguments and any other value becomes the single positional argument.
    """
    if isinstance(value, (list, tuple)):
        return tuple(value), {}
    if isinstance(value, dict):
        return (), value
    return (value,), {}


async def _await(awaitable: Any) -> Any:
    """Await an awaitable (helper for `asyncio.run`)."""
    return await awaitable


def _resolve(value: Any) -> Any:
    """Run a coroutine returned by an async function called synchronously.

    Raises:
        RuntimeError: If called from inside a running event loop, where
            ``await obj.acall(...)`` must be used instead.
    """
    if not inspect.isawaitable(value):
        return value
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(_await(value))
    if inspect.iscoroutine(value):
        value.close()
    raise RuntimeError(
        "This chain contains async nodes and is running inside an event "
        "loop: use 'await chain.acall(...)' instead of 'chain(...)'"
    )


_SCALARS = (int, float, str, bool, bytes)


def _provided_count(obj: Any) -> Optional[int]:
    """How many positional arguments a node hands over, if certain."""
    if not isinstance(obj, Node):
        return None
    try:
        hint = typing.get_type_hints(obj.func).get("return")
    except Exception:
        return None
    if hint in _SCALARS:
        return 1
    if typing.get_origin(hint) is tuple:
        items = typing.get_args(hint)
        if items and Ellipsis not in items:
            return len(items)
    return None


def _required_count(obj: Any) -> Optional[int]:
    """How many positional arguments a node needs, if it is known."""
    if not isinstance(obj, Node):
        return None
    try:
        parameters = inspect.signature(obj.func).parameters.values()
    except (TypeError, ValueError):
        return None
    if any(p.kind is p.VAR_POSITIONAL for p in parameters):
        return None
    return sum(
        1
        for p in parameters
        if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
        and p.default is p.empty
    )


def _is_async_callable(func: Any) -> bool:
    """Return True for ``async def`` functions and async callables."""
    if inspect.iscoroutinefunction(func):
        return True
    if inspect.isroutine(func):
        return False
    return inspect.iscoroutinefunction(type(func).__call__)


class NodeTimeoutError(TimeoutError):
    """Raised when a node runs longer than its ``timeout``.

    A synchronous function cannot be interrupted: its thread is left to
    finish in the background while the caller moves on.
    """


def _run_with_timeout(func: Callable[[], Any], timeout: float, name: str):
    """Run ``func`` in a worker thread and give up after ``timeout`` s."""
    context = contextvars.copy_context()
    executor = ThreadPoolExecutor(
        max_workers=1, thread_name_prefix="streamgraph-timeout"
    )
    try:
        future = executor.submit(context.run, func)
        done, _ = wait([future], timeout=timeout)
        if not done:
            raise NodeTimeoutError(
                f"Node '{name}' timed out after {timeout} seconds"
            )
        return future.result()
    finally:
        executor.shutdown(wait=False)


async def _await_with_timeout(coro: Any, timeout: float, name: str) -> Any:
    """Await ``coro`` and cancel it after ``timeout`` seconds."""
    task = asyncio.ensure_future(coro)
    done, _ = await asyncio.wait({task}, timeout=timeout)
    if not done:
        task.cancel()
        raise NodeTimeoutError(
            f"Node '{name}' timed out after {timeout} seconds"
        )
    return task.result()


def _record_failure(exc: BaseException, failed: "Base") -> None:
    """Tag an exception with the innermost node that raised it.

    The first (innermost) node, chain or layer that sees the exception
    stores its name and ID on it as ``streamgraph_node`` and
    ``streamgraph_node_id`` and logs it once; outer wrappers leave it
    untouched, so the error is reported where it happened and not once
    per nesting level.

    Args:
        exc (BaseException): The exception being propagated.
        failed (Base): The object whose execution raised it.
    """
    if getattr(exc, "streamgraph_node", None) is not None:
        return
    try:
        exc.streamgraph_node = failed.name  # type: ignore[attr-defined]
        exc.streamgraph_node_id = failed.id  # type: ignore[attr-defined]
    except AttributeError:  # exceptions with __slots__
        pass
    if sys.version_info >= (3, 11):
        exc.add_note(f"StreamGraph: raised in {failed.name} ({failed.id})")
    logger.error(
        "%s: %s",
        type(exc).__name__,
        exc,
        extra={"id": failed.id, "name_class": failed.name},
    )


def _create_mermaid(nodes: Union[List, Tuple, Dict]) -> Tuple:
    """Convert a collection of nodes into a Mermaid diagram representation.

    This function processes a list, tuple, or dictionary of nodes to generate a
    Mermaid diagram syntax,
    which can be used to visualize the flow of a chain of nodes.
    Nodes can be of type `Node`, `Layer`, or `Chain`.

    Args:
        nodes (Union[List, Tuple, Dict]): A collection of nodes or a
            dictionary of nodes to be converted.
            Nodes must be instances of `Base`.

    Returns:
        Tuple: A tuple containing:
            - `first_node` (List): A list of the first nodes in the diagram.
            - `lines` (List): The lines of Mermaid syntax.
            - `last_node` (List): A list of the last nodes in the diagram.

    Raises:
        AssertionError: If any node in the collection
            is not an instance of `Base`.
    """
    lines = []
    first_node = None
    last_node = None
    if isinstance(nodes, dict):
        nodes = [nodes[node] for node in nodes]
    for node_mermaid in nodes:
        assert isinstance(
            node_mermaid, Base
        ), "The items in 'nodes' must be Base instances"
        if isinstance(node_mermaid, Node):
            if (
                isinstance(node_mermaid, Base)
                and hasattr(node_mermaid, "true_node")
                and hasattr(node_mermaid, "false_node")
            ):
                lines.append(
                    f"{node_mermaid.id}" f"{{{node_mermaid.name}}}:::diamond;"
                )

                if hasattr(node_mermaid.true_node, "_nodes"):
                    true_nodes = node_mermaid.true_node._nodes
                else:
                    true_nodes = [node_mermaid.true_node]

                if hasattr(node_mermaid.false_node, "_nodes"):
                    false_nodes = node_mermaid.false_node._nodes
                else:
                    false_nodes = [node_mermaid.false_node]

                first_node_true, lines_true, last_node_true = _create_mermaid(
                    true_nodes
                )
                first_node_false, lines_false, last_node_false = (
                    _create_mermaid(false_nodes)
                )

                for x in first_node_true:
                    lines.append(f"{node_mermaid.id} -- True --> {x.id};")
                for y in first_node_false:
                    lines.append(f"{node_mermaid.id} -- False --> {y.id};")

                if isinstance(node_mermaid.true_node, Chain):
                    lines.append('subgraph " ";')
                    lines += lines_true
                    lines.append("end;")
                else:
                    lines += lines_true

                if isinstance(node_mermaid.false_node, Chain):
                    lines.append('subgraph " ";')
                    lines += lines_false
                    lines.append("end;")
                else:
                    lines += lines_false

                if last_node is not None:
                    for x in last_node:
                        lines.append(f"{x.id} --> {node_mermaid.id};")

                if first_node is None:
                    first_node = [node_mermaid]

                last_node = last_node_false + last_node_true
            elif isinstance(node_mermaid, Base) and hasattr(
                node_mermaid, "loop_node"
            ):
                if hasattr(node_mermaid.loop_node, "_nodes"):
                    true_nodes = node_mermaid.loop_node._nodes
                else:
                    true_nodes = [node_mermaid.loop_node]

                first_node_loop, lines_loop, last_node_loop = _create_mermaid(
                    true_nodes
                )

                if isinstance(node_mermaid.loop_node, Chain):
                    lines.append('subgraph " ";')
                    lines += lines_loop
                    lines.append("end;")
                else:
                    lines += lines_loop

                if last_node is not None:
                    for x in last_node:
                        for y in first_node_loop:
                            lines.append(f"{x.id} --> {y.id};")

                lines.append(
                    f"{node_mermaid.id}{{{node_mermaid.name}}}:::diamond_loop;"
                )

                for x in last_node_loop:
                    lines.append(f"{x.id} --> {node_mermaid.id};")

                for x in first_node_loop:
                    lines.append(
                        f"{node_mermaid.id} " f"-. New Iteration .-> {x.id};"
                    )

                if first_node is None:
                    first_node = first_node_loop

                last_node = [node_mermaid]
            else:
                lines.append(
                    f"{node_mermaid.id}" f"[{node_mermaid.name}]:::rectangle;"
                )

                if first_node is None:
                    first_node = [node_mermaid]

                if last_node is not None:
                    for x in last_node:
                        lines.append(f"{x.id} --> {node_mermaid.id};")
                last_node = [node_mermaid]
        elif isinstance(node_mermaid, Layer):
            list_layer = []
            for x in node_mermaid._nodes:
                if hasattr(x, "_nodes"):
                    list_layer.append(_create_mermaid(x._nodes))
                else:
                    list_layer.append(_create_mermaid([x]))

            for i, x in enumerate(node_mermaid._nodes):
                if isinstance(x, Chain):
                    lines.append('subgraph " ";')
                    lines += list_layer[i][1]
                    lines.append("end;")
                else:
                    lines += list_layer[i][1]

            if first_node is None:
                first_node = [y for x in list_layer for y in x[0]]

            if last_node is not None:
                for x in last_node:
                    for j in [y for f in list_layer for y in f[0]]:
                        lines.append(f"{x.id} --> {j.id};")

            last_node = [y for f in list_layer for y in f[2]]

        elif isinstance(node_mermaid, Chain):
            chain_first_node, chain_line, chain_last_node = _create_mermaid(
                node_mermaid._nodes
            )

            lines.append('subgraph " ";')
            lines += chain_line
            lines.append("end;")

            if first_node is None:
                first_node = chain_first_node

            if last_node is not None:
                for x in last_node:
                    for y in chain_first_node:
                        lines.append(f"{x.id} --> {y.id};")

            last_node = chain_last_node

    return first_node, lines, last_node


def _check_input_node(inputs: Union[List, Tuple, Dict, "Base"]) -> None:
    """Validate that the input consists of `Base` instances.

    This function checks whether the provided input is either a single
    instance of `Base`, or a list, tuple, or dictionary
    containing `Base` instances or nested collections thereof.
    If the input contains any non-`Base` elements, a `TypeError` is raised.

    Args:
        inputs (Union[List, Tuple, Dict, "Base"]): The input to be checked,
            which can be a single `Base` instance or a nested structure.

    Raises:
        TypeError: If any element in the input is not an instance of `Base`
            or a collection containing only `Base` instances.
    """
    if isinstance(inputs, (list, tuple, dict)):
        for inp in inputs:
            if isinstance(inputs, dict):
                _check_input_node(inputs[inp])
            else:
                _check_input_node(inp)
    else:
        if not isinstance(inputs, Base):
            raise TypeError(
                'Only "Base", or lists of this class' "can be used as inputs"
            )


def _convert_parallel_node(inputs: Union[List, Tuple, Dict, "Base"]) -> Any:
    """Convert inputs into a `Layer` if they are iterables.

    This function traverses through the provided input, which can be a
    list, tuple, dictionary, or a single `Base` instance.
    If the input contains nested lists, tuples, or dictionaries,
    these are recursively converted into `Layer` instances.
    If the input is already an instance of `Base`, it is returned as-is.

    Args:
        inputs (Union[List, Tuple, Dict, "Base"]): The input to
            be converted, which can be a nested structure or a `Base` instance.

    Returns:
        Any: A `Layer` containing the converted nodes if
        the input was a nested structure; otherwise,
        returns the `Base` instance.

    Notes:
        - Uses LRU caching with a maximum size of 2 to optimize performance
          for repeated inputs.
        - The function assumes that the `Layer` class is
        capable of handling lists, tuples, and dictionaries as input.
    """
    if isinstance(inputs, Base):
        return inputs

    return Layer(inputs)


@overload
def node(func: Callable[..., Any]) -> "Node": ...


@overload
def node(
    func: None = None,
    *,
    retries: int = 0,
    backoff: float = 0.0,
    timeout: Optional[float] = None,
    cache: Union[bool, int] = False,
    retry_on: Union[Type[BaseException], Tuple[Type[BaseException], ...]] = (
        Exception
    ),
) -> Callable[[Callable[..., Any]], "Node"]: ...


def node(
    func: Optional[Callable[..., Any]] = None,
    *,
    retries: int = 0,
    backoff: float = 0.0,
    timeout: Optional[float] = None,
    cache: Union[bool, int] = False,
    retry_on: Union[Type[BaseException], Tuple[Type[BaseException], ...]] = (
        Exception
    ),
) -> Any:
    """Create a `Node` instance.

    Works as ``@node``, ``@node()`` and ``@node(retries=3, timeout=10)``.

    Args:
        func (Optional[Callable]): The function, when used as ``@node``.
        retries (int): Extra attempts after a failure (0 = no retry).
        backoff (float): Seconds to wait before the first retry; doubled
            on each following one.
        timeout (Optional[float]): Seconds after which the call fails with
            `NodeTimeoutError`, for each attempt.
        cache (Union[bool, int]): Remember results by arguments: ``True``
            keeps the last 128, an int sets the size. The arguments must
            be hashable; others are called without caching.
        retry_on: Exception class (or tuple) that triggers a retry.

    Returns:
        Union[Node, Callable]: The node, or a decorator that builds it.
    """

    def run_node(function: Callable) -> Node:
        return Node(
            function,
            retries=retries,
            backoff=backoff,
            timeout=timeout,
            cache=cache,
            retry_on=retry_on,
        )

    if func is not None:
        return run_node(func)
    return run_node


class Base:
    """Base class for creating nodes in the chain.

    This class serves as an abstract base for nodes that
    can be added to a chain.
    It provides methods for adding nodes to the chain in different positions,
    but the actual implementation of adding a
    node must be provided by subclasses.

    Attributes:
        name (str): The display name, also used as the default tool name.
        id (str): A unique identifier of this instance.
    """

    name: str
    id: str
    _node_type: str
    _nodes: Any

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        """Execute synchronously; implemented by subclasses."""
        raise NotImplementedError

    def add_node(self, other: Any, before: bool) -> "Base":
        """Add a node to the chain.

        This method should be implemented by subclasses to define how nodes
        are added to the chain.

        Args:
            *args: Positional arguments for adding the node.
            **kwargs: Keyword arguments for adding the node.

        Raises:
            NotImplementedError: If the method is
                not implemented by a subclass.

        Returns:
            Base: The new chain with the added node.
        """
        raise NotImplementedError(
            "This method should be implemented" "by subclasses"
        )

    def _new_id(self) -> str:
        """Return a fresh unique ID for this object."""
        return self.name + str(next(counter))

    def _clone(self: _B) -> _B:
        """Return a structural copy of the object with a new ID.

        The copy shares the wrapped functions (and the objects they are
        bound to) with the original, so nodes built from methods of API
        clients, database connections or locks can be reused freely.
        """
        clone = copy.copy(self)
        clone.id = self._new_id()
        if hasattr(self, "_nodes"):
            clone._nodes = _reset_id(self._nodes)
        return clone

    async def acall(self, *args, **kwargs) -> Any:
        """Execute asynchronously (default: run the sync call in a thread).

        Args:
            *args: Positional arguments.
            **kwargs: Keyword arguments.

        Returns:
            Any: The result.
        """
        return await asyncio.to_thread(self, *args, **kwargs)

    async def astream(
        self, *args: Any, **kwargs: Any
    ) -> AsyncIterator[Dict[str, Any]]:
        """Run asynchronously and yield an event as each step progresses.

        Events are dicts with an ``event`` key: ``"start"``, ``"end"``
        (with ``output``) and ``"error"`` (with ``error``) for every node,
        chain and layer, each with ``kind``, ``name``, ``id`` and
        ``run_id``; then a final ``"result"`` event with the ``output``.
        If the execution fails, the exception is raised once the events
        before it have been yielded.

        Args:
            *args: Positional arguments.
            **kwargs: Keyword arguments.

        Yields:
            Dict[str, Any]: The events, in the order they happen.
        """
        loop = asyncio.get_running_loop()
        events: "asyncio.Queue[Any]" = asyncio.Queue()
        done = object()

        def sink(event: Dict[str, Any]) -> None:
            loop.call_soon_threadsafe(events.put_nowait, event)

        async def runner() -> None:
            _SINK.set(sink)
            try:
                output = await self.acall(*args, **kwargs)
                sink({"event": "result", "output": output})
            finally:
                sink(done)  # type: ignore[arg-type]

        task = asyncio.ensure_future(runner())
        try:
            while True:
                event = await events.get()
                if event is done:
                    break
                yield event
            await task
        finally:
            if not task.done():
                task.cancel()

    def stream(self, *args: Any, **kwargs: Any) -> Iterator[Dict[str, Any]]:
        """Run in a background thread and yield events as they happen.

        Same events as `astream`, for synchronous code.

        Args:
            *args: Positional arguments.
            **kwargs: Keyword arguments.

        Yields:
            Dict[str, Any]: The events, in the order they happen.
        """
        events: "queue.Queue[Any]" = queue.Queue()
        done = object()
        failure: List[BaseException] = []
        context = contextvars.copy_context()
        context.run(_SINK.set, events.put)

        def runner() -> None:
            try:
                output = self(*args, **kwargs)
                events.put({"event": "result", "output": output})
            except BaseException as exc:  # noqa: B036
                failure.append(exc)
            finally:
                events.put(done)

        thread = threading.Thread(
            target=context.run, args=(runner,), daemon=True
        )
        thread.start()
        while True:
            event = events.get()
            if event is done:
                break
            yield event
        thread.join()
        if failure:
            raise failure[0]

    def as_tool(
        self, name: Optional[str] = None, description: Optional[str] = None
    ) -> Any:
        """Expose this node or chain as a tool for LLMs and MCP.

        Args:
            name (Optional[str]): The tool name (required for unnamed
                chains and layers).
            description (Optional[str]): Defaults to the docstring of the
                first function plus an outline of the pipeline.

        Returns:
            streamgraph.schema.Tool: The tool.
        """
        from .schema import Tool

        return Tool(self, name=name, description=description)

    def tool_definition(
        self, fmt: str = "mcp", name: Optional[str] = None
    ) -> Dict[str, Any]:
        """Return the tool definition for MCP, Claude or OpenAI.

        Args:
            fmt (str): ``"mcp"``, ``"anthropic"`` or ``"openai"``.
            name (Optional[str]): The tool name.

        Returns:
            Dict[str, Any]: The definition, ready for the provider's API.
        """
        return self.as_tool(name=name).definition(fmt)

    def __rshift__(self, other) -> "Base":
        """Add a node to the chain after the current node.

        Args:
            other (Base): The node to be added to the chain.

        Returns:
            Base: A new chain with the node added after the current node.
        """
        return self.add_node(other, before=False)

    def __rlshift__(self, other) -> "Base":
        """Add a node to the chain after the current node on the right side.

        Args:
            other (Base): The node to be added to the chain.

        Returns:
            Base: A new chain with the node added after the current node.
        """
        return self.add_node(other, before=False)

    def __lshift__(self, other) -> "Base":
        """Add a node to the chain before the current node.

        Args:
            other (Base): The node to be added to the chain.

        Returns:
            Base: A new chain with the node added before the current node.
        """
        return self.add_node(other, before=True)

    def __rrshift__(self, other) -> "Base":
        """Add a node to the chain before the current node on the right side.

        Args:
            other (Base): The node to be added to the chain.

        Returns:
            Base: A new chain with the node added before the current node.
        """
        return self.add_node(other, before=True)


class Chain(Base):
    """A class representing a chain of nodes.

    This class allows for the creation and manipulation of a sequence of nodes,
    facilitating operations like adding new nodes, chaining the nodes together,
    and generating visual representations of the chain.

    Attributes:
        _nodes (List[Base]): A list of nodes in the chain.
        name (str): The name of the chain. Automatically
            generated if not provided.
        id (str): A unique identifier for the chain.

    Methods:
        __init__(nodes, name=None):
            Initializes a Chain instance with a
            list of nodes and an optional name.

        __or__(other):
            Sets the name of the chain using a string and
            returns a copy of the chain.

        add_node(other, before):
            Adds a node to the chain, either before or
            after the existing nodes.

        __call__(*args, **kwargs):
            Executes the chain by sequentially calling each
            node with the provided arguments.

        view(direction='TB', path=None):
            Generates a visual representation of the chain using Mermaid and
            saves it as a PNG image.

        __getitem__(index):
            Retrieves the node at the specified index.

        get_node_data():
            Extracts the data of each node in the chain.

        __setitem__(index, node):
            Replaces the node at the specified index with a new node.

        __repr__():
            Returns a string representation of the chain,
            including its ID and name.
    """

    def __init__(self, nodes: List[Base], name: Optional[str] = None) -> None:
        """Initialize a Chain instance with a list of nodes.

        Args:
            nodes (List[Base]): A list of nodes to be included in the chain.
                Must contain at least two nodes.
            name (Optional[str]): An optional name for the chain.
                If not provided, a name will be generated.

        Raises:
            AssertionError: If the number of nodes is less than two.
        """
        assert len(nodes) > 1, "There must be at least two nodes"
        _check_input_node(nodes)
        self._nodes = _reset_id(nodes)
        if name is not None:
            self.name = name
        else:
            self.name = "Chain"
        self.id = self.name + str(next(counter))

    def __or__(self, other):
        """Set the name of the chain using a string.

        Args:
            other (str): The new name for the chain.

        Returns:
            Chain: A deep copy of the chain with the updated name.

        Raises:
            ValueError: If the provided name is not a string.
        """
        if isinstance(other, str):
            cself = self._clone()
            cself.name = other
            cself.id = cself._new_id()
            return cself

        raise ValueError("The name be 'str'")

    def add_node(self, other: Any, before: bool) -> "Chain":
        """Add a node to the chain.

        Args:
            other (Base): The node to be added to the chain.
            before (bool): If True, the node is added before nodes.

        Returns:
            Base: A new chain instance with the added node.
        """
        _check_input_node(other)
        other = _convert_parallel_node(other)
        if before:
            chain = Chain(nodes=[other] + self._nodes)
        else:
            chain = Chain(nodes=self._nodes + [other])
        return chain

    def __call__(self, *args, **kwargs) -> Any:
        """Execute the chain by sequentially calling each node.

        The result of each node becomes the input of the next one: lists
        and tuples are passed as positional arguments, dicts as keyword
        arguments, anything else as the single argument.

        Args:
            *args: Positional arguments to pass to the first node.
            **kwargs: Keyword arguments to pass to the first node.

        Returns:
            Any: The output of the last node in the chain.
        """
        with _span(self, args, kwargs) as span:
            try:
                logger.info(
                    "Start Chain",
                    extra={"id": self.id, "name_class": self.name},
                )
                x = self._nodes[0](*args, **kwargs)
                for node_run in self._nodes[1:]:
                    next_args, next_kwargs = _spread(x)
                    x = node_run(*next_args, **next_kwargs)
                logger.info(
                    "End Chain",
                    extra={"id": self.id, "name_class": self.name},
                )
                return _record_output(span, x)
            except Exception as e:
                _record_failure(e, self)
                raise

    async def acall(self, *args, **kwargs) -> Any:
        """Execute the chain asynchronously.

        Async nodes are awaited, sync nodes run in worker threads, so the
        event loop is never blocked.

        Args:
            *args: Positional arguments to pass to the first node.
            **kwargs: Keyword arguments to pass to the first node.

        Returns:
            Any: The output of the last node in the chain.
        """
        with _span(self, args, kwargs) as span:
            try:
                logger.info(
                    "Start Chain",
                    extra={"id": self.id, "name_class": self.name},
                )
                x = await self._nodes[0].acall(*args, **kwargs)
                for node_run in self._nodes[1:]:
                    next_args, next_kwargs = _spread(x)
                    x = await node_run.acall(*next_args, **next_kwargs)
                logger.info(
                    "End Chain",
                    extra={"id": self.id, "name_class": self.name},
                )
                return _record_output(span, x)
            except Exception as e:
                _record_failure(e, self)
                raise

    def validate(self, strict: bool = False) -> List[str]:
        """Check that each node can receive what the previous one returns.

        Only what the type hints make certain is checked: a node that
        returns a scalar (``int``, ``float``, ``str``, ``bool``,
        ``bytes``) or a fixed-length ``Tuple[...]`` must feed a node
        that does not need more positional arguments than that.
        Everything else is left to run time.

        Args:
            strict (bool): Raise instead of returning the problems.

        Returns:
            List[str]: One message per problem found (empty if none).

        Raises:
            ValueError: If ``strict`` is True and a problem is found.
        """
        problems = []
        for previous, following in zip(self._nodes, self._nodes[1:]):
            provided = _provided_count(previous)
            required = _required_count(following)
            if provided is not None and required is not None:
                if provided < required:
                    problems.append(
                        f"'{following.name}' needs {required} positional "
                        f"argument(s) but '{previous.name}' returns "
                        f"{provided}"
                    )
        if problems and strict:
            raise ValueError("; ".join(problems))
        return problems

    @_deprecated_method(msg="This method is replace by 'save' method.")
    def view(self, path: str, direction: str = "TB") -> None:
        """Save the chain diagram (deprecated alias of `save`).

        Args:
            path (str): The file path.
            direction (str): ``TB`` (top-bottom) or ``LR`` (left-right).
        """
        self.save(path, direction=direction)

    def save(self, path: str, direction: str = "TB") -> None:
        """Save a diagram of the chain; the format follows the extension.

        - ``.mmd`` / ``.mermaid``: the Mermaid source (offline).
        - ``.md``: a Markdown file with a ``mermaid`` code block, rendered
          by GitHub and most editors (offline).
        - ``.html``: a standalone page that renders the diagram in the
          browser with mermaid.js (offline to create; the page loads
          mermaid.js from a CDN when opened).
        - ``.png`` / ``.svg``: rendered by the public mermaid.ink service,
          which receives the diagram source (requires network).

        Args:
            path (str): The file path.
            direction (str): ``TB`` (top-bottom) or ``LR`` (left-right).

        Raises:
            ValueError: For an unsupported extension.
            RuntimeError: If mermaid.ink cannot render the image.
        """
        diagram = self.show(direction=direction)
        extension = os.path.splitext(path)[1].lower()
        if extension in (".mmd", ".mermaid"):
            content = diagram
        elif extension == ".md":
            content = f"```mermaid\n{diagram}\n```\n"
        elif extension == ".html":
            content = _MERMAID_HTML.format(
                title=html.escape(self.name),
                diagram=html.escape(diagram),
                script=_MERMAID_JS,
            )
        elif extension in (".png", ".svg"):
            encoded = base64.urlsafe_b64encode(diagram.encode("utf8"))
            kind = "img" if extension == ".png" else "svg"
            url = f"https://mermaid.ink/{kind}/{encoded.decode('ascii')}"
            request = urllib.request.Request(
                url, headers={"User-Agent": "streamgraph"}
            )
            try:
                with urllib.request.urlopen(request, timeout=10) as response:
                    data = response.read()
            except (urllib.error.URLError, OSError) as exc:
                raise RuntimeError(
                    f"mermaid.ink could not render the diagram: {exc}. "
                    "Save as .md, .mmd or .html to work offline."
                ) from exc
            with open(path, "wb") as file:
                file.write(data)
            return
        else:
            raise ValueError(
                "Unsupported extension; use .mmd, .md, .html, .png or .svg"
            )
        with open(path, "w", encoding="utf-8") as file:
            file.write(content)

    def show(self, direction: str = "TB") -> str:
        """Generate a visual representation of the chain using Mermaid.

        Args:
            direction (str): The direction of the flowchart
                ('TB' for top-bottom, 'LR' for left-right).
        """
        mg = "\n".join(_create_mermaid(self._nodes)[1])
        mg = f"flowchart {direction};\n{mg}{CSS_MERMAID}"
        return mg

    def get_node_data(self) -> List[Dict[str, Any]]:
        """Extract the data of each node in the chain.

        Returns:
            List[Dict[str, Any]]: A list of dictionaries
            containing details of each node.
            Each dictionary includes the node's name,
            function, ID, and class type.
        """
        node_data_list = []
        for node_get in self._nodes:
            node_data = {
                "name": getattr(node_get, "name", None),
                "id": getattr(node_get, "id", None),
                "class_type": type(node_get).__name__,
            }
            node_data_list.append(node_data)
        return node_data_list

    def __getitem__(self, index: int) -> Base:
        """Retrieve the node at the specified index.

        Args:
            index (int): The index of the node to retrieve.

        Returns:
            Base: The node at the specified index.
        """
        return self._nodes[index]

    def __setitem__(self, index: int, new_node: Base) -> None:
        """Replace the node at the specified index with a new node.

        Args:
            index (int): The index of the node to replace.
            node (Base): The new node to set at the specified index.

        Raises:
            ValueError: If the provided node is not an instance of Base.
        """
        _check_input_node(new_node)
        self._nodes[index] = _convert_parallel_node(new_node)
        self._nodes = _reset_id(self._nodes)

    def __repr__(self) -> str:
        """Return a string representation of the chain.

        Returns:
            str: A JSON string representing the chain's ID and name.
        """
        json_repr = json.dumps({"id": self.id, "name": self.name})
        return f"Chain({json_repr})"


class Layer(Base):
    """A class representing a layer of nodes.

    This class allows for grouping multiple nodes into a single layer
    that can be added to a chain.
    It supports parallel execution of its nodes and
    can be added to other chains or layers.

    Attributes:
        _nodes (Union[List[Base], Tuple[Base], Dict[str, Base]]): The nodes
            within the layer.
        name (str): The name of the layer.
            Automatically generated if not provided.
        _is_dict (bool): Indicates if the nodes are stored in a dictionary.
        id (str): A unique identifier for the layer.

    Methods:
        __init__(nodes, name=None):
            Initializes a Layer instance with a list, tuple,
            or dictionary of nodes and an optional name.

        add_node(other, before):
            Adds a node to the chain either before or after the current layer.

        __call__(*args, **kwargs):
            Executes the layer by running its nodes in
            parallel with the provided arguments.

        __repr__():
            Returns a string representation of the layer,
              including its ID and name.
    """

    def __init__(
        self,
        nodes: Union[List[Base], Tuple[Base], Dict[str, Base]],
        name: Optional[str] = None,
        on_error: str = "raise",
    ) -> None:
        """Initialize a Layer instance.

        Args:
            nodes (Union[List[Base], Tuple[Base], Dict[str, Base]]): The nodes
                to be included in the layer.
                Must not contain other `Layer` instances.
            name (Optional[str]): An optional name for the layer.
                If not provided, a name will be generated.
            on_error (str): ``"raise"`` (default) stops at the first
                failure; ``"collect"`` lets the other nodes finish and puts the
                exception in place of the result of the node that failed.

        Raises:
            AssertionError: If any of the nodes are instances of `Layer`.
            ValueError: If ``on_error`` is not ``"raise"`` or ``"collect"``.
        """
        if on_error not in ("raise", "collect"):
            raise ValueError("on_error must be 'raise' or 'collect'")
        self.on_error = on_error
        members = nodes.values() if isinstance(nodes, dict) else nodes
        assert not any(
            isinstance(member, Layer) for member in members
        ), "Layers cannot contain other Layers"
        assert len(nodes) > 1, "There must be at least two nodes"
        _check_input_node(nodes)
        nodes = _reset_id(nodes)
        self._nodes = nodes
        if name is not None:
            self.name = name
        else:
            self.name = "Layer"
        self._is_dict = isinstance(nodes, dict)
        self.id = self.name + str(next(counter))
        self._executor: Optional[ThreadPoolExecutor] = None
        self._executor_lock = threading.Lock()

    def _get_executor(self) -> ThreadPoolExecutor:
        """Return the layer's thread pool, creating it on first use.

        The pool is created once per layer and reused by every call,
        instead of starting new threads on each execution. The calling
        thread runs the first node itself, so the pool needs one worker
        less than the number of nodes.
        """
        if self._executor is None:
            with self._executor_lock:
                if self._executor is None:
                    self._executor = ThreadPoolExecutor(
                        max_workers=max(len(self._nodes) - 1, 1),
                        thread_name_prefix=f"streamgraph-{self.id}",
                    )
        assert self._executor is not None
        return self._executor

    def _clone(self: _L) -> _L:
        """Return a copy of the layer with its own (lazy) thread pool."""
        clone = super()._clone()
        clone._executor = None
        clone._executor_lock = threading.Lock()
        return clone

    def __getstate__(self) -> Dict[str, Any]:
        """Drop the thread pool and lock when copying or pickling."""
        state = self.__dict__.copy()
        state["_executor"] = None
        state.pop("_executor_lock", None)
        return state

    def __setstate__(self, state: Dict[str, Any]) -> None:
        """Restore a layer from its pickled state."""
        self.__dict__.update(state)
        self._executor_lock = threading.Lock()

    def add_node(self, other, before: bool) -> "Chain":
        """Add a node to the chain, either before or after the current layer.

        Args:
            other (Base): The node to be added to the chain.
            before (bool): If True, the node is added before the current layer.

        Returns:
            Base: A new chain instance with the added node.
        """
        _check_input_node(other)
        other = _convert_parallel_node(other)
        if before:
            chain = Chain(nodes=[other, self])
        else:
            chain = Chain(nodes=[self, other])
        return chain

    def _members(self) -> List[Base]:
        """Return the nodes of the layer in order."""
        if self._is_dict:
            return list(self._nodes.values())
        return list(self._nodes)

    def _guarded(self, member: Base, *args: Any, **kwargs: Any) -> Any:
        """Run a member, returning its exception when collecting errors."""
        try:
            return member(*args, **kwargs)
        except Exception as exc:
            if self.on_error == "collect":
                return exc
            raise

    async def _guarded_async(
        self, member: Base, *args: Any, **kwargs: Any
    ) -> Any:
        """Await a member, returning its exception when collecting."""
        try:
            return await member.acall(*args, **kwargs)
        except Exception as exc:
            if self.on_error == "collect":
                return exc
            raise

    def _collect(self, output: List[Any]) -> Any:
        """Shape the outputs as a list or a dict like the nodes."""
        if self._is_dict:
            return dict(zip(self._nodes.keys(), output))
        return output

    def __call__(self, *args, **kwargs) -> Any:
        """Execute the layer by running its nodes in parallel threads.

        Args:
            *args: Positional arguments to pass to each node.
            **kwargs: Keyword arguments to pass to each node.

        Returns:
            Any: A dictionary or list of the outputs from
            each node in the layer, depending on how nodes are stored.
        """
        with _span(self, args, kwargs) as span:
            try:
                logger.info(
                    "Start Layer",
                    extra={"id": self.id, "name_class": self.name},
                )
                members = self._members()
                executor = self._get_executor()
                futures = [
                    executor.submit(
                        contextvars.copy_context().run,
                        self._guarded,
                        member,
                        *args,
                        **kwargs,
                    )
                    for member in members[1:]
                ]
                try:
                    first = self._guarded(members[0], *args, **kwargs)
                except BaseException:
                    for future in futures:
                        future.cancel()
                    raise
                output = [first] + [future.result() for future in futures]
                logger.info(
                    "End Layer",
                    extra={"id": self.id, "name_class": self.name},
                )
                return _record_output(span, self._collect(output))
            except Exception as e:
                _record_failure(e, self)
                raise

    async def acall(self, *args, **kwargs) -> Any:
        """Execute the layer's nodes concurrently with asyncio.

        Args:
            *args: Positional arguments to pass to each node.
            **kwargs: Keyword arguments to pass to each node.

        Returns:
            Any: A dictionary or list of the outputs.
        """
        with _span(self, args, kwargs) as span:
            try:
                logger.info(
                    "Start Layer",
                    extra={"id": self.id, "name_class": self.name},
                )
                output = await asyncio.gather(
                    *(
                        self._guarded_async(m, *args, **kwargs)
                        for m in self._members()
                    )
                )
                logger.info(
                    "End Layer",
                    extra={"id": self.id, "name_class": self.name},
                )
                return _record_output(span, self._collect(list(output)))
            except Exception as e:
                _record_failure(e, self)
                raise

    def __repr__(self) -> str:
        """Return a string representation of the layer.

        Returns:
            str: A JSON string representing the layer's ID and name.
        """
        json_repr = json.dumps({"id": self.id, "name": self.name})
        return f"Layer({json_repr})"


class Node(Base):
    """A class representing a node in a chain.

    This class wraps a function into a node,
    allowing it to be used in a chain of operations.
    It stores information about the function,
    including its arguments, name, and description.

    Attributes:
        positional_or_keyword (bool): Indicates whether the function
            accepts positional or keyword arguments.
        name (str): The name of the function.
        description (str): The documentation string of the function.
        args (List[str]): A list of argument names required by the function.
        func (Callable): The callable function associated with the node.
        id (str): A unique identifier for the node.

    Methods:
        __init__(func):
            Initializes a Node instance with a callable function.

        add_node(other, before):
            Adds a node to the chain either before or after the current node.

        __call__(*args, **kwargs):
            Executes the function associated with the node
            with the provided arguments.

        __repr__():
            Returns a string representation of the node, including its
            ID, arguments, name, and description.
    """

    def __init__(
        self,
        func: Callable,
        *,
        retries: int = 0,
        backoff: float = 0.0,
        timeout: Optional[float] = None,
        cache: Union[bool, int] = False,
        retry_on: Union[
            Type[BaseException], Tuple[Type[BaseException], ...]
        ] = Exception,
    ) -> None:
        """Initialize a Node instance.

        Args:
            func (Callable): The function to be wrapped into a node.
            retries (int): Extra attempts after a failure.
            backoff (float): Seconds before the first retry, then doubled.
            timeout (Optional[float]): Seconds allowed for each attempt.
            cache (Union[bool, int]): Remember results by arguments
                (``True`` keeps 128, an int sets the size).
            retry_on: Exception class or tuple that triggers a retry.

        Raises:
            ValueError: If ``retries``, ``backoff`` or ``timeout`` are out
                of range.

        Attributes:
            positional_or_keyword (bool): Whether the function
                accepts positional or keyword arguments.
            name (str): The name of the function.
            description (str): The documentation string of the function.
            args (List[str]): The list of argument names required
                by the function.
            func (Callable): The callable function associated with the node.
            id (str): A unique identifier for the node.
        """
        self.positional_or_keyword = _is_positional_or_keyword(func)
        self.name = func.__name__.replace(">", "").replace("<", "")
        self.description = _get_docs(func)
        self.args = _get_args(func)
        self.func = func
        self.is_async = _is_async_callable(func)
        self.id = self.name + str(next(counter))
        self._node_type = "Node"
        if retries < 0 or backoff < 0:
            raise ValueError("retries and backoff must not be negative")
        if timeout is not None and timeout <= 0:
            raise ValueError("timeout must be positive")
        self.retries = retries
        self.backoff = backoff
        self.timeout = timeout
        self.retry_on = (
            tuple(retry_on) if isinstance(retry_on, tuple) else (retry_on,)
        )
        self._cache_size = (
            128 if cache is True else 0 if cache is False else int(cache)
        )
        self._cache: "OrderedDict[Any, Any]" = OrderedDict()
        self._cache_lock = threading.Lock()

    def __getstate__(self) -> Dict[str, Any]:
        """Drop the cache and its lock when copying or pickling."""
        state = self.__dict__.copy()
        state["_cache"] = OrderedDict()
        state.pop("_cache_lock", None)
        return state

    def __setstate__(self, state: Dict[str, Any]) -> None:
        """Restore a node with an empty cache."""
        self.__dict__.update(state)
        self._cache_lock = threading.Lock()

    def cache_clear(self) -> None:
        """Forget every cached result."""
        with self._cache_lock:
            self._cache.clear()

    def _cache_key(self, args: tuple, kwargs: dict) -> Any:
        """Return a hashable key for the arguments, or None."""
        if not self._cache_size:
            return None
        key = (args, tuple(sorted(kwargs.items())))
        try:
            hash(key)
        except TypeError:
            return None
        return key

    def _cache_lookup(self, key: Any) -> Tuple[bool, Any]:
        """Return ``(found, value)`` and mark the entry as recent."""
        with self._cache_lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                return True, self._cache[key]
        return False, None

    def _cache_store(self, key: Any, value: Any) -> None:
        """Remember a result, dropping the oldest when full."""
        with self._cache_lock:
            self._cache[key] = value
            self._cache.move_to_end(key)
            while len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)

    def _retry_delay(self, attempt: int, exc: BaseException) -> float:
        """Log a failed attempt and return the seconds to wait."""
        logger.warning(
            "Retry Node",
            extra={
                "id": self.id,
                "name_class": self.name,
                "attempt": attempt + 1,
                "max_attempts": self.retries + 1,
                "error_type": type(exc).__name__,
            },
        )
        return self.backoff * (2**attempt)

    def _run_sync(self, call_args: tuple, call_kwargs: dict) -> Any:
        """Call the function with timeout and retries."""

        def attempt() -> Any:
            return _resolve(self.func(*call_args, **call_kwargs))

        for number in range(self.retries + 1):
            try:
                if self.timeout is None:
                    return attempt()
                return _run_with_timeout(attempt, self.timeout, self.name)
            except self.retry_on as exc:
                if number == self.retries:
                    raise
                delay = self._retry_delay(number, exc)
                if delay:
                    time.sleep(delay)

    async def _run_async(self, call_args: tuple, call_kwargs: dict) -> Any:
        """Await the function with timeout and retries."""

        async def attempt() -> Any:
            native = getattr(self.func, "__streamgraph_acall__", None)
            if native is not None:
                return await native(*call_args, **call_kwargs)
            if self.is_async:
                return await self.func(*call_args, **call_kwargs)
            result = await asyncio.to_thread(
                self.func, *call_args, **call_kwargs
            )
            if inspect.isawaitable(result):
                result = await result
            return result

        for number in range(self.retries + 1):
            try:
                if self.timeout is None:
                    return await attempt()
                return await _await_with_timeout(
                    attempt(), self.timeout, self.name
                )
            except self.retry_on as exc:
                if number == self.retries:
                    raise
                delay = self._retry_delay(number, exc)
                if delay:
                    await asyncio.sleep(delay)

    def add_node(self, other, before: bool) -> "Chain":
        """Add a node to the chain.

        Args:
            other (Base): The node to be added to the chain.
            before (bool): If True, the node is added before the current node.

        Returns:
            Base: A new chain instance with the added node.
        """
        _check_input_node(other)
        other = _convert_parallel_node(other)
        if before:
            chain = Chain(nodes=[other, self])
        else:
            chain = Chain(nodes=[self, other])
        return chain

    def _bind(self, args: tuple, kwargs: dict) -> Tuple[tuple, dict]:
        """Select the arguments the wrapped function accepts."""
        if not self.positional_or_keyword:
            return (), _input_args(args, kwargs, node_args=self.args)
        return args, kwargs

    def __call__(self, *args, **kwargs) -> Any:
        """Execute the node's function with the provided arguments.

        Arguments the function does not declare are dropped. An ``async``
        function is run to completion with ``asyncio.run`` when no event
        loop is running; inside a loop, use ``await node.acall(...)``.

        Args:
            *args: Positional arguments to pass to the function.
            **kwargs: Keyword arguments to pass to the function.

        Returns:
            Any: The result of the function execution.
        """
        with _span(self, args, kwargs) as span:
            try:
                logger.debug(
                    "Start Node",
                    extra={"id": self.id, "name_class": self.name},
                )
                call_args, call_kwargs = self._bind(args, kwargs)
                key = self._cache_key(call_args, call_kwargs)
                if key is not None:
                    found, result = self._cache_lookup(key)
                    if found:
                        return _record_output(span, result)
                result = self._run_sync(call_args, call_kwargs)
                if key is not None:
                    self._cache_store(key, result)
                logger.debug(
                    "End Node",
                    extra={"id": self.id, "name_class": self.name},
                )
                return _record_output(span, result)
            except Exception as e:
                _record_failure(e, self)
                raise

    async def acall(self, *args, **kwargs) -> Any:
        """Execute the node asynchronously.

        ``async`` functions are awaited; regular functions run in a worker
        thread so they cannot block the event loop. A function can offer
        its own async version as ``func.__streamgraph_acall__``.

        Args:
            *args: Positional arguments to pass to the function.
            **kwargs: Keyword arguments to pass to the function.

        Returns:
            Any: The result of the function execution.
        """
        with _span(self, args, kwargs) as span:
            try:
                logger.debug(
                    "Start Node",
                    extra={"id": self.id, "name_class": self.name},
                )
                call_args, call_kwargs = self._bind(args, kwargs)
                key = self._cache_key(call_args, call_kwargs)
                if key is not None:
                    found, result = self._cache_lookup(key)
                    if found:
                        return _record_output(span, result)
                result = await self._run_async(call_args, call_kwargs)
                if key is not None:
                    self._cache_store(key, result)
                logger.debug(
                    "End Node",
                    extra={"id": self.id, "name_class": self.name},
                )
                return _record_output(span, result)
            except Exception as e:
                _record_failure(e, self)
                raise

    def __repr__(self) -> str:
        """Return a string representation of the node.

        Returns:
            str: A JSON string representing the node's
            ID, arguments, name, and description.
        """
        json_repr = json.dumps(
            {
                "id": self.id,
                "args": self.args,
                "name": self.name,
                "description": self.description,
            }
        )
        return f"{self._node_type}({json_repr})"
