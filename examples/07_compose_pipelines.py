"""Build pipelines from JSON descriptions (what an AI sends over MCP).

Every construct of the library appears here: names, sequence, parallel
(list and dict, with ``on_error``), if and loop, nested.

Run it with ``uv run python examples/07_compose_pipelines.py``.
"""

from streamgraph import Toolkit, ToolInputError, node
from streamgraph.compose import PIPELINE_SYNTAX, build_pipeline


@node()
def add_one(x: int) -> int:
    """Add one."""
    return x + 1


@node()
def double(x: int) -> int:
    """Double."""
    return x * 2


@node()
def is_big(x: int) -> bool:
    """Say if x is above 10."""
    return x > 10


@node()
def flaky(x: int) -> int:
    """Fail every time."""
    raise RuntimeError("down")


kit = Toolkit([add_one, double, is_big, flaky])

EXAMPLES = {
    "a tool": "double",
    "sequence": {"sequence": ["add_one", "double"]},
    "parallel list": {"parallel": ["add_one", "double"]},
    "parallel dict": {"parallel": {"inc": "add_one", "twice": "double"}},
    "parallel, collect errors": {
        "parallel": ["double", "flaky"],
        "on_error": "collect",
    },
    "if": {"if": "is_big", "then": "add_one", "else": "double"},
    "loop": {"loop": "double", "until": "is_big", "max_iterations": 10},
    "nested": {
        "sequence": [
            "add_one",
            {"loop": "double", "until": "is_big"},
            {"if": "is_big", "then": "add_one", "else": "double"},
        ]
    },
}

if __name__ == "__main__":
    print(PIPELINE_SYNTAX, "\n")
    for title, spec in EXAMPLES.items():
        print(f"{title:26} {build_pipeline(spec, kit)(3)}")

    # Mistakes come back as messages a model can act on.
    for bad in ("missing", {"parallel": ["double"]}, {"loop": "double"}):
        try:
            build_pipeline(bad, kit)
        except ToolInputError as exc:
            print("error:", exc)
