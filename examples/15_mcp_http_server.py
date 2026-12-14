"""Serve MCP tools over HTTP, securely.

Three ways to run it:

    # 1. Local development: 127.0.0.1 only, with a token.
    uv run python examples/15_mcp_http_server.py

    # 2. On a network, with TLS certificate files.
    uv run python examples/15_mcp_http_server.py --public \
        --host mcp.example.com --cert fullchain.pem --key privkey.pem

    # 3. On a network behind a reverse proxy (nginx, Caddy, ...) that
    #    provides HTTPS.
    uv run python examples/15_mcp_http_server.py --public --proxy \
        --host mcp.example.com

The token comes from the ``STREAMGRAPH_MCP_TOKEN`` environment variable
(or ``.env``); if it is not set a new one is generated and printed once.
Test it with ``examples/16_mcp_http_client.py``.

Requires ``pip install "streamgraph-python[mcp]"``.
"""

import argparse
import os
from pathlib import Path

from dotenv import load_dotenv

from streamgraph import node
from streamgraph.mcp_http import generate_token, serve_http

load_dotenv(Path(__file__).resolve().parents[1] / ".env")


@node()
def add(a: int, b: int) -> int:
    """Add two integers."""
    return a + b


@node()
def shout(text: str) -> str:
    """Upper-case a text."""
    return text.upper()


def main() -> None:
    """Parse the options and start the server."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument(
        "--public",
        action="store_true",
        help="listen on all interfaces (needs --host, TLS or --proxy)",
    )
    parser.add_argument(
        "--host", help="public host name clients use, e.g. mcp.example.com"
    )
    parser.add_argument("--cert", help="TLS certificate (PEM)")
    parser.add_argument("--key", help="TLS private key (PEM)")
    parser.add_argument(
        "--proxy", action="store_true", help="a reverse proxy provides TLS"
    )
    args = parser.parse_args()

    token = os.environ.get("STREAMGRAPH_MCP_TOKEN")
    if not token:
        token = generate_token()
        print(f"Generated token (shown once): {token}")
        print("Set STREAMGRAPH_MCP_TOKEN to keep it between runs.")

    options = {"auth_token": token, "port": args.port}
    if args.public:
        if not args.host:
            parser.error("--public needs --host")
        options.update(
            host="0.0.0.0",  # listen on every interface
            allowed_hosts=[args.host, f"{args.host}:*"],
            ssl_certfile=args.cert,
            ssl_keyfile=args.key,
            behind_tls_proxy=args.proxy,
        )
    serve_http(add, shout, name="secure-tools", **options)


if __name__ == "__main__":
    main()
