# LLM nodes

```bash
pip install "streamgraph-python[llm]"   # LangChain, Python 3.11+
pip install langchain-anthropic          # or langchain-openai, langchain-ollama, ...
```

`llm_node` turns a prompt template into a node. It runs LangChain's
`create_agent`, so any LangChain provider works.

```python
from streamgraph.llm import llm_node

summarize = llm_node(
    "Summarize in one sentence:\n\n{text}",
    model="anthropic:claude-haiku-5-5",
    name="summarize",
)
(summarize >> translate)("A long article ...")
```

`model` is a LangChain chat model or a `"provider:model"` string; extra
keyword arguments such as `temperature=0` go to `init_chat_model`. Each
`{field}` of the prompt becomes a string parameter, so the node has a
correct tool schema too.

## Tools

```python
assistant = llm_node(
    "Answer using the tools: {question}",
    "anthropic:claude-haiku-5-5",
    tools=[search_docs, (fetch >> summarize) | "read_page"],
    max_steps=8,
)
```

The model calls your nodes and chains, gets the results (tool errors are
sent back so it can retry) and repeats until it answers. After
`max_steps` model calls it raises `LLMToolLoopError`. The model must
support tool calling.

## Structured output

```python
extract = llm_node("Extract the people: {text}", model, output_schema=People)
```

`output_schema` accepts a dataclass, `TypedDict`, pydantic model or JSON
Schema; the result is a plain dict.

!!! note
    Before Python 3.12 use `typing_extensions.TypedDict`, not
    `typing.TypedDict`: pydantic, which LangChain uses to validate the
    answer, rejects the latter.

## Both together

```python
price_order = llm_node(
    "Price this order, using the tools: {order}",
    model,
    tools=[price, multiply],
    output_schema=Order,
)
```

The agent calls the tools as often as it needs and then answers with data
that matches the schema.

!!! note
    A refusal from the provider raises `LLMRefusalError`.
