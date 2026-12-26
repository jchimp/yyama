"""URLs, the free-port check and the health check of a server."""

import socket
import sys
from collections.abc import Callable
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    import httpx

HEALTH_TIMEOUT = 2.0
"""Seconds for one health request. A loading server answers at once (503)."""

_CONNECT_TIMEOUT = 0.3

type ServerState = Literal["loading", "ready", "not responding"]
"""Answer of `GET /health`: 200 is `ready`, 503 is `loading` (the model loads), anything else
or no answer is `not responding`."""

type PortCheckFn = Callable[[str, int], bool]
"""Gets a host and a port; returns True when a server can listen there now."""


def connect_host(host: str) -> str:
    """Return the address that a client on this machine uses to reach a server on `host`.

    Args:
        host: The listen address of the server, for example `0.0.0.0`.
    """
    if host == "0.0.0.0":
        return "127.0.0.1"
    if host in ("::", "[::]"):
        return "::1"
    return host


def server_url(host: str, port: int) -> str:
    """Return the root URL of a server, as a client on this machine reaches it."""
    reachable = connect_host(host)
    # An IPv6 address needs brackets in a URL.
    if ":" in reachable and not reachable.startswith("["):
        reachable = f"[{reachable}]"
    return f"http://{reachable}:{port}"


def openai_base_url(host: str, port: int) -> str:
    """Return the base URL of the OpenAI-compatible API (`/v1/chat/completions`, ...)."""
    return f"{server_url(host, port)}/v1"


def _can_bind(host: str, port: int) -> bool:
    try:
        family, kind, proto, _, address = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)[0]
    except OSError:
        return False
    with socket.socket(family, kind, proto) as probe:
        if sys.platform == "win32":
            # Without it, Windows lets this bind share a port that another program holds.
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            probe.bind(address)
        except OSError:
            return False
    return True


def _something_listens(host: str, port: int) -> bool:
    try:
        with socket.create_connection((connect_host(host), port), timeout=_CONNECT_TIMEOUT):
            return True
    except OSError:
        return False


def is_port_free(host: str, port: int) -> bool:
    """Return True when a server can listen on this host and port now.

    A bind alone is not enough on Windows: a bind to `127.0.0.1` can succeed while another
    program listens on the same port on `0.0.0.0`. So a connect is tried too.

    Args:
        host: The listen address.
        port: The port.
    """
    return _can_bind(host, port) and not _something_listens(host, port)


def open_health_client() -> "httpx.Client":
    """Make the HTTP client of the health check. The caller closes it."""
    # `httpx` is imported here and in `probe_health`, not at the top: it takes about 0.1 s to
    # load, and `yyama ps` and `run` import this module but need a client only when a server
    # is recorded.
    from yyama.core.http import create_client

    # No proxy settings: with `HTTP_PROXY` set, the request to the local server would go to
    # the proxy, and a server that works would show as not ready.
    return create_client(timeout=HEALTH_TIMEOUT, trust_env=False)


def probe_health(client: "httpx.Client", host: str, port: int) -> ServerState:
    """Ask `GET /health` of a server.

    Args:
        client: The HTTP client.
        host: The listen address of the server.
        port: Its port.
    """
    import httpx

    try:
        response = client.get(f"{server_url(host, port)}/health")
    except httpx.HTTPError:
        # The socket is not open yet, or the request timed out.
        return "not responding"
    if response.status_code == 200:
        return "ready"
    return "loading" if response.status_code == 503 else "not responding"
