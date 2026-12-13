"""Tests for claude_node with a fake Anthropic client (no network)."""

import dataclasses
import json
from types import SimpleNamespace

import pytest

from streamgraph import node
from streamgraph.llm import LLMRefusalError, claude_node
from streamgraph.schema import input_schema


class FakeMessages:
    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []

    def create(self, **params):
        self.requests.append(params)
        text, stop = self.replies.pop(0)
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=text)],
            stop_reason=stop,
            stop_details=SimpleNamespace(
                category="cyber", explanation="Declined."
            ),
        )


class FakeClient:
    def __init__(self, *replies):
        self.messages = FakeMessages(replies)
        self.beta = SimpleNamespace(messages=self.messages)


def test_prompt_fields_become_parameters():
    """Template fields are the node's arguments and schema."""
    fake = FakeClient(("Ciao", "end_turn"))
    translate = claude_node(
        "Translate {text} into {language}",
        name="translate",
        description="Translate a text.",
        client=fake,
    )
    assert translate.args == ["text", "language"]
    schema = input_schema(translate)
    assert schema["required"] == ["text", "language"]
    assert schema["properties"]["text"]["type"] == "string"
    assert translate("Hello", "Italian") == "Ciao"
    request = fake.messages.requests[0]
    assert request["model"] == "claude-opus-5-5"
    assert request["messages"][0]["content"] == (
        "Translate Hello into Italian"
    )
    assert request["fallbacks"] == "default"
    assert request["betas"] == ["server-side-fallback-2026-07-01"]


def test_chain_with_llm_node():
    """An LLM node receives the previous node's output."""
    fake = FakeClient(("short", "end_turn"))

    @node()
    def clean(raw):
        return raw.strip()

    summarize = claude_node("Summarize: {text}", client=fake, fallbacks=None)
    assert (clean >> summarize)("  long text  ") == "short"
    request = fake.messages.requests[0]
    assert request["messages"][0]["content"] == "Summarize: long text"
    assert "fallbacks" not in request


def test_structured_output_from_dataclass():
    """A dataclass output becomes a strict JSON schema and parsed JSON."""

    @dataclasses.dataclass
    class Person:
        name: str
        age: int

    fake = FakeClient((json.dumps({"name": "Ada", "age": 36}), "end_turn"))
    extract = claude_node(
        "Extract the person: {text}",
        output_schema=Person,
        effort="low",
        client=fake,
    )
    assert extract("Ada, 36") == {"name": "Ada", "age": 36}
    config = fake.messages.requests[0]["output_config"]
    assert config["effort"] == "low"
    assert config["format"]["type"] == "json_schema"
    assert config["format"]["schema"]["additionalProperties"] is False
    assert config["format"]["schema"]["required"] == ["name", "age"]


def test_refusal_raises():
    """A refusal stop reason raises LLMRefusalError."""
    fake = FakeClient(("", "refusal"))
    ask = claude_node("{q}", client=fake)
    with pytest.raises(LLMRefusalError) as info:
        ask("?")
    assert info.value.category == "cyber"


def test_positional_fields_rejected():
    """Unnamed template fields are not allowed."""
    with pytest.raises(ValueError):
        claude_node("Hello {}")
