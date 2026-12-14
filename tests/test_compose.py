"""Tests for building pipelines from JSON descriptions."""

import pytest

from streamgraph import Toolkit, ToolInputError, node
from streamgraph.compose import build_pipeline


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
def is_even(x: int) -> bool:
    """Say if x is even."""
    return x % 2 == 0


@node()
def boom(x: int) -> int:
    """Fail every time."""
    raise RuntimeError("boom")


kit = Toolkit([add_one, double, is_big, is_even, boom])


def build(spec):
    return build_pipeline(spec, kit)


def test_name_and_sequence():
    assert build("double")(4) == 8
    assert build({"sequence": ["add_one", "double"]})(4) == 10
    assert build({"sequence": ["double"]})(4) == 8


def test_parallel_list_and_dict():
    assert build({"parallel": ["add_one", "double"]})(3) == [4, 6]
    result = build({"parallel": {"a": "add_one", "b": "double"}})(3)
    assert result == {"a": 4, "b": 6}


def test_parallel_collect_errors():
    result = build({"parallel": ["double", "boom"], "on_error": "collect"})(2)
    assert result[0] == 4
    assert isinstance(result[1], RuntimeError)


def test_if_and_loop_nested():
    branch = {"if": "is_big", "then": "add_one", "else": "double"}
    assert build(branch)(20) == 21
    assert build(branch)(4) == 8
    loop = {"loop": "double", "until": "is_big", "max_iterations": 10}
    assert build(loop)(3) == 12
    nested = {"sequence": ["add_one", {"loop": "double", "until": "is_big"}]}
    assert build(nested)(2) == 12


def test_loop_limit_is_enforced():
    loop = {"loop": "add_one", "until": "is_big", "max_iterations": 2}
    with pytest.raises(RuntimeError):
        build(loop)(0)


@pytest.mark.parametrize(
    "spec, message",
    [
        ("missing", "Unknown tool 'missing'"),
        (3, "Expected a tool name"),
        ({}, "exactly one of"),
        ({"sequence": ["double"], "loop": "double"}, "exactly one of"),
        ({"sequence": []}, "non-empty"),
        ({"parallel": ["double"]}, "at least two"),
        ({"parallel": ["double", "add_one"], "x": 1}, "Unexpected keys"),
        (
            {"parallel": ["double", {"parallel": ["add_one", "double"]}]},
            "another",
        ),
        ({"if": "is_big", "then": "double"}, "'then' and 'else'"),
        (
            {
                "if": {"sequence": ["double", "add_one"]},
                "then": "a",
                "else": "b",
            },
            "tool name",
        ),
        ({"loop": "double"}, "'until'"),
        (
            {"loop": "double", "until": "is_big", "max_iterations": 0},
            "integer",
        ),
        (
            {"loop": "double", "until": "is_big", "max_iterations": 10**6},
            "integer",
        ),
    ],
)
def test_invalid_descriptions(spec, message):
    with pytest.raises(ToolInputError, match=message):
        build(spec)


def test_depth_limit():
    spec = "double"
    for _ in range(20):
        spec = {"sequence": [spec]}
    with pytest.raises(ToolInputError, match="deeper"):
        build(spec)


def test_condition_must_be_a_single_node():
    chain = (add_one >> double) | "chain"
    other = Toolkit([chain, double])
    with pytest.raises(ToolInputError, match="single registered node"):
        build_pipeline(
            {"if": "chain", "then": "double", "else": "double"}, other
        )
