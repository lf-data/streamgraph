# Async

Nodes can wrap `async def` functions. Use `await chain.acall(...)`: async
nodes are awaited, sync nodes run in worker threads and layer members run
concurrently.

```python
import asyncio
from streamgraph import node

@node
async def fetch(url: str) -> str: ...

result = asyncio.run((fetch >> [parse_a, parse_b] >> merge).acall(url))
```

`chain(...)` still works outside an event loop. Inside a running loop it
raises a clear error asking you to use `acall`.

Conditions of `ifnode` and `loopnode` can be async too.
