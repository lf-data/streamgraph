# Tools and schemas

Any node or chain can become a tool. The input schema is generated from the
type hints and the Google-style `Args:` section of the first function.

```python
from streamgraph import Tool, Toolkit, input_schema

input_schema(convert)                    # JSON Schema
tool = Tool(chain, description="...")    # chains need a name
tool.definition("anthropic")             # or "openai", "mcp"

kit = Toolkit([convert, chain])
kit.definitions("openai")
kit.call("convert", {"value": 20})       # raises on bad input
kit.call_safe("convert", {})             # {"ok": False, "error": "..."}
```

Supported types: scalars, `Optional`/`Union`, `Literal`, `Enum`, lists,
sets, tuples, dicts, dataclasses, `TypedDict`, pydantic models and
`Annotated` descriptions.

!!! info
    `call_safe` never raises: errors come back as data a model can read,
    naming the node that failed.

Shortcuts on any node or chain: `as_tool(name=)` and
`tool_definition(fmt)`.

## With the Claude API

```python
client.messages.create(..., tools=kit.definitions("anthropic"))
# when the model asks for a tool:
result = kit.call_safe(block.name, block.input)
```
