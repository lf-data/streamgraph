r"""Nodes that call a large language model, with any provider.

The model is a LangChain chat model, so every provider LangChain supports
works: Anthropic, OpenAI, Google, Mistral, Ollama, Bedrock, Azure, Groq
and many more. `llm_node` turns a prompt template into a `Node`: each
``{field}`` of the template becomes a string parameter of the node, so it
composes with ``>>`` like any other node and gets a proper tool schema.

Requires the optional dependency ``pip install "streamgraph-python[llm]"``
(LangChain, Python 3.11+) plus the integration package of your provider,
for example ``langchain-anthropic``, ``langchain-openai`` or
``langchain-ollama`` (or the extras ``[anthropic]`` and ``[openai]``).
Credentials are read by each integration from the environment
(``ANTHROPIC_API_KEY``, ``OPENAI_API_KEY``, ...).

Example:
    >>> from streamgraph.llm import llm_node
    >>> summarize = llm_node(
    ...     "Summarize in one sentence:\n\n{text}",
    ...     model="anthropic:claude-opus-5-5",
    ...     name="summarize",
    ... )
    >>> translate = llm_node(
    ...     "Translate into Italian:\n\n{sentence}",
    ...     model="ollama:llama3.2",
    ...     name="translate",
    ... )
    >>> (summarize >> translate)("Long English article ...")

An already configured LangChain chat model can be passed instead of a
string, for example ``ChatOllama(model="llama3.2", temperature=0)``.

Pass ``tools=[...]`` to let the model call other nodes and chains: the
node runs the tool-calling loop (call the model, run the tools it asks
for, send the results back) until the model answers.

    >>> assistant = llm_node(
    ...     "Answer using the tools when useful: {question}",
    ...     model="anthropic:claude-opus-5-5",
    ...     tools=[search | "search_docs", calculator],
    ... )

Classes:
    LLMRefusalError: The model declined the request.
    LLMToolLoopError: The model kept calling tools past ``max_steps``.

Functions:
    llm_node(prompt, model, ...): Build a node that calls a chat model.
"""

import asyncio
import dataclasses
import inspect
import json
import logging
import string
from typing import Any, Callable, Dict, List, Optional, Sequence, Union

from .components import Base, Node
from .schema import Tool, Toolkit, _type_schema, to_jsonable

__all__ = ["llm_node", "LLMRefusalError", "LLMToolLoopError"]

logger = logging.getLogger(__name__)


class LLMRefusalError(RuntimeError):
    """The model declined the request.

    Attributes:
        category (Optional[str]): The refusal category, if the provider
            reports one.
    """

    def __init__(self, message: str, category: Optional[str] = None):
        """Create the error."""
        super().__init__(message, category)
        self.category = category

    def __str__(self) -> str:
        """Return the message."""
        return str(self.args[0])


class LLMToolLoopError(RuntimeError):
    """The model was still asking for tools after ``max_steps`` rounds."""


def _tool_message(call: Dict[str, Any], outcome: Dict[str, Any]) -> Any:
    """Build the LangChain message that answers one tool call."""
    from langchain_core.messages import ToolMessage

    return ToolMessage(
        content=json.dumps(to_jsonable(outcome), ensure_ascii=False),
        tool_call_id=call["id"],
        name=call["name"],
        status="success" if outcome["ok"] else "error",
    )


def _build_toolkit(
    tools: Union[Toolkit, Sequence[Union[Base, Tool]]],
) -> Toolkit:
    """Accept a toolkit or a list of nodes, chains and tools."""
    if isinstance(tools, Toolkit):
        return tools
    if isinstance(tools, (Base, Tool)):
        tools = [tools]
    return Toolkit(list(tools))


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


def _load_model(model: Any, model_kwargs: Dict[str, Any]) -> Any:
    """Return a LangChain chat model from a model object or a string."""
    if not isinstance(model, str):
        return model
    try:
        from langchain.chat_models import init_chat_model
    except ImportError as exc:  # pragma: no cover - depends on the install
        raise ImportError(
            "llm_node needs LangChain: "
            'pip install "streamgraph-python[llm]" plus the integration '
            "package of your provider (e.g. langchain-anthropic)"
        ) from exc
    return init_chat_model(model, **model_kwargs)


