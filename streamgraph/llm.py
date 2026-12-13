r"""Nodes that call Claude.

`claude_node` turns a prompt template into a `Node`: each ``{field}`` of
the template becomes a string parameter of the node, so it composes with
``>>`` like any other node and gets a proper tool schema.

Requires the optional dependency: ``pip install "streamgraph-python[llm]"``
(the official ``anthropic`` SDK, Python 3.10+). Credentials are read by
the SDK from the environment (``ANTHROPIC_API_KEY``, or a profile created
with ``ant auth login``).

Example:
    >>> from streamgraph.llm import claude_node
    >>> summarize = claude_node(
    ...     "Summarize in one sentence:\n\n{text}", name="summarize"
    ... )
    >>> translate = claude_node(
    ...     "Translate into Italian:\n\n{sentence}", name="translate"
    ... )
    >>> (summarize >> translate)("Long English article ...")

Classes:
    LLMRefusalError: Claude declined the request.

Functions:
    claude_node(prompt, ...): Build a node that calls Claude.
"""

import inspect
import json
import logging
import string
from typing import Any, Dict, List, Optional, Union

from .components import Node
from .schema import _type_schema

__all__ = ["claude_node", "LLMRefusalError", "DEFAULT_MODEL"]

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "claude-opus-5-5"
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LLMRefusalError(RuntimeError):
    """Claude declined the request (``stop_reason == "refusal"``).

    Attributes:
        category (Optional[str]): The refusal category, if given.
    """

    def __init__(self, message: str, category: Optional[str] = None):
        """Create the error."""
        super().__init__(message, category)
        self.category = category

    def __str__(self) -> str:
        """Return the message."""
        return str(self.args[0])


def _template_fields(prompt: str) -> List[str]:
    """Return the field names of a format string, in order, once each."""
    fields: List[str] = []
    for _, field, _, _ in string.Formatter().parse(prompt):
        if field is None:
            continue
        base = field.split(".")[0].split("[")[0]
        if not base or base.isdigit():
            raise ValueError(
                "Prompt fields must be named, like {text}: got " f"{{{field}}}"
            )
        if base not in fields:
            fields.append(base)
    return fields


def _strict_schema(schema: Dict[str, Any]) -> Dict[str, Any]:
    """Close every object schema (``additionalProperties: false``).

    Structured outputs require it; existing values are kept.
    """
    schema = dict(schema)
    if schema.get("type") == "object" or "properties" in schema:
        schema.setdefault("additionalProperties", False)
        if "properties" in schema:
            schema["properties"] = {
                key: _strict_schema(value)
                for key, value in schema["properties"].items()
            }
    if isinstance(schema.get("items"), dict):
        schema["items"] = _strict_schema(schema["items"])
    for key in ("anyOf", "oneOf", "allOf", "prefixItems"):
        if isinstance(schema.get(key), list):
            schema[key] = [_strict_schema(item) for item in schema[key]]
    for key in ("$defs", "definitions"):
        if isinstance(schema.get(key), dict):
            schema[key] = {
                name: _strict_schema(item)
                for name, item in schema[key].items()
            }
    return schema


def _output_schema(output: Any) -> Optional[Dict[str, Any]]:
    """Accept a JSON Schema dict or a type and return a strict schema."""
    if output is None:
        return None
    schema = output if isinstance(output, dict) else _type_schema(output)
    if not schema:
        raise ValueError(f"Cannot build a JSON Schema from {output!r}")
    return _strict_schema(schema)


def _response_text(response: Any) -> str:
    """Join the text blocks of a Messages API response."""
    return "".join(
        block.text
        for block in response.content
        if getattr(block, "type", None) == "text"
    )


