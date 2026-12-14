# Composing pipelines from JSON

`streamgraph.compose` builds pipelines from a JSON description of tools
that are already registered in a `Toolkit`. This is what lets an AI
assemble pipelines over [MCP](mcp.md), but it works in plain Python too.

```python
from streamgraph import Toolkit
from streamgraph.compose import build_pipeline

kit = Toolkit([add_one, double, is_big])
pipeline = build_pipeline(
    {"sequence": ["add_one", {"loop": "double", "until": "is_big"}]}, kit
)
pipeline(3)
```

## Syntax

| Description | Meaning |
| --- | --- |
| `"name"` | A registered node or chain. |
| `{"sequence": [p1, p2]}` | Run in order. |
| `{"parallel": [p1, p2]}` or `{"parallel": {"a": p1}}` | Same input, at the same time. Add `"on_error": "collect"` to keep going. |
| `{"if": "check", "then": p1, "else": p2}` | `check` is a registered node returning a boolean. |
| `{"loop": p, "until": "check", "max_iterations": 10}` | Repeat `p` until `check` is true. |

Steps can be nested up to 8 levels. Loops are limited to 100 iterations
(10 by default). Mistakes raise `ToolInputError` with a message that lists
the available names, so a model can correct itself.
