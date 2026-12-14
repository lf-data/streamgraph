# MCP server

```bash
pip install "streamgraph-python[mcp]"
```

```python
from streamgraph import node
from streamgraph.mcp_server import serve

@node
def words(text: str) -> list:
    """Split a text into words."""
    return [text.split()]

serve(words, name="text-tools")        # stdio, for Claude Desktop / Claude Code
```

Add it to an MCP client as a stdio server that runs
`python path/to/server.py`. Calls use the async path, so slow chains never
block the server, and errors come back as tool errors naming the node that
failed.

For a server reachable over the network see [HTTP, securely](#http-securely) below.

## Let the AI build its own pipelines

By default the server also offers three tools:

| Tool | What it does |
| --- | --- |
| `run_pipeline` | Assemble a pipeline from your tools and run it once. |
| `create_pipeline` | Save it as a new tool with a name and description. |
| `delete_pipeline` | Remove a tool created that way. |

The pipeline format is described in [Composing pipelines](compose.md) and
in the tools' own descriptions, so the model learns it from the server.
Created tools live until the server stops. Disable the feature with
`serve(..., compose=False)`.

```python
# What the model sends to run_pipeline:
{"pipeline": {"sequence": ["tokenize",
                           {"parallel": {"counts": "count_words",
                                         "top": "longest"}}]},
 "arguments": {"text": "the cat and the dog"}}
```

See `examples/08_mcp_server.py` and `examples/09_mcp_client.py`.

## HTTP, securely

```python
from streamgraph.mcp_http import generate_token, serve_http

token = generate_token()                  # keep it secret, e.g. in an env var
serve_http(words, auth_token=token)       # http://127.0.0.1:8000/mcp
# or: serve(words, transport="http", auth_token=token)
```

Clients send `Authorization: Bearer <token>`. The defaults protect a server
that runs on your own machine:

- it listens on `127.0.0.1` only;
- `Host` and `Origin` headers are checked, which blocks DNS rebinding
  attacks from web pages;
- tokens must have 24+ characters, are compared in constant time and are
  never logged; a missing or wrong token gets `401` before any tool runs.

### Listening on a network

To use `host="0.0.0.0"` (or any non-loopback address) the library
**refuses to start** unless all of this is configured:

| Requirement | Option |
| --- | --- |
| Authentication | `auth_token=` (one or more tokens, or the `STREAMGRAPH_MCP_TOKEN` variable) and/or `token_verifier=` (your own check, e.g. a JWT) |
| Valid host names | `allowed_hosts=["mcp.example.com"]` |
| Encryption | `ssl_certfile=` and `ssl_keyfile=`, or `behind_tls_proxy=True` when a reverse proxy provides HTTPS |

```python
serve_http(
    words,
    host="0.0.0.0",
    port=443,
    auth_token=os.environ["STREAMGRAPH_MCP_TOKEN"],
    allowed_hosts=["mcp.example.com"],
    ssl_certfile="fullchain.pem",
    ssl_keyfile="privkey.pem",
)
```

Bearer tokens sent over plain HTTP can be read by anyone on the path, so
TLS is not optional. `allow_unauthenticated=True` exists for networks you
fully trust and logs a warning.

!!! warning "Things to know"
    - `create_pipeline` saves pipelines for **every** client of the server.
      Use `compose=False` if clients should not share or build pipelines.
    - Every client holding a token can call every registered tool. Expose
      only nodes that are safe for all of them.
    - Browser clients need `allowed_origins=[...]`; other clients send no
      `Origin` header and are not affected.
    - The server has no rate limiting: put a reverse proxy in front of it
      for public deployments.

### Any ASGI server

`build_http_app(...)` returns a standard ASGI app with the same checks, so
you can run it with uvicorn or hypercorn yourself, or mount it in a larger
application:

```python
from streamgraph.mcp_http import build_http_app

app = build_http_app([words], host="0.0.0.0", auth_token=token,
                     allowed_hosts=["mcp.example.com"])
# uvicorn my_module:app --proxy-headers
```

The app must run its lifespan once, so create one app per process.
See `examples/15_mcp_http_server.py` and `examples/16_mcp_http_client.py`.
