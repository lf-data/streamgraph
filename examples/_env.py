"""Shared setup for the LLM examples: load ``.env`` and pick a model.

Put your keys in a ``.env`` file in the repository root (see
``.env.example``). Choose the model with ``STREAMGRAPH_EXAMPLE_MODEL``,
for example ``anthropic:claude-haiku-5-5``, ``openai:<model>`` or
``ollama:llama3.2``; the default is Anthropic's Haiku.
"""

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

# Windows consoles default to a legacy encoding that garbles model output.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

MODEL = os.environ.get("STREAMGRAPH_EXAMPLE_MODEL", "openai:gpt-6.1-terra")


def require_key() -> str:
    """Return the model id, or stop with a hint if its key is missing."""
    provider = MODEL.split(":", 1)[0]
    key = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}.get(
        provider
    )
    if key and not os.environ.get(key):
        sys.exit(f"Set {key} in .env to run this example (model: {MODEL}).")
    return MODEL
