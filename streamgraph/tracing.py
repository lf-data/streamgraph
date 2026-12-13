"""Lightweight execution tracing for chains.

Wrap any execution in ``with streamgraph.trace() as t:`` to record one
span per node, chain and layer: name, kind, parent, duration, error and,
optionally, inputs and outputs. Spans follow the call into layer worker
threads and async tasks. When no trace is active the cost is a single
context-variable lookup per call.

Example:
    >>> with trace() as t:
    ...     chain(10)
    >>> print(t.summary())
    >>> t.to_dict()  # JSON-compatible, for logs or an LLM to inspect

Classes:
    Span: One recorded execution.
    Trace: The collection of spans of a traced execution.

Functions:
    trace(capture_io=False): Start recording spans.
"""

import itertools
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Dict, Iterator, List, Optional

__all__ = ["Span", "Trace", "trace"]

_TRACE: ContextVar[Optional["Trace"]] = ContextVar(
    "streamgraph_trace", default=None
)
_PARENT: ContextVar[Optional[int]] = ContextVar(
    "streamgraph_parent_span", default=None
)


class Span:
    """One execution of a node, chain or layer.

    Attributes:
        span_id (int): Sequential ID within the trace.
        parent_id (Optional[int]): The enclosing span, if any.
        name (str): The node or chain name.
        node_id (str): The unique ID of the node instance.
        kind (str): ``Node``, ``Chain``, ``Layer``, ``IfNode``...
        start (float): Start time (``time.perf_counter``).
        end (Optional[float]): End time.
        error (Optional[str]): ``"Type: message"`` if it raised.
        inputs (Optional[Dict[str, Any]]): Arguments, if captured.
        output (Any): Result, if captured.
    """

    __slots__ = (
        "span_id",
        "parent_id",
        "name",
        "node_id",
        "kind",
        "start",
        "end",
        "error",
        "inputs",
        "output",
    )

    def __init__(self, span_id, parent_id, name, node_id, kind) -> None:
        """Create a started span."""
        self.span_id = span_id
        self.parent_id = parent_id
        self.name = name
        self.node_id = node_id
        self.kind = kind
        self.start = time.perf_counter()
        self.end: Optional[float] = None
        self.error: Optional[str] = None
        self.inputs: Optional[Dict[str, Any]] = None
        self.output: Any = None

    @property
    def duration_ms(self) -> Optional[float]:
        """Return the duration in milliseconds, or None if running."""
        if self.end is None:
            return None
        return (self.end - self.start) * 1000

    def to_dict(self) -> Dict[str, Any]:
        """Return the span as JSON-compatible data."""
        from .schema import to_jsonable

        data = {
            "span_id": self.span_id,
            "parent_id": self.parent_id,
            "name": self.name,
            "node_id": self.node_id,
            "kind": self.kind,
            "duration_ms": (
                None
                if self.duration_ms is None
                else round(self.duration_ms, 3)
            ),
            "error": self.error,
        }
        if self.inputs is not None:
            data["inputs"] = to_jsonable(self.inputs)
            data["output"] = to_jsonable(self.output)
        return data

    def __repr__(self) -> str:
        """Return a short representation of the span."""
        return (
            f"Span({self.kind} {self.name!r}, "
            f"{self.duration_ms or 0:.3f} ms"
            + (f", error={self.error!r}" if self.error else "")
            + ")"
        )


class Trace:
    """The spans recorded while the trace was active.

    Attributes:
        spans (List[Span]): In start order.
        capture_io (bool): Whether inputs and outputs are recorded.
    """

    def __init__(self, capture_io: bool = False) -> None:
        """Create an empty trace."""
        self.capture_io = capture_io
        self.spans: List[Span] = []
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self._tokens: List[Any] = []

    def _start(self, obj: Any, args: tuple, kwargs: dict) -> Span:
        """Record the start of a span."""
        with self._lock:
            span = Span(
                next(self._ids),
                _PARENT.get(),
                getattr(obj, "name", type(obj).__name__),
                getattr(obj, "id", ""),
                getattr(obj, "_node_type", type(obj).__name__),
            )
            self.spans.append(span)
        if self.capture_io:
            span.inputs = {"args": list(args), "kwargs": dict(kwargs)}
        return span

    def __enter__(self) -> "Trace":
        """Start recording."""
        self._tokens.append((_TRACE.set(self), _PARENT.set(None)))
        return self

    def __exit__(self, *exc) -> None:
        """Stop recording."""
        trace_token, parent_token = self._tokens.pop()
        _PARENT.reset(parent_token)
        _TRACE.reset(trace_token)

    @property
    def errors(self) -> List[Span]:
        """Return the spans that raised, innermost first."""
        return sorted(
            (span for span in self.spans if span.error),
            key=lambda span: -span.span_id,
        )

    def to_dict(self) -> List[Dict[str, Any]]:
        """Return all spans as JSON-compatible data."""
        return [span.to_dict() for span in self.spans]

    def summary(self) -> str:
        """Return an indented, human-readable tree of the spans."""
        depth: Dict[Optional[int], int] = {None: -1}
        lines = []
        for span in self.spans:
            level = depth.get(span.parent_id, -1) + 1
            depth[span.span_id] = level
            line = (
                f"{'  ' * level}{span.kind} {span.name}: "
                f"{span.duration_ms or 0:.3f} ms"
            )
            if span.error:
                line += f"  !! {span.error}"
            lines.append(line)
        return "\n".join(lines)

    def __len__(self) -> int:
        """Return the number of spans."""
        return len(self.spans)


def trace(capture_io: bool = False) -> Trace:
    """Return a context manager that records spans of what runs inside.

    Args:
        capture_io (bool): Also record each span's arguments and result.
            Useful for debugging; keep it off for large data.

    Returns:
        Trace: Use it with ``with``.
    """
    return Trace(capture_io=capture_io)


@contextmanager
def _span(obj: Any, args: tuple, kwargs: dict) -> Iterator[Optional[Span]]:
    """Record a span for ``obj`` if a trace is active."""
    active = _TRACE.get()
    if active is None:
        yield None
        return
    span = active._start(obj, args, kwargs)
    token = _PARENT.set(span.span_id)
    try:
        yield span
    except BaseException as exc:
        span.error = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        span.end = time.perf_counter()
        _PARENT.reset(token)


def _record_output(span: Optional[Span], value: Any) -> Any:
    """Store a span's output when inputs and outputs are captured."""
    if span is not None and span.inputs is not None:
        span.output = value
    return value
