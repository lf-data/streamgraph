# Nodes and chains

A **node** wraps a function. A **chain** runs nodes one after another: the
result of each is the input of the next.

```python
from streamgraph import node

@node
def clean(text: str) -> str:
    return text.strip()

@node
def words(text: str) -> list:
    return [text.split()]

@node
def count(items: list) -> int:
    return len(items)

pipeline = clean >> words >> count
pipeline("  one two three  ")        # 3
```

`>>` chains left to right and `<<` right to left:
`count << words << clean` is the same pipeline.

## How results become arguments

| The node returns | The next node receives |
| --- | --- |
| a `list` or `tuple` | the items as positional arguments |
| a `dict` | the items as keyword arguments |
| anything else | the value as the single argument |

!!! tip
    To pass a list as **one** argument, wrap it: `return [items]`.

Arguments a function does not declare are dropped, so nodes can share a
dict of values.

## Naming and inspecting

```python
pipeline = (clean >> words) | "split_text"   # a name, needed for tools
pipeline[0].name                             # 'clean'
pipeline.validate()                          # problems found from type hints
print(pipeline.show())                       # Mermaid diagram
```

`validate()` reports a node that needs more positional arguments than the
previous one returns, using the type hints. `validate(strict=True)` raises
instead.

## Node options

`@node(retries=, backoff=, timeout=, cache=, retry_on=)`: see
[Reliability](reliability.md).
