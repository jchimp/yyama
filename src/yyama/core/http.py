"""The HTTP client for GitHub and for `llama-server`.

A function that uses HTTP gets an `httpx.Client` as a parameter. Tests make one with
`create_client(transport=httpx.MockTransport(...))`, so that no request goes to the network.
Hugging Face is not here: `huggingface_hub` has its own client.
"""

from collections.abc import Mapping

import httpx

from yyama import __version__

USER_AGENT = f"yyama/{__version__}"
"""Generic client name, with no personal data. GitHub refuses a request with no User-Agent."""

DEFAULT_TIMEOUT = 30.0
"""Seconds for connect, read and write. A download sets its own limits."""


def create_client(
    *,
    transport: httpx.BaseTransport | None = None,
    timeout: float | httpx.Timeout = DEFAULT_TIMEOUT,
    headers: Mapping[str, str] | None = None,
    base_url: str = "",
) -> httpx.Client:
    """Make an HTTP client with the yyama User-Agent.

    Close it after use (`with create_client() as client:`).

    Args:
        transport: None for the network. Tests give `httpx.MockTransport`.
        timeout: Seconds, or an `httpx.Timeout`.
        headers: More headers. Add a token only for the host it is for (for example
            `GITHUB_TOKEN` only for `api.github.com`), so it does not leak to another host.
        base_url: Prefix for relative request URLs.
    """
    all_headers = {"User-Agent": USER_AGENT, **(headers or {})}
    return httpx.Client(
        transport=transport,
        timeout=timeout,
        headers=all_headers,
        base_url=base_url,
        follow_redirects=True,
    )
