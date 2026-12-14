# Conditionals and loops

## `ifnode`

The function returns a boolean and the chosen branch receives the same
input.

```python
from streamgraph import ifnode

@ifnode(true_node=double, false_node=add_one)
def is_small(x: int) -> bool:
    return x < 10

is_small(3)     # 6
is_small(30)    # 31
```

Branches can be chains or other conditionals.

## `loopnode`

The body runs on its own previous result until the function returns
`True`.

```python
from streamgraph import loopnode

@loopnode(loop_node=double, max_iterations=20)
def is_big(x: int) -> bool:
    return x > 100

is_big(3)       # 192
```

!!! warning
    Set `max_iterations` for loops that an LLM can trigger: a loop that
    never ends raises `RuntimeError` instead of running forever.
