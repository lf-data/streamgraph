"""Serve MCP tools over HTTP (Streamable HTTP), secure by default.

Requires the optional dependency ``pip install "streamgraph-python[mcp]"``.

The defaults are safe for a server running on your own machine: it listens
on ``127.0.0.1`` only and rejects requests whose ``Host`` or ``Origin`` do
not match (protection against DNS rebinding from a web page). To listen on
a network address you must say how it is protected:

* authentication, with a bearer token (`generate_token`) or your own
  ``token_verifier``;
* ``allowed_hosts``: the host names clients use to reach the server;
* TLS, with ``ssl_certfile`` and ``ssl_keyfile``, or ``behind_tls_proxy``
  when a reverse proxy terminates TLS in front of the server.

If one is missing, `build_http_app` and `serve_http` raise ``ValueError``
instead of starting an exposed server.

Example:
    >>> from streamgraph.mcp_http import generate_token, serve_http
    >>> token = generate_token()
    >>> serve_http(add, auth_token=token)          # http://127.0.0.1:8000/mcp

    Clients send ``Authorization: Bearer <token>``.

Functions:
    generate_token(): Create a strong random bearer token.
    build_http_app(tools, ...): Build the ASGI app (for uvicorn, a proxy,
        or any ASGI server).
    serve_http(*tools, ...): Build the app and run it with uvicorn.
"""

import hashlib
import hmac
import inspect
import ipaddress
import logging
import os
import secrets
from typing import (
    Any,
    Awaitable,
    Callable,
    Iterable,
    List,
    Optional,
    Sequence,
    Union,
)

from .components import Base
from .schema import Tool, Toolkit

try:
    from mcp.server.transport_security import TransportSecuritySettings
except ImportError as exc:  # pragma: no cover - depends on the install
    raise ImportError(
        "streamgraph.mcp_http needs the MCP SDK: "
        'pip install "streamgraph-python[mcp]"'
    ) from exc

from .mcp_server import build_server

__all__ = ["generate_token", "build_http_app", "serve_http"]

logger = logging.getLogger(__name__)

TOKEN_ENV = "STREAMGRAPH_MCP_TOKEN"
MIN_TOKEN_LENGTH = 24
_LOOPBACK_NAMES = {"localhost"}

TokenVerifier = Callable[[str], Union[bool, Awaitable[bool]]]


def generate_token() -> str:
    """Create a strong random bearer token (256 bits, URL-safe)."""
    return secrets.token_urlsafe(32)


def _is_loopback(host: str) -> bool:
    """Return True for addresses only this machine can reach."""
    if host in _LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


def _digest(token: str) -> bytes:
    """Hash a token so comparisons take the same time for any length."""
    return hashlib.sha256(token.encode("utf-8")).digest()


def _clean_tokens(auth_token: Union[None, str, Iterable[str]]) -> List[str]:
    """Return the configured tokens, checking that they are strong."""
    if auth_token is None:
        auth_token = os.environ.get(TOKEN_ENV) or None
    if auth_token is None:
        return []
    tokens = [auth_token] if isinstance(auth_token, str) else list(auth_token)
    for token in tokens:
        if not isinstance(token, str) or len(token) < MIN_TOKEN_LENGTH:
            raise ValueError(
                f"Bearer tokens must be at least {MIN_TOKEN_LENGTH} "
                "characters; create one with generate_token()"
            )
    return tokens


