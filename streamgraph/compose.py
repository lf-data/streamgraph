"""Build pipelines from a JSON description.

This lets a model (or any client that speaks JSON) assemble chains from
nodes that are already registered in a `Toolkit`, without writing Python.
A pipeline description is one of:

* ``"name"``: a registered node or chain.
* ``{"sequence": [p1, p2, ...]}``: run the steps one after the other; the
  result of each step is the input of the next one.
* ``{"parallel": [p1, p2, ...]}`` or ``{"parallel": {"a": p1, "b": p2}}``:
  run the steps at the same time on the same input and collect the results
  in a list or a dict. ``"on_error": "collect"`` keeps going when one fails.
* ``{"if": "check", "then": p1, "else": p2}``: ``check`` is a registered
  node that returns true or false.
* ``{"loop": p, "until": "check", "max_iterations": 10}``: repeat ``p``,
  feeding it its own result, until the registered node ``check`` returns
  true for the result.

Functions:
    build_pipeline(spec, toolkit): Turn a description into a chain.
    PIPELINE_SYNTAX: A short description of the format for prompts.
"""

from typing import Any, Dict, List

from .components import Base, Chain, Layer, Node
from .conditional_nodes import IfNode, LoopNode
from .schema import Toolkit, ToolInputError

__all__ = ["build_pipeline", "PIPELINE_SYNTAX", "PIPELINE_SCHEMA"]

MAX_DEPTH = 8
MAX_LOOP_ITERATIONS = 100
DEFAULT_LOOP_ITERATIONS = 10

PIPELINE_SYNTAX = (
    'A pipeline is a registered tool name, such as "clean_text", or one '
    "of: "
    '{"sequence": [p1, p2, ...]} runs the steps in order, each one '
    "receiving the result of the previous one (a dict result is spread "
    "into named arguments, a list into positional ones); "
    '{"parallel": [p1, p2]} or {"parallel": {"a": p1, "b": p2}} runs the '
    "steps on the same input at the same time and returns a list or a dict "
    '(add "on_error": "collect" to keep going when a step fails); '
    '{"if": "check", "then": p1, "else": p2} runs p1 or p2 depending on '
    "the registered node check, which must return true or false; "
    '{"loop": p, "until": "check", "max_iterations": 10} repeats p on its '
    "own result until the registered node check returns true. Steps can "
    "be nested."
)

# A permissive JSON Schema: the real validation happens in build_pipeline,
# whose error messages are more useful to a model than a schema mismatch.
PIPELINE_SCHEMA: Dict[str, Any] = {
    "description": PIPELINE_SYNTAX,
    "anyOf": [{"type": "string"}, {"type": "object"}],
}


def _lookup(toolkit: Toolkit, name: Any) -> Base:
    """Return the registered node or chain called ``name``."""
    if not isinstance(name, str):
        raise ToolInputError(
            f"Expected a tool name or a pipeline object, got {name!r}"
        )
    try:
        return toolkit[name].target
    except KeyError:
        available = ", ".join(tool.name for tool in toolkit)
        raise ToolInputError(
            f"Unknown tool {name!r}; available: {available}"
        ) from None


def _condition(toolkit: Toolkit, name: Any, keyword: str) -> Any:
    """Return the function of a registered node used as a condition."""
    target = _lookup(toolkit, name)
    is_plain = isinstance(target, Node) and not isinstance(
        target, (IfNode, LoopNode)
    )
    if not is_plain:
        raise ToolInputError(
            f"'{keyword}' must name a single registered node that returns "
            f"true or false, but {name!r} is a chain or a conditional node"
        )
    return target.func  # type: ignore[attr-defined]


def _steps(spec: Any, key: str) -> List[Any]:
    """Return the list of steps of a ``sequence`` or ``parallel``."""
    if not isinstance(spec, (list, tuple)) or len(spec) < 1:
        raise ToolInputError(f"'{key}' needs a non-empty list of pipelines")
    return list(spec)


