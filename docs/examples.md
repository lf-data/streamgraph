# Examples

All examples live in the
[`examples/`](https://github.com/lf-data/streamgraph/tree/main/examples)
folder. Run one with `uv run python examples/<file>.py`. Examples 01–09 need
no API key; the LLM examples (10–14) read your keys from a `.env` file
(see `.env.example`).

--8<-- "examples/README.md"

## Basics

```python
--8<-- "examples/01_basics.py"
```

## Composing pipelines from JSON

```python
--8<-- "examples/07_compose_pipelines.py"
```

## Tools and structured output together

```python
--8<-- "examples/13_llm_tools_and_structured.py"
```
