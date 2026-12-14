"""Follow a chain while it runs with ``stream`` and ``astream``.

Run it with ``uv run python examples/streaming_events.py``.
"""

import asyncio
import time

from streamgraph import node


@node()
def load(n: int) -> list:
    """Build the numbers."""
    time.sleep(0.2)
    return [list(range(n))]


@node()
def total(numbers: list) -> int:
    """Add them up."""
    time.sleep(0.2)
    return sum(numbers)


pipeline = (load >> total) | "report"


def show(event: dict) -> None:
    """Print one event."""
    if event["event"] == "result":
        print("result:", event["output"])
    else:
        print(f"{event['event']:>5}  {event['kind']} {event['name']}")


if __name__ == "__main__":
    for event in pipeline.stream(5):
        show(event)

    async def main() -> None:
        """Consume the async stream."""
        async for event in pipeline.astream(5):
            show(event)

    asyncio.run(main())
