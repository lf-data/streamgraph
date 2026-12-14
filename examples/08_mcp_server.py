"""An MCP server where the AI can also build its own pipelines.

Besides the registered tools it offers ``run_pipeline``,
``create_pipeline`` and ``delete_pipeline``. Use it from an MCP client
(Claude Desktop, Claude Code) with the command
``python examples/08_mcp_server.py``, or see 09_mcp_client.py.

Requires ``pip install "streamgraph-python[mcp]"``.
"""

from collections import Counter

from streamgraph import node
from streamgraph.mcp_server import build_server, serve

PUNCTUATION = ".,;:!?\"'()"


@node()
def tokenize(text: str, lowercase: bool = True) -> list:
    """Split a text into words.

    Args:
        text: The text to analyse.
        lowercase: Ignore letter case.
    """
    words = [word.strip(PUNCTUATION) for word in text.split()]
    return [[w.lower() if lowercase else w for w in words if w]]


@node()
def count_words(words: list) -> dict:
    """Count how many times each word appears."""
    return dict(Counter(words))


@node()
def longest(words: list) -> str:
    """Return the longest word."""
    return max(words, key=len)


@node()
def is_long(words: list) -> bool:
    """Say if there are more than 20 words."""
    return len(words) > 20


tools = [tokenize, count_words, longest, is_long]


def make_server():
    """Build the server (used by 09_mcp_client.py)."""
    return build_server(tools, name="text-tools")


if __name__ == "__main__":
    serve(*tools, name="text-tools")
    # serve(*tools, compose=False)  # only the registered tools
