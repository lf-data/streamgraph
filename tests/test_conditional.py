"""Tests for IfNode and LoopNode."""

import pytest

from streamgraph import IfNode, LoopNode, ifnode, loopnode, node


@node()
def inc(x):
    """Increment a number."""
    return x + 1


@node()
def double(x):
    """Double a number."""
    return x * 2


@node()
def positive():
    """Return a label."""
    return "positive"


@node()
def negative():
    """Return a label."""
    return "negative"


@ifnode(true_node=positive, false_node=negative)
def check(x):
    """Check the sign."""
    return x > 0


def test_ifnode_branches():
    """The branch is chosen by the condition."""
    assert isinstance(check, IfNode)
    assert check(1) == "positive"
    assert check(-1) == "negative"


def test_ifnode_in_chain():
    """Conditional nodes compose with `>>`."""
    assert (inc >> check)(-5) == "negative"
    assert (inc >> check)(0) == "positive"


def test_ifnode_requires_bool():
    """A non-boolean condition is an error."""

    @ifnode(true_node=positive, false_node=negative)
    def bad(x):
        return x

    with pytest.raises(AssertionError):
        bad(1)


def test_ifnode_with_chain_branches():
    """Branches can be whole chains."""

    @ifnode(true_node=inc >> double, false_node=double >> inc)
    def even(x):
        return x % 2 == 0

    assert even(2) == 6
    assert even(3) == 7


def test_loopnode():
    """A loop runs until the condition is true."""

    @loopnode(loop_node=double)
    def big(x):
        return x >= 100

    assert isinstance(big, LoopNode)
    assert big(3) == 192
    assert (inc >> big)(2) == 192


def test_loopnode_with_chain():
    """A loop body can be a chain."""

    @loopnode(loop_node=inc >> double)
    def big(x):
        return x > 20

    assert big(0) == 30


def test_show_with_conditionals():
    """Mermaid output includes conditional nodes."""

    @loopnode(loop_node=inc >> double)
    def big(x):
        return x > 20

    text = (inc >> big >> check).show()
    assert "diamond_loop" in text and "diamond" in text