class BearerAuthMiddleware:
    """ASGI middleware that requires ``Authorization: Bearer <token>``.

    Tokens are compared in constant time and never logged. Requests
    without a valid token get ``401`` before they reach the MCP server.
    """

    def __init__(
        self,
        app: Any,
        tokens: Sequence[str] = (),
        verifier: Optional[TokenVerifier] = None,
    ) -> None:
        """Wrap an ASGI app.

        Args:
            app (Any): The ASGI app to protect.
            tokens (Sequence[str]): Accepted static tokens.
            verifier (Optional[TokenVerifier]): A function (sync or async)
                that receives the token and returns True if it is valid,
                for example to check a JWT.
        """
        self.app = app
        self._digests = [_digest(token) for token in tokens]
        self._verifier = verifier

    @staticmethod
    def _bearer(scope: Any) -> Optional[str]:
        """Extract the bearer token from the request headers."""
        for key, value in scope.get("headers", []):
            if key == b"authorization":
                scheme, _, token = value.decode("latin-1").partition(" ")
                if scheme.lower() == "bearer" and token.strip():
                    return token.strip()
        return None

    async def _valid(self, token: Optional[str]) -> bool:
        """Return True if the token is accepted."""
        if token is None:
            return False
        digest = _digest(token)
        matched = False
        for known in self._digests:  # no early exit: constant work
            matched |= hmac.compare_digest(digest, known)
        if matched:
            return True
        if self._verifier is None:
            return False
        try:
            outcome = self._verifier(token)
            if inspect.isawaitable(outcome):
                outcome = await outcome
            return outcome is True
        except Exception:  # noqa: BLE001 - a broken verifier denies access
            logger.exception("Token verifier failed")
            return False

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        """Check the token of every HTTP request."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if await self._valid(self._bearer(scope)):
            await self.app(scope, receive, send)
            return
        body = b'{"error": "unauthorized"}'
        await send(
            {
                "type": "http.response.start",
                "status": 401,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                    (b"www-authenticate", b'Bearer realm="streamgraph"'),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


def _security(
    host: str,
    allowed_hosts: Optional[Sequence[str]],
    allowed_origins: Optional[Sequence[str]],
) -> Optional[TransportSecuritySettings]:
    """Build the Host and Origin checks for the transport."""
    if _is_loopback(host):
        if not allowed_hosts and not allowed_origins:
            return None  # the SDK protects loopback servers by default
        hosts = ["127.0.0.1:*", "localhost:*", "[::1]:*"]
        origins = [
            "http://127.0.0.1:*",
            "http://localhost:*",
            "http://[::1]:*",
        ]
    else:
        if not allowed_hosts:
            raise ValueError(
                f"Listening on {host!r} needs allowed_hosts: the host "
                "names clients use, for example ['mcp.example.com'] "
                "(it blocks DNS rebinding attacks)"
            )
        hosts, origins = [], []
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=hosts + list(allowed_hosts or []),
        allowed_origins=origins + list(allowed_origins or []),
    )


def build_http_app(
    tools: Union[Toolkit, Sequence[Union[Base, Tool]]],
    name: str = "streamgraph",
    instructions: Optional[str] = None,
    version: str = "",
    compose: bool = True,
    *,
    host: str = "127.0.0.1",
    path: str = "/mcp",
    auth_token: Union[None, str, Iterable[str]] = None,
    token_verifier: Optional[TokenVerifier] = None,
    allowed_hosts: Optional[Sequence[str]] = None,
    allowed_origins: Optional[Sequence[str]] = None,
    allow_unauthenticated: bool = False,
) -> Any:
    """Build the ASGI app that serves the tools over HTTP.

    Use it to run the server with any ASGI server (uvicorn, hypercorn) or
    to mount it in a bigger application. ``host`` is the address the app
    will be reachable on; it decides which protections are required.

    Args:
        tools (Union[Toolkit, Sequence[Union[Base, Tool]]]): What to
            expose, as in `streamgraph.mcp_server.build_server`.
        name (str): The server name shown to clients.
        instructions (Optional[str]): Guidance for the model.
        version (str): The server version shown to clients.
        compose (bool): Let the model build its own pipelines. The
            pipelines it saves are shared by every client of the server.
        host (str): The address the server listens on.
        path (str): The URL path of the MCP endpoint.
        auth_token (Union[None, str, Iterable[str]]): One or more bearer
            tokens of at least 24 characters (see `generate_token`). When
            omitted, the ``STREAMGRAPH_MCP_TOKEN`` environment variable is
            used if set.
        token_verifier (Optional[TokenVerifier]): A function that receives
            a token and returns True if it is valid (sync or async), for
            JWTs or a token database. Can be combined with ``auth_token``.
        allowed_hosts (Optional[Sequence[str]]): Accepted ``Host`` header
            values, for example ``"mcp.example.com"`` or
            ``"mcp.example.com:*"``. Required when ``host`` is not a
            loopback address.
        allowed_origins (Optional[Sequence[str]]): Accepted ``Origin``
            values for browser clients. Requests with another Origin are
            rejected; clients that send none (SDKs, curl) are unaffected.
        allow_unauthenticated (bool): Allow a non-loopback server with no
            authentication. Only for networks you fully trust.

    Returns:
        Any: A Starlette (ASGI) application.

    Raises:
        ValueError: If ``host`` is not loopback and authentication or
            ``allowed_hosts`` is missing, or a token is too short.
    """
    tokens = _clean_tokens(auth_token)
    protected = bool(tokens) or token_verifier is not None
    if not protected:
        if not _is_loopback(host) and not allow_unauthenticated:
            raise ValueError(
                f"Listening on {host!r} needs authentication: pass "
                "auth_token (see generate_token()) or token_verifier, or "
                "allow_unauthenticated=True on a trusted network"
            )
        logger.warning(
            "MCP HTTP server without authentication: any process that can "
            "reach it can call every tool"
        )
    security = _security(host, allowed_hosts, allowed_origins)
    server = build_server(
        tools,
        name=name,
        instructions=instructions,
        version=version,
        compose=compose,
    )
    app = server.streamable_http_app(
        streamable_http_path=path, host=host, transport_security=security
    )
    if protected:
        app.add_middleware(
            BearerAuthMiddleware, tokens=tokens, verifier=token_verifier
        )
    return app


def serve_http(
    *tools: Union[Base, Tool, Toolkit],
    name: str = "streamgraph",
    instructions: Optional[str] = None,
    compose: bool = True,
    host: str = "127.0.0.1",
    port: int = 8000,
    path: str = "/mcp",
    auth_token: Union[None, str, Iterable[str]] = None,
    token_verifier: Optional[TokenVerifier] = None,
    allowed_hosts: Optional[Sequence[str]] = None,
    allowed_origins: Optional[Sequence[str]] = None,
    ssl_certfile: Optional[str] = None,
    ssl_keyfile: Optional[str] = None,
    behind_tls_proxy: bool = False,
    allow_unauthenticated: bool = False,
) -> None:
    """Serve the tools over HTTP with uvicorn.

    By default it listens on ``127.0.0.1:8000`` at ``/mcp``. To listen on
    a network address (``host="0.0.0.0"``) you must also give a bearer
    token or ``token_verifier``, ``allowed_hosts`` and TLS (certificate
    files, or ``behind_tls_proxy=True`` when a reverse proxy provides it):
    bearer tokens sent over plain HTTP can be read by anyone on the path.

    Args:
        *tools (Union[Base, Tool, Toolkit]): What to expose.
        name (str): The server name shown to clients.
        instructions (Optional[str]): Guidance for the model.
        compose (bool): Let the model build its own pipelines.
        host (str): The address to listen on.
        port (int): The port to listen on.
        path (str): The URL path of the MCP endpoint.
        auth_token (Union[None, str, Iterable[str]]): Bearer token(s); see
            `build_http_app`.
        token_verifier (Optional[TokenVerifier]): Custom token check.
        allowed_hosts (Optional[Sequence[str]]): Accepted ``Host`` values.
        allowed_origins (Optional[Sequence[str]]): Accepted ``Origin``
            values for browser clients.
        ssl_certfile (Optional[str]): TLS certificate (PEM) file.
        ssl_keyfile (Optional[str]): TLS private key (PEM) file.
        behind_tls_proxy (bool): A reverse proxy serves the public HTTPS
            and forwards to this server.
        allow_unauthenticated (bool): Allow a non-loopback server with no
            authentication. Only for networks you fully trust.

    Raises:
        ValueError: If the configuration would expose the server
            insecurely (see `build_http_app`), or only one of the
            certificate files is given.
    """
    if bool(ssl_certfile) != bool(ssl_keyfile):
        raise ValueError("ssl_certfile and ssl_keyfile must be given together")
    if not _is_loopback(host) and not ssl_certfile and not behind_tls_proxy:
        raise ValueError(
            f"Listening on {host!r} needs TLS: pass ssl_certfile and "
            "ssl_keyfile, or behind_tls_proxy=True if a reverse proxy "
            "terminates HTTPS"
        )
    if len(tools) == 1 and isinstance(tools[0], Toolkit):
        kit: Union[Toolkit, List[Any]] = tools[0]
    else:
        kit = [t for t in tools if not isinstance(t, Toolkit)]
    app = build_http_app(
        kit,
        name=name,
        instructions=instructions,
        compose=compose,
        host=host,
        path=path,
        auth_token=auth_token,
        token_verifier=token_verifier,
        allowed_hosts=allowed_hosts,
        allowed_origins=allowed_origins,
        allow_unauthenticated=allow_unauthenticated,
    )
    import uvicorn

    uvicorn.run(
        app,
        host=host,
        port=port,
        ssl_certfile=ssl_certfile,
        ssl_keyfile=ssl_keyfile,
        log_level="warning",
        server_header=False,
    )
