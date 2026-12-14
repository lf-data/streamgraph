"""Fixtures for live tests that call real LLM providers.

Credentials come from a ``.env`` file in the repository root (see
``.env.example``) or from the environment. Run them with::

    uv run pytest -m integration

Tests whose provider is not configured are skipped.
"""

import os
from pathlib import Path

import pytest
from dotenv import load_dotenv

try:  # live tests need LangChain (Python 3.11+); otherwise skip the folder
    import langchain  # noqa: F401
except ImportError:
    collect_ignore_glob = ["test_*.py"]

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

PROVIDERS = {
    "anthropic": (
        "ANTHROPIC_API_KEY",
        "STREAMGRAPH_ANTHROPIC_MODEL",
        "claude-haiku-5-5",
    ),
    "openai": ("OPENAI_API_KEY", "STREAMGRAPH_OPENAI_MODEL", None),
    "ollama": (None, "STREAMGRAPH_OLLAMA_MODEL", None),
}


def pytest_collection_modifyitems(items):
    """Mark every test in this folder as ``integration``."""
    here = Path(__file__).parent
    for item in items:
        if here in Path(str(item.fspath)).parents:
            item.add_marker(pytest.mark.integration)


def _model_id(provider: str) -> str:
    """Return ``provider:model`` or skip when it is not configured."""
    key_var, model_var, default = PROVIDERS[provider]
    if key_var and not os.environ.get(key_var):
        pytest.skip(f"{key_var} is not set")
    model = os.environ.get(model_var) or default
    if not model:
        pytest.skip(f"{model_var} is not set")
    # Accept both "gpt-x" and "openai:gpt-x" in the environment variable.
    return model if model.startswith(f"{provider}:") else f"{provider}:{model}"


@pytest.fixture(params=list(PROVIDERS))
def model(request):
    """Run the test once for every configured provider."""
    return _model_id(request.param)
