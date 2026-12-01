"""A fake GitHub for the installer tests: the real asset names, small real archives, and an
httpx transport. No request leaves the process."""

import gzip
import hashlib
import io
import tarfile
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx

from tests.installer.real_asset_names import REAL_ASSET_NAMES, REAL_TAG
from yyama.installer.assets import Target

API = "https://api.github.com/repos/ggml-org/llama.cpp"
DOWNLOAD = "https://github.com/ggml-org/llama.cpp/releases/download"

WIN = Target("win", "x64")
LINUX = Target("ubuntu", "x64")


def default_files(name: str) -> dict[str, bytes]:
    """The files that the fake archive of an asset holds."""
    if name.startswith("cudart"):
        return {"cudart64_12.dll": b"runtime"}
    if "-win-" in name:
        return {"llama-server.exe": b"server", "llama.dll": b"lib"}
    return {"llama-server": b"server", "libllama.so": b"lib"}


ARCHIVE_TIME = (2026, 1, 1, 0, 0, 0)
"""The time stamp of every file in a test archive."""


def make_archive(name: str, files: dict[str, bytes]) -> bytes:
    """Make a real .zip or .tar.gz. A .tar.gz puts the files in one top-level folder, as the
    real Linux and macOS assets do."""
    # The same input must give the same bytes: the fake makes an archive once for the digest
    # in the release data and again for the download. An archive holds a time stamp, so with
    # the clock of the machine the two differ when a second passes between them.
    buffer = io.BytesIO()
    if name.endswith(".zip"):
        with zipfile.ZipFile(buffer, "w") as bundle:
            for path, data in files.items():
                bundle.writestr(zipfile.ZipInfo(path, date_time=ARCHIVE_TIME), data)
    else:
        with (
            gzip.GzipFile(fileobj=buffer, mode="wb", mtime=0) as packed,
            tarfile.open(fileobj=packed, mode="w") as bundle,
        ):
            for path, data in files.items():
                info = tarfile.TarInfo(f"llama-{REAL_TAG}/{path}")
                info.size = len(data)
                bundle.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


@dataclass
class SeenRequest:
    """One request that the fake got."""

    url: str
    authorization: str | None
    user_agent: str | None


@dataclass
class FakeGitHub:
    """A GitHub with the real asset names of one build release, and a stable release
    `v1.1.0` that is "latest" and only points to the build release (as the real repository
    does).

    Attributes:
        requests: Every request, in order.
        files: Files of an asset by name, in place of `default_files`.
        raw: Exact bytes of an asset by name, in place of an archive.
        overrides: A response for one URL, in place of the normal one.
    """

    requests: list[SeenRequest] = field(default_factory=list[SeenRequest])
    files: dict[str, dict[str, bytes]] = field(default_factory=dict[str, dict[str, bytes]])
    raw: dict[str, bytes] = field(default_factory=dict[str, bytes])
    overrides: dict[str, Callable[[], httpx.Response]] = field(
        default_factory=dict[str, Callable[[], httpx.Response]]
    )

    def body(self, name: str) -> bytes:
        if name in self.raw:
            return self.raw[name]
        return make_archive(name, self.files.get(name, default_files(name)))

    def release_json(self, tag: str) -> dict[str, object]:
        assets: list[dict[str, object]] = []
        for name in REAL_ASSET_NAMES:
            data = self.body(name)
            assets.append(
                {
                    "name": name,
                    "size": len(data),
                    "browser_download_url": f"{DOWNLOAD}/{tag}/{name}",
                    "digest": f"sha256:{hashlib.sha256(data).hexdigest()}",
                    "download_count": 3,
                }
            )
        return {"tag_name": tag, "prerelease": True, "assets": assets, "id": 1}

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.requests.append(
            SeenRequest(
                url, request.headers.get("authorization"), request.headers.get("user-agent")
            )
        )
        if url in self.overrides:
            return self.overrides[url]()
        stable = {
            "tag_name": "v1.1.0",
            "prerelease": False,
            "assets": [
                {
                    "name": "nightly-tag.txt",
                    "size": 7,
                    "browser_download_url": f"{DOWNLOAD}/v1.1.0/nightly-tag.txt",
                    "digest": None,
                }
            ],
        }
        if url in (f"{API}/releases/latest", f"{API}/releases/tags/v1.1.0"):
            return httpx.Response(200, json=stable)
        if url == f"{API}/releases/tags/{REAL_TAG}":
            return httpx.Response(200, json=self.release_json(REAL_TAG))
        if url == f"{DOWNLOAD}/v1.1.0/nightly-tag.txt":
            return httpx.Response(200, text=f"{REAL_TAG}\n")
        prefix = f"{DOWNLOAD}/{REAL_TAG}/"
        if url.startswith(prefix) and url.removeprefix(prefix) in REAL_ASSET_NAMES:
            return httpx.Response(200, content=self.body(url.removeprefix(prefix)))
        return httpx.Response(404, text="Not Found")

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)


def download_url(name: str) -> str:
    return f"{DOWNLOAD}/{REAL_TAG}/{name}"


def tag_url(tag: str) -> str:
    return f"{API}/releases/tags/{tag}"
