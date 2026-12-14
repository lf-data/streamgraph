# StreamGraph

[![Tests](https://github.com/lf-data/streamgraph/actions/workflows/tests.yml/badge.svg)](https://github.com/lf-data/streamgraph/actions/workflows/tests.yml)
[![PyPI](https://img.shields.io/pypi/v/streamgraph-python)](https://pypi.org/project/streamgraph-python/)
[![Python](https://img.shields.io/pypi/pyversions/streamgraph-python)](https://pypi.org/project/streamgraph-python/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

StreamGraph is a Python library designed for creating and managing chains of function nodes. This library provides an easy-to-use framework for chaining together functions, layers, and complex processing chains, enabling parallel processing and modular code organization.

**Documentation:** <https://lf-data.github.io/streamgraph/>

## Quick start

```python
from streamgraph import node

@node
def clean(text: str) -> str:
    return text.strip().lower()

@node
def count(text: str) -> int:
    return len(text.split())

pipeline = clean >> count
pipeline("  Hello streamgraph world ")   # 3
```

## Features

- **Node Decorator**: Convert functions into nodes that can be added to chains.
- **Chain**: Create sequential chains of nodes for step-by-step processing.
- **Layer**: Parallel processing of nodes, either as a list or a dictionary.
- **Automatic Argument Handling**: Automatically manage and pass arguments between nodes.
- **Parallel Processing**: Utilize multiple CPU cores for parallel node execution.
- **Flexible Chain Operations**: Use `>>` and `<<` operators to create complex chains and systems.
- **AI tools**: Export any chain as a tool for Claude, OpenAI or an MCP server, with a JSON Schema built from type hints and docstrings.
- **Async and tracing**: `await chain.acall(...)` and `with trace():` for per-node timings and errors.
- **Resilient nodes**: `retries`, `backoff`, `timeout` and `cache` on any node, and layers that keep going when one branch fails.
- **MCP over HTTP**: `serve(..., transport="http")` with bearer tokens, host checks and TLS required off localhost.
- **LLM agents**: `llm_node(..., tools=[...])` lets a model call your nodes and chains in a tool loop.
- **Streaming**: follow a run step by step with `stream()` and `astream()`.
- **Typed**: ships `py.typed` for mypy and IDEs.

## Installation

```bash
pip install streamgraph-python            # core, Python 3.10+
pip install "streamgraph-python[mcp]"     # + MCP server
pip install "streamgraph-python[llm]"     # + LLM nodes via LangChain (3.11+)
pip install "streamgraph-python[all]"     # everything
```

Or the development version from GitHub:

```bash
pip install git+https://github.com/lf-data/streamgraph.git
```

## Examples

### 1. Basic Example with Math Operations

```python
from streamgraph import node

@node()
def add(a, b):
    return a + b

@node()
def divide(a, b):
    return a/b

@node()
def multiply(a, b):
    return a * b

chain = [add, divide] >> multiply
chain.show()
```

```mermaid
flowchart TB;
add13[add]:::rectangle;
divide14[divide]:::rectangle;
multiply15[multiply]:::rectangle;
add13 --> multiply15;
divide14 --> multiply15;

classDef rectangle fill:#89CFF0,stroke:#003366,stroke-width:2px;
classDef diamond fill:#98FB98,stroke:#2E8B57,stroke-width:2px,stroke-dasharray: 5;
classDef diamond_loop fill:#DDA0DD,stroke:#8A2BE2,stroke-width:2px,stroke-dasharray: 5;
```

### 2. ConditionalNode to check prime number

```python
from streamgraph import node, ifnode

@node()
def give_prime_num(n):
    if n <= 3:
        return n > 1
    if n % 2 == 0 or n % 3 == 0:
        return False
    i = 5
    while i ** 2 <= n:
        if n % i == 0 or n % (i + 2) == 0:
            return False
        i += 6
    return True

@node()
def is_prime():
    return "This number is prime"

@node()
def is_not_prime():
    return "This number is not prime"

@ifnode(true_node=is_prime, false_node=is_not_prime)
def check_prime_node(x):
    return x


chain = give_prime_num >> check_prime_node
chain.show()
```

```mermaid
flowchart TB;
give_prime_num12[give_prime_num]:::rectangle;
check_prime_node13{check_prime_node}:::diamond;
check_prime_node13 -- True --> is_prime14;
check_prime_node13 -- False --> is_not_prime15;
is_prime14[is_prime]:::rectangle;
is_not_prime15[is_not_prime]:::rectangle;
give_prime_num12 --> check_prime_node13;

classDef rectangle fill:#89CFF0,stroke:#003366,stroke-width:2px;
classDef diamond fill:#98FB98,stroke:#2E8B57,stroke-width:2px,stroke-dasharray: 5;
classDef diamond_loop fill:#DDA0DD,stroke:#8A2BE2,stroke-width:2px,stroke-dasharray: 5;
```


### 3. Complex chain with nodes repeated several times

```python
from streamgraph import node, ifnode, loopnode

@node()
def plus_one(num: int):
    return num + 1

@node()
def plus_two(num: int):
    return num + 2

@node()
def sum_all(*args):
    return sum(args)

@node()
def give_prime_num(n):
    print(n)
    if n <= 3:
        return n > 1
    if n % 2 == 0 or n % 3 == 0:
        return False
    i = 5
    while i ** 2 <= n:
        if n % i == 0 or n % (i + 2) == 0:
            return False
        i += 6
    return True

@node()
def is_prime():
    return "This number is prime"

@node()
def is_not_prime():
    return "This number is not prime"

@ifnode(true_node=is_prime, false_node=is_not_prime)
def check_prime_node(x):
    return x

base_chain = plus_one >> plus_two >> [plus_one, plus_one] >> sum_all
intermediate_chain = base_chain << plus_one << plus_two << sum_all

@loopnode(loop_node=intermediate_chain)
def loop_node(x):
    return x >=100

chain = plus_one >> [base_chain, plus_two] >> loop_node >> give_prime_num >> check_prime_node
chain.show()
```

```mermaid
flowchart TB;
plus_one248[plus_one]:::rectangle;
subgraph " ";
plus_one251[plus_one]:::rectangle;
plus_two252[plus_two]:::rectangle;
plus_one251 --> plus_two252;
plus_one254[plus_one]:::rectangle;
plus_one255[plus_one]:::rectangle;
plus_two252 --> plus_one254;
plus_two252 --> plus_one255;
sum_all256[sum_all]:::rectangle;
plus_one254 --> sum_all256;
plus_one255 --> sum_all256;
end;
plus_two257[plus_two]:::rectangle;
plus_one248 --> plus_one251;
plus_one248 --> plus_two257;
subgraph " ";
sum_all260[sum_all]:::rectangle;
plus_two261[plus_two]:::rectangle;
sum_all260 --> plus_two261;
plus_one262[plus_one]:::rectangle;
plus_two261 --> plus_one262;
plus_one263[plus_one]:::rectangle;
plus_one262 --> plus_one263;
plus_two264[plus_two]:::rectangle;
plus_one263 --> plus_two264;
plus_one266[plus_one]:::rectangle;
plus_one267[plus_one]:::rectangle;
plus_two264 --> plus_one266;
plus_two264 --> plus_one267;
sum_all268[sum_all]:::rectangle;
plus_one266 --> sum_all268;
plus_one267 --> sum_all268;
end;
sum_all256 --> sum_all260;
plus_two257 --> sum_all260;
loop_node258{loop_node}:::diamond_loop;
sum_all268 --> loop_node258;
loop_node258 -. New Iteration .-> sum_all260;
give_prime_num269[give_prime_num]:::rectangle;
loop_node258 --> give_prime_num269;
check_prime_node270{check_prime_node}:::diamond;
check_prime_node270 -- True --> is_prime271;
check_prime_node270 -- False --> is_not_prime272;
is_prime271[is_prime]:::rectangle;
is_not_prime272[is_not_prime]:::rectangle;
give_prime_num269 --> check_prime_node270;

classDef rectangle fill:#89CFF0,stroke:#003366,stroke-width:2px;
classDef diamond fill:#98FB98,stroke:#2E8B57,stroke-width:2px,stroke-dasharray: 5;
classDef diamond_loop fill:#DDA0DD,stroke:#8A2BE2,stroke-width:2px,stroke-dasharray: 5;
```



## Use your chains as AI tools

Any node or chain can become a tool for an LLM. The input schema is
generated from the type hints and the docstring of the first function.

### As an MCP server

```bash
pip install "streamgraph-python[mcp]"   # Python 3.10+
```

```python
from streamgraph import node
from streamgraph.mcp_server import serve

@node()
def words(text: str) -> list:
    """Split a text into words.

    Args:
        text: The text to analyse.
    """
    return [text.split()]

@node()
def stats(words):
    """Count the words."""
    return {"words": len(words), "longest": max(words, key=len)}

serve((words >> stats) | "text_stats", name="text-tools")
```

Add it to an MCP client (for example Claude Desktop or Claude Code) as a
stdio server that runs `python path/to/server.py`. Errors are returned to
the model as tool errors that name the node that failed.

The server also lets the model **build its own pipelines** from the
registered nodes and chains (`serve(..., compose=False)` turns this off):

- `run_pipeline` assembles and runs a pipeline once,
- `create_pipeline` saves it as a new tool, `delete_pipeline` removes it.

```json
{"sequence": [
  "words",
  {"parallel": {"stats": "stats", "longest": "longest_word"}},
  {"if": "is_long", "then": "summarize", "else": "echo"}
]}
```

A pipeline is a tool name, a `sequence`, a `parallel` (list or dict),
an `if` / `then` / `else` or a `loop` / `until` (with `max_iterations`),
nested as needed. Conditions are registered nodes that return a boolean.
The same format works in Python with
`streamgraph.compose.build_pipeline(spec, toolkit)`.

### With any tool-calling API

```python
from streamgraph import Toolkit

kit = Toolkit([(words >> stats) | "text_stats"])
tools = kit.definitions("anthropic")   # or "openai", "mcp"
# ... when the model asks for a tool:
result = kit.call_safe(name, arguments)  # {"ok": True, "result": ...}
```

### LLM nodes (any provider, via LangChain)

```bash
pip install "streamgraph-python[llm]"   # LangChain, Python 3.11+
pip install langchain-anthropic          # or langchain-openai, langchain-ollama, ...
```

```python
from streamgraph.llm import llm_node

summarize = llm_node(
    "Summarize in one sentence:\n\n{text}",
    model="anthropic:claude-opus-5-5",
    name="summarize",
)
translate = llm_node(
    "Translate into Italian:\n\n{sentence}",
    model="ollama:llama3.2",
    name="translate",
)

pipeline = (summarize >> translate) | "summarize_it"
pipeline("A long English article ...")
```

`model` is any LangChain chat model object or a `"provider:model"`
string for `init_chat_model` (extra arguments such as `temperature=0`
are passed to it). Each `{field}` in the prompt becomes a parameter of
the node, so the chain gets a correct tool schema too. Pass
`output_schema=` (a JSON Schema, dataclass, TypedDict or pydantic model)
to get parsed data back through the model's structured output.

### Let the model use your nodes as tools

```python
@node()
def search_docs(query: str) -> list:
    """Search the documentation."""
    ...

assistant = llm_node(
    "Answer using the tools when useful: {question}",
    model="anthropic:claude-opus-5-5",
    name="assistant",
    tools=[search_docs, (fetch >> summarize) | "read_page"],
    max_steps=8,
)
assistant("How do I enable logging?")
```

`llm_node` runs LangChain's `create_agent`: the model calls the tools it
needs, gets the results (a tool that raises is reported to the model so it
can retry with other arguments) and repeats until it answers. Nodes and
chains are tools exactly as in the MCP section: the schema comes from the
type hints and docstring, and chains need a name. The model must support
tool calling. After `max_steps` model calls it raises `LLMToolLoopError`.

Tools and `output_schema` work together: the model can use the tools and
still return data that matches the schema.

```python
report = llm_node(
    "Research {topic}",
    model="anthropic:claude-opus-5-5",
    tools=[search_docs],
    output_schema=Report,       # dataclass, TypedDict, pydantic or JSON Schema
)
```

## Async execution

Nodes can wrap `async def` functions. Use `await chain.acall(...)`:
async nodes are awaited, sync nodes run in worker threads and layer
members run concurrently.

```python
import asyncio
from streamgraph import node

@node()
async def fetch(url: str) -> str:
    ...

result = asyncio.run((fetch >> [parse_a, parse_b] >> merge).acall(url))
```

Calling `chain(...)` still works outside an event loop.

## Tracing

```python
from streamgraph import trace

with trace(capture_io=True) as t:
    chain(10)

print(t.summary())   # indented tree with durations and errors
t.to_dict()          # JSON-compatible spans
```

## Retries, timeouts and caching

```python
from streamgraph import node, Layer

@node(retries=3, backoff=0.5, timeout=10)   # 4 attempts, 0.5 s, 1 s, 2 s apart
def call_api(url: str) -> dict: ...

@node(cache=True)                            # remembers the last 128 results
def lookup(key: str) -> str: ...

# One failing branch does not lose the others: its exception is returned
# in its place instead of being raised.
Layer({"a": source_a, "b": source_b}, on_error="collect")
```

`timeout` raises `NodeTimeoutError`; a synchronous function cannot be
stopped, so its thread finishes in the background. `retry_on=` limits
retries to some exception types, `lookup.cache_clear()` empties the cache.
`llm_node` accepts `retries`, `backoff` and `timeout` too.

## Streaming

```python
for event in chain.stream(10):                 # or: async for ... in chain.astream(10)
    print(event["event"], event.get("name"))   # start / end / error ... / result
```

Every node, chain and layer emits `start`, `end` (with its `output`) and
`error` events, followed by a final `result` event. Events of one run share
a `run_id`, the same value that logs carry as `trace_id`.

## Checking a chain before running it

`chain.validate()` returns the problems that type hints make certain, for
example a node returning an `int` that feeds a node needing two arguments;
`chain.validate(strict=True)` raises instead.

## Loops with a safety limit

```python
@loopnode(loop_node=step, max_iterations=20)
def done(x):
    return x > 100
```

## Diagrams

`chain.show()` returns Mermaid source. `chain.save(path)` picks the format
from the extension: `.mmd`, `.md` and `.html` are written offline, `.png`
and `.svg` are rendered by the public mermaid.ink service.

## Logging

StreamGraph is silent by default. To print its logs as colored JSON:

```python
import logging, streamgraph
streamgraph.enable_logging(logging.DEBUG)
```

## Examples and changes

- [`examples/`](examples/README.md): 14 runnable scripts covering every feature (chains, layers, async, tools, MCP, LLM nodes).
- [Documentation](https://lf-data.github.io/streamgraph/): user guide and API reference.
- [`CHANGELOG.md`](CHANGELOG.md): what changed in each version.

## Development

The project uses [uv](https://docs.astral.sh/uv/):

```bash
uv sync --all-extras            # create .venv with everything installed
uv run pytest --cov=streamgraph # tests and coverage
uv run mypy                     # type check
uv run black . -l 79 && uv run flake8
uv run pre-commit install       # run the checks before each commit
```

## Contributing

Contributions are welcome! Please submit a pull request or open an issue to discuss your changes.

## License

This project is licensed under the MIT License. See the LICENSE file for details.

## Live tests

`tests/integration` calls real providers. Copy `.env.example` to `.env`,
fill in your keys and run:

```bash
uv run pytest -m integration
```

Tests whose provider is not configured are skipped; a normal `pytest`
never runs them.
