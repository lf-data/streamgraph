"""Live tests: `llm_node` with real models (costs a few tokens)."""

import asyncio
import dataclasses

from streamgraph import node
from streamgraph.llm import llm_node


@node()
def add(a: int, b: int) -> int:
    """Add two integers."""
    return a + b


@node()
def secret_code(user: str) -> str:
    """Return the secret access code of a user."""
    return f"{user}-4721"


@dataclasses.dataclass
class Sum:
    """The result of a calculation."""

    total: int


def test_plain_text(model):
    ask = llm_node(
        "Reply with only the word 'pong' if I say {word}.",
        model,
    )
    assert "pong" in ask("ping").lower()


def test_structured_output(model):
    extract = llm_node(
        "Extract the sum from: {text}",
        model,
        output_schema=Sum,
    )
    assert extract("The total is 42.") == {"total": 42}


def test_tool_call(model):
    ask = llm_node(
        "What is the access code of the user {user}? Use the tools.",
        model,
        tools=[secret_code],
    )
    assert "4721" in ask("ada")


def test_tools_and_structured_output_together(model):
    ask = llm_node(
        "Use the add tool to compute {a} + {b}.",
        model,
        tools=[add],
        output_schema=Sum,
    )
    assert ask("1234", "4321") == {"total": 5555}


def test_chain_tool_and_async(model):
    @node()
    def double(x: int) -> int:
        """Double a number."""
        return x * 2

    calc = (add >> double) | "add_then_double"
    ask = llm_node(
        "Use add_then_double with a={a} and b={b}. Answer with the number.",
        model,
        tools=[calc],
    )
    assert "10" in asyncio.run(ask.acall("2", "3"))
