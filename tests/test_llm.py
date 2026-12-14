"""Tests for llm_node with fake LangChain chat models (no network)."""

import asyncio
import dataclasses

import pytest

pytest.importorskip("langchain_core")

from langchain_core.language_models.fake_chat_models import (  # noqa: E402
    FakeListChatModel,
    GenericFakeChatModel,
)
from langchain_core.messages import AIMessage  # noqa: E402

from streamgraph import node  # noqa: E402
from streamgraph.llm import (  # noqa: E402
    LLMRefusalError,
    LLMToolLoopError,
    llm_node,
)
from streamgraph.schema import input_schema  # noqa: E402


class RecordingModel(FakeListChatModel):
    """A fake chat model that remembers the prompts it received."""

    seen: list = []

    def _call(self, messages, stop=None, run_manager=None, **kwargs):
        self.seen.append([(m.type, m.content) for m in messages])
        return super()._call(messages, stop, run_manager, **kwargs)


class StructuredModel(FakeListChatModel):
    """A fake chat model with a canned structured output."""

    parsed: dict = {}
    schemas: list = []

    def with_structured_output(self, schema, include_raw=False, **kwargs):
        self.schemas.append(schema)
        from langchain_core.runnables import RunnableLambda

        return RunnableLambda(
            lambda _: {
                "raw": AIMessage(content=""),
                "parsed": self.parsed,
                "parsing_error": None,
            }
        )


def test_prompt_fields_become_parameters():
    """Template fields are the node's arguments and schema."""
    model = RecordingModel(responses=["Ciao"], seen=[])
    translate = llm_node(
        "Translate {text} into {language}",
        model,
        name="translate",
        description="Translate a text.",
        system="Be brief.",
    )
    assert translate.args == ["text", "language"]
    schema = input_schema(translate)
    assert schema["required"] == ["text", "language"]
    assert schema["properties"]["text"]["type"] == "string"
    assert translate.as_tool().description.startswith("Translate a text.")
    assert translate("Hello", "Italian") == "Ciao"
    assert model.seen[0] == [
        ("system", "Be brief."),
        ("human", "Translate Hello into Italian"),
    ]


def test_chain_with_llm_node_sync_and_async():
    """An LLM node receives the previous node's output, sync or async."""

    @node()
    def clean(raw):
        return raw.strip()

    model = RecordingModel(responses=["short", "async"], seen=[])
    chain = clean >> llm_node("Summarize: {text}", model)
    assert chain("  long text  ") == "short"
    assert model.seen[0][-1] == ("human", "Summarize: long text")
    assert asyncio.run(chain.acall(" x ")) == "async"


def test_structured_output_from_dataclass():
    """A dataclass output becomes a JSON schema and plain data."""

    @dataclasses.dataclass
    class Person:
        name: str
        age: int

    model = StructuredModel(responses=["unused"], parsed={"name": "Ada"})
    model.schemas = []
    extract = llm_node("Extract: {text}", model, output_schema=Person)
    assert extract("Ada") == {"name": "Ada"}
    schema = model.schemas[0]
    assert schema["title"] == "Person"
    assert schema["required"] == ["name", "age"]


def test_refusal_raises():
    """A refusal stop reason raises LLMRefusalError."""

    class Refusing(FakeListChatModel):
        def invoke(self, *args, **kwargs):
            return AIMessage(
                content="",
                response_metadata={
                    "stop_reason": "refusal",
                    "stop_details": {"category": "cyber"},
                },
            )

    ask = llm_node("{q}", Refusing(responses=["x"]))
    with pytest.raises(LLMRefusalError) as info:
        ask("?")
    assert info.value.category == "cyber"


def test_string_model_is_lazy():
    """String models are only created on the first call."""
    lazy = llm_node("Hi {name}", "anthropic:claude-opus-5-5", name="greet")
    assert lazy.name == "greet"
    assert "anthropic:claude-opus-5-5" in lazy.as_tool().description


def test_invalid_arguments():
    """Unnamed fields and kwargs with model objects are rejected."""
    with pytest.raises(ValueError):
        llm_node("Hello {}", "openai:any-model")
    with pytest.raises(ValueError):
        llm_node("{a}", FakeListChatModel(responses=["x"]), temperature=0)


class ToolModel(GenericFakeChatModel):
    """A fake chat model that asks for tools, then answers."""

    bound: list = []
    seen: list = []

    def bind_tools(self, tools, **kwargs):
        self.bound.append([t["function"]["name"] for t in tools])
        return self

    def _generate(self, messages, *args, **kwargs):
        self.seen.append([(m.type, str(m.content)) for m in messages])
        return super()._generate(messages, *args, **kwargs)


def tool_call(name, args, call_id="1"):
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": call_id}],
    )


def test_model_calls_a_tool_and_answers():
    @node()
    def add(a: int, b: int) -> int:
        """Add two numbers."""
        return a + b

    model = ToolModel(
        messages=iter(
            [tool_call("add", {"a": 2, "b": 3}), AIMessage("It is 5")]
        ),
        bound=[],
        seen=[],
    )
    ask = llm_node("Compute: {question}", model, name="ask", tools=[add])
    assert ask("2+3") == "It is 5"
    assert model.bound == [["add"]]
    last = model.seen[-1]
    assert last[-1][0] == "tool"
    assert '"result": 5' in last[-1][1]


def test_tool_errors_are_sent_back_to_the_model():
    @node()
    def fail(x: int) -> int:
        """Fail every time."""
        raise RuntimeError("no luck")

    model = ToolModel(
        messages=iter([tool_call("fail", {"x": 1}), AIMessage("sorry")]),
        bound=[],
        seen=[],
    )
    ask = llm_node("{q}", model, tools=[fail])
    assert ask("go") == "sorry"
    assert '"ok": false' in model.seen[-1][-1][1]
    assert "no luck" in model.seen[-1][-1][1]


def test_tools_work_with_chains_and_async():
    @node()
    def double(x: int) -> int:
        """Double."""
        return x * 2

    @node()
    def plus_one(x: int) -> int:
        """Add one."""
        return x + 1

    model = ToolModel(
        messages=iter(
            [
                tool_call("calc", {"x": 4}),
                AIMessage("9"),
            ]
        ),
        bound=[],
        seen=[],
    )
    ask = llm_node(
        "{q}", model, tools=[(double >> plus_one) | "calc"], name="ask"
    )
    assert asyncio.run(ask.acall("go")) == "9"
    assert '"result": 9' in model.seen[-1][-1][1]


def test_tool_loop_stops_at_max_steps():
    @node()
    def noop(x: int) -> int:
        """Do nothing."""
        return x

    model = ToolModel(
        messages=iter(tool_call("noop", {"x": 1}, str(i)) for i in range(10)),
        bound=[],
        seen=[],
    )
    ask = llm_node("{q}", model, tools=[noop], max_steps=3)
    with pytest.raises(LLMToolLoopError):
        ask("go")
    assert len(model.seen) == 3


def test_tools_conflict_with_output_schema():
    @node()
    def noop(x: int) -> int:
        """Do nothing."""
        return x

    with pytest.raises(ValueError):
        llm_node(
            "{q}",
            ToolModel(messages=iter([])),
            tools=[noop],
            output_schema={"type": "object"},
        )
