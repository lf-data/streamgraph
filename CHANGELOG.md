# Changelog

## Unreleased

### Added
- `@node(retries=, backoff=, timeout=, cache=, retry_on=)`; `@node` also
  works without parentheses. A timeout raises `NodeTimeoutError`.
  `llm_node` accepts `retries`, `backoff` and `timeout`.
- `llm_node(..., tools=[...], max_steps=10)`: the model can call nodes,
  chains, `Tool` objects or a `Toolkit`, together with `output_schema`.
  `llm_node` now runs LangChain's `create_agent`. New `LLMToolLoopError`.
- `streamgraph.compose.build_pipeline`: build sequences, parallel layers,
  conditions and loops from a JSON description of registered tools.
- MCP servers offer `run_pipeline`, `create_pipeline` and
  `delete_pipeline` so the model can assemble its own pipelines from the
  registered nodes (`compose=False` disables them). `Toolkit.remove()`.
- `Layer(..., on_error="collect")` returns the exception of a failed node
  in its place instead of aborting the layer.
- `Base.stream()` and `Base.astream()`: events for every node, chain and
  layer start, end and error, plus the final result.
- `Chain.validate()` reports nodes that cannot receive what the previous
  one returns, based on type hints.
- `streamgraph.current_run_id()`; logs now carry it as `trace_id`, one
  value per execution (it used to be a new random value on every line).
- Errors get a note with the node that raised them (Python 3.11+).
- Examples for resilient pipelines and streaming; coverage, pre-commit
  and a Windows/macOS test matrix in CI.

### Fixed
- `streamgraph.__version__` is read from the installed package.

### Changed
- Project tooling moved from Poetry to [uv](https://docs.astral.sh/uv/):
  PEP 621 `pyproject.toml`, `hatchling` build backend, `uv.lock`, and CI
  workflows that use `uv sync` / `uv run`. Development setup is now
  `uv sync --all-extras`.

## 0.2.0

### Added
- `Tool`, `Toolkit` and `input_schema`: JSON Schema for any node or chain
  from type hints and docstrings, with definitions for MCP, the Claude
  Messages API and OpenAI, argument validation and JSON-safe results.
- `streamgraph.mcp_server`: `serve()` and `build_server()` expose chains as
  MCP tools (extra `mcp`).
- `streamgraph.llm.llm_node`: prompt templates as nodes that call any chat
  model supported by LangChain (Anthropic, OpenAI, Ollama, Google, ...),
  with structured output (extras `llm`, `anthropic`, `openai`;
  Python 3.11+).
- Async execution with `acall()` on every node type.
- `streamgraph.trace()` for per-node spans with timings and errors.
- `loopnode(..., max_iterations=N)`.
- `save()` writes `.mmd`, `.md` and `.html` diagrams offline.
- `enable_logging()`; type information (`py.typed`).

### Changed
- Requires Python 3.10 or later (Python 3.9 reached end of life in
  October 2025 and is no longer available on GitHub's CI runners).
- The library no longer configures logging on import: call
  `streamgraph.enable_logging()` to print logs.
- Layers reuse a thread pool; nodes are cloned structurally instead of
  deep-copied (nodes wrapping methods of clients or locks now work).
- Exceptions carry `streamgraph_node` (the innermost failing node) and are
  logged once.
- `requests` is no longer a dependency.

### Fixed
- Dict layers now reject nested layers like list layers do.
