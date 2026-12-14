# Changelog

## Unreleased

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
