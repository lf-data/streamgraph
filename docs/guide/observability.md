# Tracing, streaming and logs

## Tracing

```python
from streamgraph import trace

with trace(capture_io=True) as t:
    chain(10)

print(t.summary())   # indented tree with durations and errors
t.to_dict()          # JSON-compatible spans
```

Spans follow the call into layer threads and async tasks. Without an
active trace the cost is one context-variable lookup per call.

## Streaming

```python
for event in chain.stream(10):                 # or: async for ... in chain.astream(10)
    print(event["event"], event.get("name"))   # start / end / error / result
```

Every node, chain and layer emits `start`, `end` (with its `output`) and
`error`, then the final `result`.

## Logs and run ids

```python
from streamgraph import enable_logging, current_run_id

enable_logging()       # colored JSON on stderr
```

Every log line of one execution carries the same `trace_id`
(`current_run_id()`). The library itself logs nothing until you call
`enable_logging()` or configure the `streamgraph` logger.

On Python 3.11+ errors get a note naming the node that raised them.