def _structured_target(output_schema: Any) -> Any:
    """Turn ``output_schema`` into something LangChain accepts.

    JSON Schema dicts, TypedDicts and pydantic models are passed through
    (a dict gets a default ``title``, which some providers require);
    dataclasses, enums and other annotations become a JSON Schema.
    """
    if isinstance(output_schema, dict):
        schema = dict(output_schema)
        schema.setdefault("title", "output")
        return schema
    if hasattr(output_schema, "model_json_schema") or hasattr(
        output_schema, "__required_keys__"
    ):
        return output_schema
    schema = _type_schema(output_schema)
    if schema.get("type") != "object":
        raise ValueError(
            f"output_schema must describe an object, got {output_schema!r}"
        )
    schema.setdefault(
        "title", getattr(output_schema, "__name__", None) or "output"
    )
    return schema


def _check_refusal(message: Any) -> None:
    """Raise LLMRefusalError when the provider reports a refusal."""
    metadata = getattr(message, "response_metadata", None) or {}
    reason = metadata.get("stop_reason") or metadata.get("finish_reason")
    if reason in ("refusal", "content_filter"):
        details = metadata.get("stop_details") or {}
        category = (
            details.get("category") if isinstance(details, dict) else None
        )
        raise LLMRefusalError(
            f"The model declined the request ({reason})", category
        )
    refusal = (getattr(message, "additional_kwargs", None) or {}).get(
        "refusal"
    )
    if refusal:
        raise LLMRefusalError(f"The model declined the request: {refusal}")


def _message_text(message: Any) -> str:
    """Return the text of a LangChain message."""
    text = getattr(message, "text", None)
    if isinstance(text, str):
        return str(text)
    if callable(text):  # older langchain-core: text() method
        return str(text())
    content = getattr(message, "content", "")
    if isinstance(content, str):
        return content
    return "".join(
        part.get("text", "")
        for part in content
        if isinstance(part, dict) and part.get("type") == "text"
    )


def _structured_result(result: Any) -> Any:
    """Unpack ``include_raw`` results and convert them to plain data."""
    if isinstance(result, dict) and "parsed" in result and "raw" in result:
        if result.get("raw") is not None:
            _check_refusal(result["raw"])
        if result.get("parsing_error") is not None:
            raise ValueError(
                "Structured output did not match the schema: "
                f"{result['parsing_error']}"
            )
        result = result["parsed"]
    if dataclasses.is_dataclass(result) or hasattr(result, "model_dump"):
        return to_jsonable(result)
    return result


