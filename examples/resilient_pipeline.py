"""Retries, timeouts, caching and tolerant layers, with no dependencies.

Run it with ``uv run python examples/resilient_pipeline.py``.
"""

import itertools

from streamgraph import Layer, node

_calls = itertools.count(1)


@node(retries=3, backoff=0.1, timeout=2)
def fetch_price(symbol: str) -> float:
    """Pretend to call a flaky API: the first two attempts fail."""
    if next(_calls) <= 2:
        raise ConnectionError("temporary failure")
    return 42.0


@node(cache=True)
def tax_rate(country: str) -> float:
    """Look up a rate (slow, so it is cached by country)."""
    print(f"looking up {country} ...")
    return {"IT": 0.22, "DE": 0.19}.get(country, 0.0)


@node()
def broken_source(symbol: str) -> float:
    """Fail every time."""
    raise RuntimeError("this source is down")


prices = Layer(
    {"main": fetch_price, "backup": broken_source},
    name="prices",
    on_error="collect",  # one failing source does not lose the others
)

if __name__ == "__main__":
    result = prices("ACME")
    print(result)  # {'main': 42.0, 'backup': RuntimeError(...)}
    print(tax_rate("IT"), tax_rate("IT"))  # looked up once
