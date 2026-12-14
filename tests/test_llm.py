"""Tests for llm_node with fake LangChain chat models (no network)."""

import asyncio
import dataclasses

import pytest

pytest.importorskip("langchain_core")

from langchain_core.language_models.fake_chat_models import (  # noqa: E402
    FakeListChatModel,
)
from langchain_core.messages import AIMessage  # noqa: E402

from streamgraph import node  # noqa: E402
from streamgraph.llm import (  # noqa: E402
    LLMRefusalError,
    claude_node,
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


def test_string_model_is_lazy_and_claude_alias():
    """String models are created on first call; claude_node is an alias."""
    lazy = claude_node("Hi {name}", name="greet")
    assert lazy.name == "greet"
    assert "anthropic:claude-opus-5-5" in lazy.as_tool().description


def test_invalid_arguments():
    """Unnamed fields and kwargs with model objects are rejected."""
    with pytest.raises(ValueError):
        llm_node("Hello {}")
    with pytest.raises(ValueError):
        llm_node("{a}", FakeListChatModel(responses=["x"]), temperature=0)
