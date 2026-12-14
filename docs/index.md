# StreamGraph

Compose ordinary Python functions into pipelines, run them in parallel or
asynchronously, and expose any of them as a **tool** for LLMs and MCP
servers.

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

<div class="grid cards" markdown>

- **[Chains and layers](guide/nodes-and-chains.md)**: `>>`, `<<`, parallel layers, branches and loops.
- **[Reliable](guide/reliability.md)**: retries, timeouts, caching, tolerant layers.
- **[Observable](guide/observability.md)**: tracing, streaming events, structured logs with run ids.
- **[AI tools](guide/tools.md)**: JSON Schema from type hints and docstrings for Claude, OpenAI and MCP.
- **[MCP server](guide/mcp.md)**: let an AI assemble its own pipelines from your nodes.
- **[LLM nodes](guide/llm.md)**: any LangChain model, with tools and structured output together.

</div>

## Where to go next

- New here? Start with the [installation](installation.md) and the [quickstart](quickstart.md).
- Looking for something specific? See the [API reference](reference/core.md).
- Want to run something? The [examples](examples.md) cover every feature.
