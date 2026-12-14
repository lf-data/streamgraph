# Reliability

```python
from streamgraph import node, Layer

@node(retries=3, backoff=0.5, timeout=10)   # 4 attempts, 0.5 s, 1 s, 2 s apart
def call_api(url: str) -> dict: ...

@node(cache=True)                            # remembers the last 128 results
def lookup(key: str) -> str: ...
```

| Option | Meaning |
| --- | --- |
| `retries` | Extra attempts after a failure. |
| `backoff` | Seconds before the first retry, doubled each time. |
| `timeout` | Seconds per attempt; raises `NodeTimeoutError`. |
| `cache` | `True` keeps 128 results, an int sets the size. Arguments must be hashable. |
| `retry_on` | Exception class or tuple that triggers a retry. |

!!! note
    A synchronous function cannot be stopped: after a timeout its thread
    finishes in the background.

`lookup.cache_clear()` empties the cache. `llm_node` accepts `retries`,
`backoff` and `timeout` too. For layers that keep going when one branch
fails see `Layer(on_error="collect")` in [Layers](layers.md).
