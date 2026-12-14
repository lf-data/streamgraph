# Layers (parallel)

A **layer** runs several nodes on the same input at the same time.

```python
from streamgraph import Layer, node

(negate >> [square, double] >> total)(3)       # list of results
(negate >> Layer({"square": square, "double": double}) >> report)(3)
```

- A list or tuple returns a list; the next node receives it as positional
  arguments.
- A dict returns a dict; the next node receives it by keyword.
- Layers cannot contain other layers.

## When a member fails

```python
Layer({"ok": square, "bad": broken}, on_error="collect")(4)
# {'ok': 16, 'bad': RuntimeError('down')}
```

With the default `on_error="raise"` the layer stops at the first failure.
With `"collect"` the others finish and the exception takes the place of
the result.