def llm_node(
    prompt: str,
    model: Any,
    *,
    name: Optional[str] = None,
    description: Optional[str] = None,
    system: Optional[str] = None,
    output_schema: Union[None, Dict[str, Any], type] = None,
    tools: Union[None, Toolkit, Sequence[Union[Base, Tool]]] = None,
    max_steps: int = 10,
    retries: int = 0,
    backoff: float = 0.0,
    timeout: Optional[float] = None,
    **model_kwargs: Any,
) -> Node:
    """Build a node that fills a prompt template and calls a chat model.

    Args:
        prompt (str): A ``str.format`` template; each ``{field}`` becomes
            a string parameter of the node, in order of appearance.
        model (Any): A LangChain chat model (any ``BaseChatModel``), or a
            ``"provider:model"`` string for ``init_chat_model``, such as
            ``"anthropic:claude-opus-5-5"``, ``"openai:<model>"`` or
            ``"ollama:llama3.2"``. A string model is created on first use.
        name (Optional[str]): The node name (and tool name).
            Defaults to ``"llm"``.
        description (Optional[str]): What the node does; used as the tool
            description.
        system (Optional[str]): An optional system prompt.
        output_schema (Union[None, Dict[str, Any], type]): Return parsed
            data matching this schema instead of text, using the model's
            structured output support. Accepts a JSON Schema dict, a
            pydantic model, a TypedDict or a dataclass; results are plain
            dicts.
        tools (Union[None, Toolkit, Sequence]): Nodes, chains, `Tool`
            objects or a `Toolkit` the model may call. The node runs the
            loop until the model answers without asking for a tool. Tool
            errors are sent back to the model so it can correct itself.
            Chains need a name (``chain | "name"``). Cannot be combined
            with ``output_schema``.
        max_steps (int): Most model calls in one run when using tools.
        retries (int): Extra attempts when the call fails (rate limits,
            network errors).
        backoff (float): Seconds before the first retry, then doubled.
        timeout (Optional[float]): Seconds allowed for each attempt.
        **model_kwargs (Any): Passed to ``init_chat_model`` when ``model``
            is a string (for example ``temperature=0``, ``max_tokens=...``,
            ``base_url=...``).

    Returns:
        Node: A node returning the text answer, or the parsed data when
        ``output_schema`` is set. ``acall`` uses the model's native async
        API.

    Raises:
        ValueError: If ``model_kwargs`` are given with a model object.
        LLMRefusalError: When called, if the provider reports a refusal.
        LLMToolLoopError: When called, if the model keeps asking for tools
            after ``max_steps`` calls.
    """
    if model_kwargs and not isinstance(model, str):
        raise ValueError(
            "Extra model arguments are only used when model is a string; "
            "configure the chat model object directly instead"
        )
    if tools is not None and output_schema is not None:
        raise ValueError("tools cannot be combined with output_schema")
    if max_steps < 1:
        raise ValueError("max_steps must be at least 1")
    toolkit = None if tools is None else _build_toolkit(tools)
    fields = _template_fields(prompt)
    target = (
        None if output_schema is None else _structured_target(output_schema)
    )
    state: Dict[str, Any] = {"runnable": None}

    def runnable() -> Any:
        if state["runnable"] is None:
            chat_model = _load_model(model, model_kwargs)
            if target is not None:
                chat_model = chat_model.with_structured_output(
                    target, include_raw=True
                )
            if toolkit is not None and len(toolkit):
                chat_model = chat_model.bind_tools(
                    toolkit.definitions("openai")
                )
            state["runnable"] = chat_model
        return state["runnable"]

    def messages(values: Dict[str, Any]) -> List[Any]:
        missing = [field for field in fields if field not in values]
        if missing:
            raise TypeError(
                f"{name or 'llm'}() missing prompt fields: "
                + ", ".join(missing)
            )
        built: List[Any] = []
        if system is not None:
            built.append(("system", system))
        built.append(("human", prompt.format(**values)))
        return built

    def finish(result: Any) -> Any:
        if target is not None:
            return _structured_result(result)
        _check_refusal(result)
        return _message_text(result)

    def log_call(call: Dict[str, Any]) -> None:
        logger.info(
            "LLM tool call",
            extra={"tool": call["name"], "llm_node": name or "llm"},
        )

    def call_llm(**values: Any) -> Any:
        history = messages(values)
        for _ in range(max_steps):
            reply = runnable().invoke(history)
            calls = getattr(reply, "tool_calls", None)
            if toolkit is None or not calls:
                return finish(reply)
            history.append(reply)
            for call in calls:
                log_call(call)
                outcome = toolkit.call_safe(call["name"], call["args"])
                history.append(_tool_message(call, outcome))
        raise LLMToolLoopError(
            f"{name or 'llm'} still asked for tools after {max_steps} steps"
        )

    async def acall_llm(**values: Any) -> Any:
        history = messages(values)
        for _ in range(max_steps):
            reply = await runnable().ainvoke(history)
            calls = getattr(reply, "tool_calls", None)
            if toolkit is None or not calls:
                return finish(reply)
            history.append(reply)
            for call in calls:
                log_call(call)
            outcomes = await asyncio.gather(
                *(
                    toolkit.acall_safe(call["name"], call["args"])
                    for call in calls
                )
            )
            history.extend(
                _tool_message(call, outcome)
                for call, outcome in zip(calls, outcomes)
            )
        raise LLMToolLoopError(
            f"{name or 'llm'} still asked for tools after {max_steps} steps"
        )

    _describe(call_llm, name or "llm", fields, description, model)
    call_llm.__streamgraph_acall__ = acall_llm  # type: ignore[attr-defined]
    return Node(call_llm, retries=retries, backoff=backoff, timeout=timeout)


def _describe(
    func: Callable[..., Any],
    node_name: str,
    fields: List[str],
    description: Optional[str],
    model: Any,
) -> None:
    """Give the generated function a name, signature and docstring."""
    func.__name__ = node_name
    func.__qualname__ = node_name
    signature = inspect.Signature(
        [
            inspect.Parameter(
                field, inspect.Parameter.POSITIONAL_OR_KEYWORD, annotation=str
            )
            for field in fields
        ]
    )
    func.__signature__ = signature  # type: ignore[attr-defined]
    func.__annotations__ = {field: str for field in fields}
    label = model if isinstance(model, str) else type(model).__name__
    summary = description or f"Ask {label} with a prompt template."
    if fields:
        summary += "\n\nArgs:\n" + "\n".join(
            f"    {field}: Value for {{{field}}} in the prompt."
            for field in fields
        )
    func.__doc__ = summary
