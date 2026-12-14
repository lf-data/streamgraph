"""Tests for the HTTP transport and its security checks."""

import socket
import threading
import time

import pytest

pytest.importorskip("mcp")
pytest.importorskip("uvicorn")
httpx = pytest.importorskip("httpx2")
anyio = pytest.importorskip("anyio")
testclient = pytest.importorskip("starlette.testclient")

import uvicorn  # noqa: E402
from mcp import Client  # noqa: E402
from mcp.client.streamable_http import streamable_http_client  # noqa: E402

from streamgraph import node  # noqa: E402
from streamgraph.mcp_http import (  # noqa: E402
    build_http_app,
    generate_token,
    serve_http,
)
from streamgraph.mcp_server import serve  # noqa: E402

TOKEN = generate_token()
INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "1"},
    },
}
HEADERS = {
    "accept": "application/json, text/event-stream",
    "content-type": "application/json",
}


@node()
def add(a: int, b: int) -> int:
    """Add two integers."""
    return a + b


def make(**options):
    """Return a function that builds a fresh app (each runs once)."""
    return lambda: build_http_app([add], **options)


def post(factory, headers=None, base_url="http://127.0.0.1:8000"):
    """Send an initialize request to a new app."""
    headers = {**HEADERS, **(headers or {})}
    with testclient.TestClient(factory(), base_url=base_url) as client:
        return client.post("/mcp", json=INIT, headers=headers)


def test_generated_tokens_are_strong_and_unique():
    assert len(generate_token()) >= 40
    assert generate_token() != generate_token()


def test_token_is_required_and_checked():
    app = make(auth_token=TOKEN)
    missing = post(app)
    assert missing.status_code == 401
    assert "Bearer" in missing.headers["www-authenticate"]
    assert post(app, {"authorization": "Bearer nope"}).status_code == 401
    assert post(app, {"authorization": f"Basic {TOKEN}"}).status_code == 401
    ok = post(app, {"authorization": f"Bearer {TOKEN}"})
    assert ok.status_code == 200


def test_several_tokens_and_env_token(monkeypatch):
    other = generate_token()
    app = make(auth_token=[TOKEN, other])
    assert post(app, {"authorization": f"Bearer {other}"}).status_code == 200
    monkeypatch.setenv("STREAMGRAPH_MCP_TOKEN", other)
    app = make()
    assert post(app).status_code == 401
    assert post(app, {"authorization": f"Bearer {other}"}).status_code == 200


def test_custom_verifier_sync_and_async():
    async def verify(token):
        return token == "async-ok"

    app = make(token_verifier=verify)
    assert post(app, {"authorization": "Bearer async-ok"}).status_code == 200
    assert post(app, {"authorization": "Bearer bad"}).status_code == 401

    def broken(token):
        raise RuntimeError("database down")

    app = make(token_verifier=broken)
    assert post(app, {"authorization": "Bearer x"}).status_code == 401


def test_dns_rebinding_and_origin_are_blocked():
    app = make(auth_token=TOKEN)
    auth = {"authorization": f"Bearer {TOKEN}"}
    evil_host = post(app, auth, base_url="http://evil.example.com")
    assert evil_host.status_code in (400, 403, 421)
    evil_origin = post(app, {**auth, "origin": "http://evil.example.com"})
    assert evil_origin.status_code == 403


def test_network_server_needs_auth_hosts_and_tls():
    with pytest.raises(ValueError, match="authentication"):
        build_http_app([add], host="0.0.0.0", allowed_hosts=["a.com"])
    with pytest.raises(ValueError, match="allowed_hosts"):
        build_http_app([add], host="0.0.0.0", auth_token=TOKEN)
    with pytest.raises(ValueError, match="TLS"):
        serve_http(
            add, host="0.0.0.0", auth_token=TOKEN, allowed_hosts=["a.com"]
        )
    with pytest.raises(ValueError, match="together"):
        serve_http(add, ssl_certfile="cert.pem")
    # Properly configured: the app builds (TLS is checked by serve_http).
    app = make(host="0.0.0.0", auth_token=TOKEN, allowed_hosts=["a.com"])
    ok = post(
        app,
        {"authorization": f"Bearer {TOKEN}"},
        base_url="http://a.com",
    )
    assert ok.status_code == 200
    bad_host = post(
        app,
        {"authorization": f"Bearer {TOKEN}"},
        base_url="http://b.com",
    )
    assert bad_host.status_code != 200


def test_weak_tokens_are_rejected():
    with pytest.raises(ValueError, match="at least"):
        build_http_app([add], auth_token="short")


def test_unauthenticated_needs_an_explicit_opt_out():
    app = make(
        host="0.0.0.0", allowed_hosts=["a.com"], allow_unauthenticated=True
    )
    assert post(app, base_url="http://a.com").status_code == 200


def test_serve_validates_transport_options():
    with pytest.raises(ValueError, match="only for transport='http'"):
        serve(add, port=9000)
    with pytest.raises(ValueError, match="stdio"):
        serve(add, transport="smtp")


def _free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_real_client_over_http_with_token():
    """A real MCP client lists and calls tools through a running server."""
    port = _free_port()
    app = build_http_app([add], auth_token=TOKEN)
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.time() + 10
        while not server.started and time.time() < deadline:
            time.sleep(0.05)
        assert server.started
        url = f"http://127.0.0.1:{port}/mcp"

        async def scenario():
            http = httpx.AsyncClient(
                headers={"authorization": f"Bearer {TOKEN}"}
            )
            async with Client(
                streamable_http_client(url, http_client=http)
            ) as client:
                names = {t.name for t in (await client.list_tools()).tools}
                assert "add" in names
                result = await client.call_tool("add", {"a": 2, "b": 3})
                assert result.content[0].text == "5"

        anyio.run(scenario)
        denied = httpx.post(url, json=INIT, headers=HEADERS)
        assert denied.status_code == 401
    finally:
        server.should_exit = True
        thread.join(timeout=10)
