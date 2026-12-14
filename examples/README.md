# Examples

Run any of them from the repository root with
`uv run python examples/<file>.py` (after `uv sync --all-extras`).
Numbers 01–09 and 15–16 need no API key. The LLM examples (10–14) read your keys
from a `.env` file in the repository root (see `.env.example`); pick the
model with `STREAMGRAPH_EXAMPLE_MODEL`, for example
`anthropic:claude-haiku-5-5` (the default), `openai:<model>` or
`ollama:llama3.2`.

| File | What it covers |
| --- | --- |
| `01_basics.py` | `@node`, `>>`, `<<`, naming, argument spreading, `validate`, Mermaid |
| `02_layers.py` | Parallel layers: list, dict, tuple form, `on_error="collect"` |
| `03_conditionals.py` | `ifnode`, `loopnode`, nesting, `max_iterations` |
| `04_async.py` | Async nodes, `acall`, concurrency, async conditions |
| `05_tracing_and_logging.py` | `trace`, run ids, `enable_logging` |
| `06_tools_and_schemas.py` | `input_schema`, `Tool`, `Toolkit`, Claude/OpenAI/MCP formats, `call_safe` |
| `07_compose_pipelines.py` | Pipelines from JSON: sequence, parallel, if, loop, nested |
| `08_mcp_server.py` | MCP server where the AI can build its own pipelines |
| `09_mcp_client.py` | A client that lists, calls, creates and deletes pipelines |
| `10_llm_basic.py` | `llm_node`: templates, system prompt, async, chaining |
| `11_llm_tools.py` | The model calls your nodes and chains; tool errors |
| `12_llm_structured.py` | Structured output: dataclass, TypedDict, JSON Schema |
| `13_llm_tools_and_structured.py` | Tools and structured output together |
| `14_llm_in_pipelines.py` | LLM nodes in layers, `if`, loops and as tools |
| `15_mcp_http_server.py` | MCP over HTTP: token, allowed hosts, TLS or reverse proxy |
| `16_mcp_http_client.py` | A client that authenticates with a bearer token |
