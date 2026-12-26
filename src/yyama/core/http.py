"""The HTTP client for GitHub and for `llama-server`.

A function that uses HTTP gets an `httpx.Client` as a parameter. Tests make one with
`create_client(transport=httpx.MockTransport(...))`, so that no request goes to the network.
Hugging Face is not here: `huggingface_hub` has its own client.
"""

from collections.abc import Mapping
from functools import cache
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import httpx

DEFAULT_TIMEOUT = 30.0
"""Seconds for connect, read and write. A download sets its own limits."""


@cache
def _user_agent() -> str:
    # Made at the first client and not at import: the version needs `importlib.metadata`,
    # which takes about 70 ms to load, and `yyama ps` with no server makes no client.
    from yyama import __version__

    return f"yyama/{__version__}"


def __getattr__(name: str) -> str:
    # `USER_AGENT` is `yyama/<version>`: a generic client name, with no personal data. GitHub
    # refuses a request with no User-Agent.
    if name == "USER_AGENT":
        return _user_agent()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def create_client(
    *,
    transport: "httpx.BaseTransport | None" = None,
    timeout: "float | httpx.Timeout" = DEFAULT_TIMEOUT,
    headers: Mapping[str, str] | None = None,
    base_url: str = "",
    trust_env: bool = True,
) -> "httpx.Client":
    """Make an HTTP client with the yyama User-Agent.

    Close it after use (`with create_client() as client:`).

    Args:
        transport: None for the network. Tests give `httpx.MockTransport`.
        timeout: Seconds, or an `httpx.Timeout`.
        headers: More headers. Add a token only for the host it is for (for example
            `GITHUB_TOKEN` only for `api.github.com`), so it does not leak to another host.
        base_url: Prefix for relative request URLs.
        trust_env: True to use the proxy settings of the environment (`HTTP_PROXY`,
            `ALL_PROXY`, the system proxy of Windows), which a request to GitHub needs.
            Give False for a client that talks to a local `llama-server`: `httpx` does not
            keep a loopback address away from the proxy by itself.
    """
    # `httpx` is imported here, not at the top: it takes about 0.1 s to load (it loads `click`
    # and Rich for its own command line), and the TUI and `yyama ps` import modules that use
    # this function long before they make a client, or never.
    import httpx

    all_headers = {"User-Agent": _user_agent(), **(headers or {})}
    return httpx.Client(
        transport=transport,
        timeout=timeout,
        headers=all_headers,
        base_url=base_url,
        follow_redirects=True,
        trust_env=trust_env,
    )
