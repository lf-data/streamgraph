"""LLM nodes inside chains, layers, conditions and loops, and as tools.

Everything composes: an LLM node is a plain node. The last part exposes
a mixed pipeline to a second LLM as a tool.

Run it with ``uv run python examples/14_llm_in_pipelines.py``.
"""

from _env import require_key

from streamgraph import Layer, Tool, ifnode, loopnode, node
from streamgraph.llm import llm_node

MODEL = require_key()

classify = llm_node(
    "Reply with exactly one word, 'question' or 'statement', for: {text}",
    MODEL,
    name="classify",
)
answer = llm_node("Answer briefly: {text}", MODEL, name="answer")
acknowledge = llm_node(
    "Acknowledge this statement in one short sentence: {text}",
    MODEL,
    name="acknowledge",
)
shorten = llm_node(
    "Rewrite in at most 15 words, keep the meaning, no preamble:\n{text}",
    MODEL,
    name="shorten",
)
tweet = llm_node("Write a tweet about: {text}", MODEL, name="tweet")
headline = llm_node("Write a headline about: {text}", MODEL, name="headline")


@ifnode(true_node=answer, false_node=acknowledge)
def is_question(text: str) -> bool:
    """Say if the text ends with a question mark."""
    return text.strip().endswith("?")


@loopnode(loop_node=shorten, max_iterations=5)
def short_enough(text: str) -> bool:
    """Stop when the text has at most 15 words."""
    return len(text.split()) <= 15


@node()
def clean(text: str) -> str:
    """Trim the text."""
    return text.strip()


if __name__ == "__main__":
    # Branch on the input.
    print(is_question("What is the capital of Italy?"))
    print(is_question("I just moved to Rome."))

    # Loop until the model's output is short enough.
    long_text = (
        "The library lets you compose ordinary Python functions into "
        "pipelines, run them in parallel, and expose any of them as a tool "
        "that a language model or an MCP client can call by name."
    )
    print(short_enough(long_text))

    # Parallel LLM calls, then plain code.
    social = (
        clean >> Layer({"tweet": tweet, "headline": headline})
    ) | "social"
    print(social("  a new Python library for pipelines  "))

    # The whole pipeline is a tool for another model.
    manager = llm_node(
        "{request}",
        MODEL,
        tools=[social, Tool(is_question, name="respond")],
    )
    print(
        manager(
            "Write social posts about our new Python library for pipelines."
        )
    )