def claude_node(
    prompt: str,
    *,
    name: Optional[str] = None,
    description: Optional[str] = None,
    model: str = DEFAULT_MODEL,
    system: Optional[str] = None,
    output_schema: Union[None, Dict[str, Any], type] = None,
    max_tokens: int = 16000,
    effort: Optional[str] = None,
    fallbacks: Union[None, str, List[Dict[str, Any]]] = "default",
    client: Any = None,
    **request_options: Any,
) -> Node:
    """Build a node that fills a prompt template and calls Claude.

    Args:
        prompt (str): A ``str.format`` template; each ``{field}`` becomes
            a string parameter of the node, in order of appearance.
        name (Optional[str]): The node name (and tool name).
            Defaults to ``"claude"``.
        description (Optional[str]): What the node does; used as the tool
            description. Defaults to a short note with the model name.
        model (str): The Claude model ID.
        system (Optional[str]): An optional system prompt.
        output_schema (Union[None, Dict[str, Any], type]): Return parsed
            JSON matching this JSON Schema (structured outputs) instead of
            text. A dataclass, TypedDict, Enum or pydantic model is
            converted to a schema.
        max_tokens (int): The maximum number of output tokens.
        effort (Optional[str]): ``"low"``, ``"medium"``, ``"high"``,
            ``"xhigh"`` or ``"max"``; None uses the model's default.
        fallbacks (Union[None, str, List[Dict[str, Any]]]): Server-side
            refusal fallbacks (beta): ``"default"`` lets the API retry a
            declined request on a suitable model; a list names the models;
            None disables them and uses the non-beta endpoint.
        client (Any): An ``anthropic.Anthropic`` client. Created on the
            first call when omitted.
        **request_options (Any): Extra Messages API parameters, passed
            through unchanged.

    Returns:
        Node: A node returning the text answer, or the parsed JSON when
        ``output_schema`` is set.

    Raises:
        LLMRefusalError: When called, if Claude declines the request.
        RuntimeError: When called, if structured output is cut off by
            ``max_tokens``.
    """
    fields = _template_fields(prompt)
    schema = _output_schema(output_schema)
    state = {"client": client}

    def get_client() -> Any:
        if state["client"] is None:
            try:
                import anthropic
            except ImportError as exc:  # pragma: no cover
                raise ImportError(
                    "claude_node needs the Anthropic SDK: "
                    'pip install "streamgraph-python[llm]"'
                ) from exc
            state["client"] = anthropic.Anthropic()
        return state["client"]

    def call_claude(**values: Any) -> Any:
        missing = [field for field in fields if field not in values]
        if missing:
            raise TypeError(
                f"{name or 'claude'}() missing prompt fields: "
                + ", ".join(missing)
            )
        params: Dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "messages": [{"role": "user", "content": prompt.format(**values)}],
        }
        if system is not None:
            params["system"] = system
        output_config: Dict[str, Any] = {}
        if effort is not None:
            output_config["effort"] = effort
        if schema is not None:
            output_config["format"] = {
                "type": "json_schema",
                "schema": schema,
            }
        if output_config:
            params["output_config"] = output_config
        params.update(request_options)

        api = get_client()
        if fallbacks:
            response = api.beta.messages.create(
                betas=[FALLBACK_BETA], fallbacks=fallbacks, **params
            )
        else:
            response = api.messages.create(**params)

        if response.stop_reason == "refusal":
            details = getattr(response, "stop_details", None)
            category = getattr(details, "category", None)
            explanation = getattr(details, "explanation", None) or ""
            message = f"Claude declined the request ({category})."
            if explanation:
                message += f" {explanation}"
            raise LLMRefusalError(message, category)
        text = _response_text(response)
        if schema is None:
            if response.stop_reason == "max_tokens":
                logger.warning(
                    "Claude's answer was cut off by max_tokens=%s",
                    max_tokens,
                )
            return text
        if response.stop_reason == "max_tokens":
            raise RuntimeError(
                f"Structured output was cut off by max_tokens={max_tokens}"
            )
        return json.loads(text)

    node_name = name or "claude"
    call_claude.__name__ = node_name
    call_claude.__qualname__ = node_name
    signature = inspect.Signature(
        [
            inspect.Parameter(
                field, inspect.Parameter.POSITIONAL_OR_KEYWORD, annotation=str
            )
            for field in fields
        ]
    )
    call_claude.__signature__ = signature  # type: ignore[attr-defined]
    call_claude.__annotations__ = {field: str for field in fields}
    summary = description or f"Ask {model} with a prompt template."
    if fields:
        summary += "\n\nArgs:\n" + "\n".join(
            f"    {field}: Value for {{{field}}} in the prompt."
            for field in fields
        )
    call_claude.__doc__ = summary
    return Node(call_claude)
