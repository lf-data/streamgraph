# Changelog

## 0.3.0 - 2026-12-14

### Added
- **MCP over HTTP**: `serve(..., transport="http")`, `serve_http()` and
  `build_http_app()` in `streamgraph.mcp_http`. Secure by default: it
  listens on loopback only, checks `Host` and `Origin` against DNS
  rebinding, and supports bearer-token authentication
  (`generate_token()`, `auth_token=`, `token_verifier=`). Listening on a
  network address is refused unless authentication, `allowed_hosts` and
  TLS (`ssl_certfile`/`ssl_keyfile` or `behind_tls_proxy`) are set.
- **Pipelines built by the AI**: MCP servers offer `run_pipeline`,
  `create_pipeline` and `delete_pipeline`, so a model can assemble
  sequences, parallel layers, conditions and loops from the registered
  nodes and save them as new tools. The format is available in Python as
  `streamgraph.compose.build_pipeline`. New `Toolkit.remove()`.
- **LLM agents**: `llm_node(..., tools=[...], max_steps=10)` lets the model
  call nodes, chains, `Tool` objects or a `Toolkit`, together with
  `output_schema`. New `LLMToolLoopError`.
- **Documentation site** ([Zensical](https://zensical.org/) and
  mkdocstrings): a user guide and an API reference generated from the
  docstrings, published to GitHub Pages by `.github/workflows/docs.yml`.
- **Examples**: 16 runnable scripts in `examples/` that cover every
  feature, with an index.
- **Live tests** in `tests/integration` for real providers, configured
  with a `.env` file (see `.env.example`); run them with
  `pytest -m integration`.
- `@node(retries=, backoff=, timeout=, cache=, retry_on=)`; `@node` also
  works without parentheses. A timeout raises `NodeTimeoutError`.
  `llm_node` accepts `retries`, `backoff` and `timeout` too.
- `Layer(..., on_error="collect")` returns the exception of a failed node
  in its place instead of aborting the layer.
- `Base.stream()` and `Base.astream()`: events for every node, chain and
  layer start, end and error, plus the final result.
- `Chain.validate()` reports nodes that cannot receive what the previous
  one returns, based on type hints.
- `streamgraph.current_run_id()`; logs now carry it as `trace_id`, one
  value per execution (it used to be a new random value on every line).
- Errors get a note with the node that raised them (Python 3.11+).
- Coverage, pre-commit and a Windows/macOS test matrix in CI.

### Changed
- **MCP servers now add `run_pipeline`, `create_pipeline` and
  `delete_pipeline` by default.** Pass `compose=False` to `serve()` or
  `build_server()` to expose only your own tools. On HTTP servers the
  pipelines a client saves are shared by every client.
- `llm_node` now runs LangChain's `create_agent`. The model receives the
  result of a tool as plain text (a string, or JSON for other values)
  instead of a `{"ok": ..., "result": ...}` wrapper, and tool errors are
  reported through LangChain's tool error handling.
- `llm_node` passes dataclasses to the agent as such, so the answer is
  validated against them (required fields can no longer be missing).
- Project tooling moved from Poetry to [uv](https://docs.astral.sh/uv/):
  PEP 621 `pyproject.toml`, `hatchling` build backend, `uv.lock`, and CI
  workflows that use `uv sync` / `uv run`. Development setup is now
  `uv sync --all-extras`.
- PyPI releases are published with a trusted publisher (OIDC): the
  `PYPI_API_TOKEN` secret is no longer used.
- The old `examples/mcp_text_tools.py`, `resilient_pipeline.py` and
  `streaming_events.py` were replaced by the numbered examples.

### Fixed
- `streamgraph.__version__` is read from the installed package.
- Docstring sections that were rendered broken (wrapped `Args:` lines).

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
