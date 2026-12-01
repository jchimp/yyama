"""Release lookup on GitHub for `ggml-org/llama.cpp` (PRD 4.1)."""

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, UrlConstraints, ValidationError

from yyama.core.errors import YyamaError
from yyama.core.store import describe_validation_error
from yyama.installer.assets import has_binary_assets

if TYPE_CHECKING:
    import httpx

LLAMA_REPO = "ggml-org/llama.cpp"
API_HOST = "api.github.com"
API_BASE = f"https://{API_HOST}/repos/{LLAMA_REPO}"
TOKEN_ENV_VAR = "GITHUB_TOKEN"

NIGHTLY_POINTER_ASSET = "nightly-tag.txt"
"""A stable release (for example `v1.1.0`) has no binaries. It has this small text asset, which
holds the tag of the build release (for example `b12774`) that has them."""

_TAG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,60}$")

type HttpsUrl = Annotated[HttpUrl, UrlConstraints(allowed_schemes=["https"])]


class ReleaseAsset(BaseModel):
    """One file of a release. GitHub sends more fields; they are ignored."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    name: Annotated[str, Field(min_length=1)]
    size: Annotated[int, Field(ge=0)]
    browser_download_url: HttpsUrl
    digest: str | None = None
    """`sha256:<hex>`. Old releases do not have it."""


class Release(BaseModel):
    """One release of llama.cpp."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    tag_name: Annotated[str, Field(min_length=1)]
    prerelease: bool = False
    assets: list[ReleaseAsset]


def check_tag(tag: str) -> str:
    """Check a release tag. It goes into a URL and into a folder name.

    Raises:
        YyamaError: The tag has characters other than letters, digits, `.`, `_` and `-`.
    """
    if not _TAG.match(tag):
        raise YyamaError(f"'{tag}' is not a valid release tag.", "An example is b6123.")
    return tag


def _api_headers(url: str, env: Mapping[str, str]) -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    # `httpx` is imported in the functions, not at the top: the TUI imports this module at
    # start, and `httpx` takes about 0.1 s to load. See `yyama.core.http`.
    import httpx

    token = env.get(TOKEN_ENV_VAR, "").strip()
    # The token is for the API host only; it must never reach a download host.
    if token and httpx.URL(url).host == API_HOST:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _get(client: "httpx.Client", url: str, headers: Mapping[str, str]) -> "httpx.Response":
    import httpx

    try:
        return client.get(url, headers=dict(headers))
    except httpx.HTTPError as error:
        raise YyamaError(
            f"Could not reach GitHub: {error}", "Check the network connection."
        ) from error


def fetch_release(
    client: "httpx.Client", tag: str | None = None, *, env: Mapping[str, str] | None = None
) -> Release:
    """Get one release from the GitHub API.

    Args:
        client: The HTTP client. Tests give one with `httpx.MockTransport`.
        tag: The release tag. None means the release that GitHub marks as latest.
        env: The environment, for `GITHUB_TOKEN`. None means `os.environ`.

    Raises:
        YyamaError: The tag is not valid, the release does not exist, the rate limit is
            reached, the network fails, or the response has an unexpected shape.
    """
    environment = os.environ if env is None else env
    url = f"{API_BASE}/releases/latest"
    if tag is not None:
        url = f"{API_BASE}/releases/tags/{check_tag(tag)}"
    response = _get(client, url, _api_headers(url, environment))
    status = response.status_code
    if status == 404:
        raise YyamaError(
            f"{LLAMA_REPO} has no latest release."
            if tag is None
            else f"Release '{tag}' was not found in {LLAMA_REPO}."
        )
    if status == 401:
        raise YyamaError(
            f"GitHub rejected the token in {TOKEN_ENV_VAR}.", "Unset it or replace it."
        )
    if status in (403, 429):
        raise YyamaError(
            f"GitHub refused the request (HTTP {status}). This is usually the API rate limit.",
            f"Wait, or set {TOKEN_ENV_VAR} to a GitHub token to get a higher limit.",
        )
    if status >= 400:
        raise YyamaError(f"GitHub API request failed with HTTP {status}.")
    try:
        return Release.model_validate_json(response.content)
    except ValidationError as error:
        raise YyamaError(
            f"GitHub release data has an unexpected shape: {describe_validation_error(error)}"
        ) from error


@dataclass(frozen=True)
class ResolvedRelease:
    """The release that has the binaries.

    Attributes:
        release: The release with the binaries.
        pointed_from: The tag of the stable release that pointed to it, when there was one.
    """

    release: Release
    pointed_from: str | None = None


def resolve_release(
    client: "httpx.Client", tag: str | None = None, *, env: Mapping[str, str] | None = None
) -> ResolvedRelease:
    """Find the release that has the binaries for a tag, or for the latest release.

    A stable release has no binaries; it names a build release in a text asset. This function
    follows that pointer one time.

    Args:
        client: The HTTP client.
        tag: The release tag. None means the latest release.
        env: The environment, for `GITHUB_TOKEN`.

    Raises:
        YyamaError: The release does not exist or has no prebuilt binaries.
    """
    first = fetch_release(client, tag, env=env)
    if has_binary_assets(first.assets):
        return ResolvedRelease(first)
    pointer = next((a for a in first.assets if a.name == NIGHTLY_POINTER_ASSET), None)
    if pointer is None:
        raise YyamaError(f"Release '{first.tag_name}' has no prebuilt binaries.")
    # No token here: the download host is not the API host.
    response = _get(client, str(pointer.browser_download_url), {})
    if response.status_code >= 400:
        raise YyamaError(
            f"Could not read {NIGHTLY_POINTER_ASSET} of release '{first.tag_name}' "
            f"(HTTP {response.status_code})."
        )
    pointed = response.text.strip()
    if not _TAG.match(pointed):
        raise YyamaError(
            f"{NIGHTLY_POINTER_ASSET} of release '{first.tag_name}' does not contain a release tag."
        )
    second = fetch_release(client, pointed, env=env)
    if not has_binary_assets(second.assets):
        raise YyamaError(
            f"Release '{first.tag_name}' points to '{second.tag_name}', "
            "which has no prebuilt binaries."
        )
    return ResolvedRelease(second, pointed_from=first.tag_name)