def _build(spec: Any, toolkit: Toolkit, depth: int) -> Base:
    """Build one pipeline, ``depth`` levels below the top."""
    if depth > MAX_DEPTH:
        raise ToolInputError(f"Pipeline nested deeper than {MAX_DEPTH} levels")
    if isinstance(spec, str):
        return _lookup(toolkit, spec)
    if not isinstance(spec, dict):
        raise ToolInputError(
            f"Expected a tool name or a pipeline object, got {spec!r}"
        )

    def child(item: Any) -> Base:
        return _build(item, toolkit, depth + 1)

    allowed: Dict[str, set] = {
        "sequence": {"sequence"},
        "parallel": {"parallel", "on_error"},
        "if": {"if", "then", "else"},
        "loop": {"loop", "until", "max_iterations"},
    }
    kinds = [kind for kind in allowed if kind in spec]
    if len(kinds) != 1:
        raise ToolInputError(
            "A pipeline object needs exactly one of 'sequence', 'parallel', "
            f"'if' or 'loop'; got keys: {', '.join(spec) or 'none'}"
        )
    kind = kinds[0]
    extra = set(spec) - allowed[kind]
    if extra:
        raise ToolInputError(
            f"Unexpected keys in '{kind}': {', '.join(sorted(extra))}"
        )

    if kind == "sequence":
        built = [child(item) for item in _steps(spec["sequence"], kind)]
        return built[0] if len(built) == 1 else Chain(built)

    if kind == "parallel":
        members = spec["parallel"]
        on_error = spec.get("on_error", "raise")
        if on_error not in ("raise", "collect"):
            raise ToolInputError("'on_error' must be 'raise' or 'collect'")
        if isinstance(members, dict):
            if not members:
                raise ToolInputError("'parallel' needs at least one step")
            built_members: Any = {k: child(v) for k, v in members.items()}
        else:
            built_members = [child(v) for v in _steps(members, kind)]
        if len(built_members) == 1:
            raise ToolInputError("'parallel' needs at least two steps")
        if any(
            isinstance(m, Layer)
            for m in (
                built_members.values()
                if isinstance(built_members, dict)
                else built_members
            )
        ):
            raise ToolInputError("A 'parallel' cannot contain another one")
        return Layer(built_members, on_error=on_error)

    if kind == "if":
        for key in ("then", "else"):
            if key not in spec:
                raise ToolInputError("'if' needs both 'then' and 'else'")
        return IfNode(
            _condition(toolkit, spec["if"], "if"),
            true_node=child(spec["then"]),
            false_node=child(spec["else"]),
        )

    if "until" not in spec:
        raise ToolInputError("'loop' needs 'until': the name of a check node")
    limit = spec.get("max_iterations", DEFAULT_LOOP_ITERATIONS)
    if (
        isinstance(limit, bool)
        or not isinstance(limit, int)
        or not 1 <= limit <= MAX_LOOP_ITERATIONS
    ):
        raise ToolInputError(
            f"'max_iterations' must be an integer from 1 to "
            f"{MAX_LOOP_ITERATIONS}"
        )
    return LoopNode(
        _condition(toolkit, spec["until"], "until"),
        loop_node=child(spec["loop"]),
        max_iterations=limit,
    )


def build_pipeline(spec: Any, toolkit: Toolkit) -> Base:
    """Build a node or chain from a JSON-like description.

    Args:
        spec (Any): The description (see the module documentation).
        toolkit (Toolkit): Where the named nodes and chains are looked up.

    Returns:
        Base: The node, chain or layer. Wrap it in a `Tool` with a name to
        add it to a toolkit.

    Raises:
        ToolInputError: If the description is invalid or names something
            that is not in the toolkit.
    """
    try:
        return _build(spec, toolkit, 0)
    except (AssertionError, TypeError) as exc:
        raise ToolInputError(f"Cannot build the pipeline: {exc}") from exc
