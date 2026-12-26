"""Download one release asset to a file and check it."""

import hashlib
from collections.abc import Callable
from pathlib import Path

import httpx

from yyama.core.clock import Clock
from yyama.core.errors import YyamaError
from yyama.installer.github import ReleaseAsset

type BytesFn = Callable[[int], None]
"""Gets the number of bytes of the asset that are on disk so far."""

CHUNK_SIZE = 256 * 1024
PROGRESS_INTERVAL = 0.1
"""Seconds between two progress calls. A call per chunk would flood a TUI that redraws."""


def has_sha256_digest(asset: ReleaseAsset) -> bool:
    """Return True when the release data gives a SHA-256 digest for the asset.

    Old GitHub releases have no digest. `download_asset` can then check the size only.

    Args:
        asset: The asset, from the GitHub API.
    """
    return asset.digest is not None and asset.digest.startswith("sha256:")


def download_asset(
    client: httpx.Client,
    asset: ReleaseAsset,
    destination: Path,
    *,
    clock: Clock,
    on_bytes: BytesFn | None = None,
) -> None:
    """Download one release asset to a file, and check its size and SHA-256 digest.

    The digest is checked only when the asset has one (`has_sha256_digest`).

    The caller owns the destination file and removes it when this function raises.

    Args:
        client: The HTTP client. It sends no token: asset hosts are not the API host.
        asset: The asset, with its size and digest from the GitHub API.
        destination: The file to write.
        clock: Used to limit how often `on_bytes` is called.
        on_bytes: Called with the bytes received so far, and once more at the end.

    Raises:
        YyamaError: The request fails, or the size or the digest does not match.
    """
    url = str(asset.browser_download_url)
    digest = hashlib.sha256()
    received = 0
    last_report = clock.monotonic()
    try:
        with client.stream("GET", url) as response:
            if response.status_code >= 400:
                raise YyamaError(
                    f"Download of {asset.name} failed with HTTP {response.status_code}."
                )
            with destination.open("wb") as handle:
                for chunk in response.iter_bytes(CHUNK_SIZE):
                    digest.update(chunk)
                    handle.write(chunk)
                    received += len(chunk)
                    now = clock.monotonic()
                    if on_bytes is not None and now - last_report >= PROGRESS_INTERVAL:
                        last_report = now
                        on_bytes(received)
    except httpx.HTTPError as error:
        raise YyamaError(
            f"Download of {asset.name} failed: {error}", "Check the network connection."
        ) from error
    if on_bytes is not None:
        on_bytes(received)
    if received != asset.size:
        raise YyamaError(
            f"Download of {asset.name} is incomplete: got {received} of {asset.size} bytes."
        )
    if asset.digest is not None and has_sha256_digest(asset):
        expected = asset.digest.removeprefix("sha256:").lower()
        if digest.hexdigest() != expected:
            raise YyamaError(
                f"Download of {asset.name} is damaged: the SHA-256 digest does not match."
            )
