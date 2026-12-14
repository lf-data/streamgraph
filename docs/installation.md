# Installation

```bash
pip install streamgraph-python            # core, Python 3.10+
pip install "streamgraph-python[mcp]"     # + MCP server
pip install "streamgraph-python[llm]"     # + LLM nodes via LangChain (Python 3.11+)
pip install "streamgraph-python[all]"     # everything
```

LLM nodes also need the integration package of your provider:

```bash
pip install langchain-anthropic   # or langchain-openai, langchain-ollama, ...
```

Credentials are read by each integration from the environment
(`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, ...).

## Development version

```bash
git clone https://github.com/lf-data/streamgraph.git
cd streamgraph
uv sync --all-extras
uv run pytest
```

Build this documentation locally:

```bash
uv run zensical serve
```
