# Quickstart

## A pipeline in three lines

```python
from streamgraph import node

@node
def add_one(x: int) -> int:
    return x + 1

@node
def double(x: int) -> int:
    return x * 2

(add_one >> double)(3)    # 8
```

## Run in parallel

```python
@node
def square(x: int) -> int:
    return x * x

(add_one >> [square, double])(3)         # [16, 8]
```

## Use it as a tool

```python
from streamgraph import Toolkit

kit = Toolkit([(add_one >> double) | "add_then_double"])
kit.definitions("anthropic")             # for the Claude Messages API
kit.call_safe("add_then_double", {"x": 3})   # {"ok": True, "result": 8}
```

## Serve it over MCP

```python
from streamgraph.mcp_server import serve

serve((add_one >> double) | "add_then_double")
```

## Give it to an LLM

```python
from streamgraph.llm import llm_node

assistant = llm_node(
    "Answer using the tools: {question}",
    "anthropic:claude-haiku-5-5",
    tools=[add_one, double],
)
```

Continue with the [user guide](guide/nodes-and-chains.md).
