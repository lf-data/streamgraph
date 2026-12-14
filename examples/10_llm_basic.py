"""LLM nodes: prompt templates, system prompts, async, model options.

Requires ``pip install "streamgraph-python[llm]"`` plus your provider's
package, and the keys in ``.env`` (see ``_env.py``).

Run it with ``uv run python examples/10_llm_basic.py``.
"""

import asyncio

from _env import require_key

from streamgraph import node
from streamgraph.llm import llm_node

MODEL = require_key()

summarize = llm_node(
    "Summarize in one sentence:\n\n{text}",
    MODEL,
    name="summarize",
    description="Summarize a text in one sentence.",
    system="You are concise.",
)
translate = llm_node(
    "Translate into {language}, answer with the translation only:\n\n{text}",
    MODEL,
    name="translate",
)


@node()
def shout(text: str) -> str:
    """Upper-case a text."""
    return text.upper()


if __name__ == "__main__":
    article = (
        "StreamGraph composes Python functions into pipelines and exposes "
        "them as tools for language models and MCP servers."
    )
    print("one node:", summarize(article))
    print("two fields:", translate(article, "Italian"))

    # An LLM node is a normal node: it chains with plain functions.
    pipeline = (summarize >> shout) | "loud_summary"
    print("chain:", pipeline(article))

    # Its tool schema comes from the prompt fields.
    print("schema:", translate.as_tool().input_schema["required"])

    # Native async API.
    async def main() -> None:
        """Two calls at the same time."""
        print(
            await asyncio.gather(
                summarize.acall(article), pipeline.acall(article)
            )
        )

    asyncio.run(main())
