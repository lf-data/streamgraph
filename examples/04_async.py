"""Async nodes: ``acall`` awaits async nodes and threads sync ones.

Run it with ``uv run python examples/04_async.py``.
"""

import asyncio
import time

from streamgraph import Layer, ifnode, node


@node()
async def fetch(name: str) -> str:
    """Pretend to download something."""
    await asyncio.sleep(0.3)
    return name.upper()


@node()
def slow_sync(text: str) -> str:
    """Block for a moment: it runs in a worker thread."""
    time.sleep(0.3)
    return text + "!"


@node()
def join(a: str, b: str) -> str:
    """Join two texts."""
    return f"{a} {b}"


@ifnode(true_node=fetch, false_node=slow_sync)
async def is_short(text: str) -> bool:
    """Check the length asynchronously."""
    await asyncio.sleep(0.01)
    return len(text) < 5


async def main() -> None:
    """Run the pipelines."""
    start = time.perf_counter()
    result = await Layer([fetch, slow_sync]).acall("abc")
    # The two members ran at the same time: about 0.3 s, not 0.6 s.
    print(result, f"{time.perf_counter() - start:.2f}s")

    pipeline = [fetch, slow_sync] >> join
    print(await pipeline.acall("hello"))
    print(await is_short.acall("hi"), await is_short.acall("longer text"))

    # Several chains at once.
    results = await asyncio.gather(*(pipeline.acall(w) for w in "abc"))
    print(results)


if __name__ == "__main__":
    asyncio.run(main())
    # Outside an event loop, plain calls work with async nodes too.
    print(fetch("sync call"))
