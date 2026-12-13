"""Expose a small text-processing pipeline as an MCP server.

Run it from an MCP client configured with the command
``python examples/mcp_text_tools.py`` (stdio transport).
Requires ``pip install "streamgraph-python[mcp]"``.
"""

from collections import Counter

from streamgraph import node
from streamgraph.mcp_server import serve

PUNCTUATION = ".,;:!?\"'()"


@node()
def tokenize(text: str, lowercase: bool = True) -> list:
    """Split a text into words and count them.

    Args:
        text: The text to analyse.
        lowercase: Ignore letter case when counting.
    """
    words = [word.strip(PUNCTUATION) for word in text.split()]
    words = [word.lower() if lowercase else word for word in words if word]
    return [words]


@node()
def statistics(words):
    """Summarize word counts."""
    counts = Counter(words)
    return {
        "words": len(words),
        "unique": len(counts),
        "top": counts.most_common(5),
    }


if __name__ == "__main__":
    serve(
        (tokenize >> statistics) | "text_statistics",
        name="text-tools",
        instructions="Use text_statistics to count words in a text.",
    )
