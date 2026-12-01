"""The real `HubClient`: all use of `huggingface_hub` is in this module.

Why the download does not call `hf_hub_download`: in huggingface_hub 2.5 it writes to a
temporary file with a unique name and deletes it when the download fails or stops, so a second
call starts from zero (measured, see the PR). It also moves bytes with `hf_xet` in a Rust
thread that swallows an exception raised from a progress callback, so a cancel needs a private
function. This module therefore uses the building blocks that the library documents: the
metadata call, the Hub headers and `http_get`, which resumes with an HTTP range request into a
file that this module owns. The bytes are not moved by `hf_xet`; the Hub serves the same files
over plain HTTP.
"""

# The library leaks the generic class `tqdm` into the types of its functions, and ships no
# type arguments for it.
# pyright: reportUnknownVariableType=false, reportUnknownParameterType=false
# pyright: reportMissingTypeArgument=false, reportUnknownMemberType=false

import hashlib
import os
import re
import threading
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlparse

from huggingface_hub import HfApi, constants, get_hf_file_metadata, hf_hub_url

# The base class of every network error of the library (`httpx2.HTTPError`). It is imported
# into `errors` but not listed there, and `httpx2` is not a dependency of ours.
from huggingface_hub.errors import (
    GatedRepoError,
    HfHubHTTPError,
    HTTPError,  # pyright: ignore[reportPrivateImportUsage]
)
from huggingface_hub.file_download import http_get
from huggingface_hub.hf_api import ExpandModelProperty_T
from huggingface_hub.hf_api import RepoFile as HubRepoFile
from huggingface_hub.utils import build_hf_headers
from tqdm import tqdm

from yyama import __version__
from yyama.core.errors import YyamaError
from yyama.hf.model import (
    MAX_SEARCH_LIMIT,
    DownloadResult,
    FileProgress,
    PullCancelledError,
    RepoFile,
    SearchHit,
)
from yyama.hf.partial import find_partials, partial_path

HF_TOKEN_ENV_VAR = "HF_TOKEN"
HF_URL = "https://huggingface.co"

# `http_get` asks httpx for chunks of this size and httpx waits until one is full. The library
# default of 10 MiB would give one progress report and one chance to cancel per 10 MiB, which
# is 10 seconds on a 1 MB/s link. The value is read at each call, so setting it here is enough.
_CHUNK_SIZE = 256 * 1024
constants.DOWNLOAD_CHUNK_SIZE = _CHUNK_SIZE

_SHA256 = re.compile(r"^[0-9a-f]{64}$", re.IGNORECASE)
_SEARCH_FIELDS: list[ExpandModelProperty_T] = [
    "downloads",
    "likes",
    "lastModified",
    "gated",
    "private",
]


def read_token(env: Mapping[str, str] | None = None) -> str | None:
    """Read `HF_TOKEN` from the environment. It is never printed or written to a file.

    Args:
        env: The environment. None means `os.environ`.

    Returns:
        The token, or None when it is not set or empty.
    """
    token = (os.environ if env is None else env).get(HF_TOKEN_ENV_VAR, "").strip()
    return token or None


class HfHubClient:
    """Talks to Hugging Face with `huggingface_hub`.

    Args:
        token: An access token, or None for anonymous access. Only this value is sent: the
            library's own stored login token (`~/.cache/huggingface/token`) is not used, so
            that `HF_TOKEN` is the one way to give a token.
    """

    def __init__(self, token: str | None = None) -> None:
        self._token = token
        self._api = HfApi(library_name="yyama", library_version=__version__)

    @property
    def _auth(self) -> str | bool:
        # `False` turns off the library's lookup of a stored token; `None` would not.
        return self._token if self._token is not None else False

    def search(self, query: str, limit: int) -> list[SearchHit]:
        """Find GGUF repositories, most downloaded first. See `HubClient.search`."""
        if limit < 1 or limit > MAX_SEARCH_LIMIT:
            raise YyamaError(f"The limit must be a whole number from 1 to {MAX_SEARCH_LIMIT}.")
        try:
            models = list(
                self._api.list_models(
                    search=query,
                    # Hugging Face sets the `gguf` tag for every repository with a GGUF file.
                    filter="gguf",
                    sort="downloads",
                    limit=limit,
                    expand=_SEARCH_FIELDS,
                    token=self._auth,
                )
            )
        except Exception as error:
            raise self._map_error(error, f"the search results for '{query}'", None) from error
        return [
            SearchHit(
                repo=model.id,
                downloads=model.downloads or 0,
                likes=model.likes or 0,
                last_modified=model.last_modified,
                gated=bool(model.gated),
            )
            for model in models
        ]

    def list_files(self, repo: str) -> list[RepoFile]:
        """List every file of the main branch of a repository. See `HubClient.list_files`."""
        try:
            tree = list(self._api.list_repo_tree(repo, recursive=True, token=self._auth))
        except Exception as error:
            raise self._map_error(error, f"the file list of {repo}", repo) from error
        files: list[RepoFile] = []
        for item in tree:
            if not isinstance(item, HubRepoFile):
                continue
            lfs = item.lfs
            # For a gated repository an anonymous request gets the digest as `*` characters.
            sha = lfs.sha256 if lfs is not None and _SHA256.match(lfs.sha256) else None
            files.append(
                RepoFile(
                    path=item.path,
                    size_bytes=lfs.size if lfs is not None else item.size,
                    sha256=sha.lower() if sha is not None else None,
                )
            )
        return files

    def download_file(
        self,
        repo: str,
        file: RepoFile,
        destination: Path,
        *,
        on_progress: FileProgress,
        cancel: threading.Event,
    ) -> DownloadResult:
        """Download one file and continue a partial one. See `HubClient.download_file`."""
        try:
            return self._download(repo, file, destination, on_progress, cancel)
        except PullCancelledError:
            raise
        except YyamaError:
            raise
        except OSError as error:
            if isinstance(error, HfHubHTTPError | ConnectionError | TimeoutError):
                raise self._map_error(error, f"the file {file.path} of {repo}", repo) from error
            raise YyamaError(
                f"Cannot write {destination}: {error.strerror or error}.",
                "The partial download is kept. Run the same command again to continue.",
            ) from error
        except Exception as error:
            raise self._map_error(error, f"the file {file.path} of {repo}", repo) from error

    def _download(
        self,
        repo: str,
        file: RepoFile,
        destination: Path,
        on_progress: FileProgress,
        cancel: threading.Event,
    ) -> DownloadResult:
        if cancel.is_set():
            raise PullCancelledError
        url = hf_hub_url(repo, file.path)
        meta = get_hf_file_metadata(
            url, token=self._auth, library_name="yyama", library_version=__version__
        )
        expected = meta.size if meta.size is not None else file.size_bytes
        headers = build_hf_headers(
            token=self._auth, library_name="yyama", library_version=__version__
        )
        # A file is served from a CDN on another host, with a signed URL. The token must not
        # go there.
        if urlparse(meta.location).netloc != urlparse(url).netloc:
            for name in [key for key in headers if key.lower() == "authorization"]:
                del headers[name]

        destination.parent.mkdir(parents=True, exist_ok=True)
        partial = partial_path(destination, meta.etag or file.sha256 or "")
        # A partial file of another upload of this name can never be continued.
        for stale in find_partials(destination):
            if stale != partial:
                stale.unlink(missing_ok=True)
        resumed = partial.stat().st_size if partial.exists() else 0
        if resumed > expected:
            partial.unlink()
            resumed = 0

        total_received = 0
        last_done = resumed

        def report(done: int, total: int) -> None:
            nonlocal total_received, last_done
            total_received += max(0, done - last_done)
            last_done = done
            on_progress(done, total)

        on_progress(resumed, expected)
        try:
            with partial.open("ab") as handle:
                http_get(
                    meta.location,
                    handle,
                    resume_size=resumed,
                    headers=headers,
                    expected_size=expected,
                    displayed_filename=file.path,
                    tqdm_class=_bar_class(report, cancel),
                )
        except OSError:
            # A file longer than expected is damaged, so it is no use for a resume.
            if partial.exists() and partial.stat().st_size > expected:
                partial.unlink()
            raise
        if partial.stat().st_size != expected:
            raise YyamaError(
                f"The download of {file.path} ended with {partial.stat().st_size} of "
                f"{expected} bytes.",
                "The partial download is kept. Run the same command again to continue.",
            )
        # Every download is checked, not only a resumed one: a damaged model file gives errors
        # in llama-server that are hard to trace back to the download. The Hub gives no digest
        # for some files (a gated repository without a token), and then the size is the check.
        if file.sha256 is not None and _sha256_of(partial, cancel) != file.sha256:
            partial.unlink()
            raise YyamaError(
                f"The checksum of {file.path} is wrong.",
                "The downloaded file was deleted. Run the same command again.",
            )
        on_progress(expected, expected)
        # Atomic: the final name exists only for a complete file.
        partial.replace(destination)
        return DownloadResult(downloaded_bytes=total_received, resumed_bytes=resumed)

    def _map_error(self, error: Exception, what: str, repo: str | None) -> YyamaError:
        if isinstance(error, YyamaError):
            return error
        if isinstance(error, HfHubHTTPError):
            status = error.response.status_code
            if isinstance(error, GatedRepoError) or status in (401, 403):
                note = (
                    f"{HF_TOKEN_ENV_VAR} is not set."
                    if self._token is None
                    else f"{HF_TOKEN_ENV_VAR} is set, but this token has no access. Check that "
                    "the token is valid and that its account has access to the repository."
                )
                return YyamaError(
                    f"Hugging Face refused access to {what} (HTTP {status}).",
                    f"Check the name '{repo or what}': a repository that does not exist gives "
                    "the same answer. If the name is correct, the repository is private or "
                    f"gated. A gated model needs an account that accepted its terms on "
                    f"{HF_URL}/{repo or ''}, and an access token from {HF_URL}/settings/tokens "
                    f"in the environment variable {HF_TOKEN_ENV_VAR}. {note}",
                )
            if status == 404:
                return YyamaError(
                    f"Hugging Face has no {what} (HTTP 404).", f"Check the name '{repo or what}'."
                )
            if status == 429:
                return YyamaError(
                    f"Hugging Face rate limit reached while getting {what} (HTTP 429).",
                    f"Wait a few minutes. A token in {HF_TOKEN_ENV_VAR} gives a higher limit.",
                )
            return YyamaError(f"Hugging Face request for {what} failed with HTTP {status}.")
        if isinstance(error, HTTPError | ConnectionError | TimeoutError):
            return YyamaError(
                f"Cannot reach Hugging Face for {what}: {error}.",
                "Check the network connection. A partial download is kept.",
            )
        raise error


def _bar_class(report: FileProgress, cancel: threading.Event) -> type[tqdm]:
    """Make the class that `http_get` uses for its progress bar.

    The library calls `update(n)` for each chunk that it writes, in the thread that runs the
    download. That makes it the place for both the report and the stop check: raising
    `PullCancelledError` here ends the download at the next chunk, and `http_get` lets it pass.
    The bar draws nothing (`disable=True`); the display is the job of the caller.
    """

    class _Bar(tqdm):  # type: ignore[type-arg]
        def __init__(self, *args: object, **kwargs: object) -> None:
            kwargs["disable"] = True
            super().__init__(*args, **kwargs)  # type: ignore[arg-type]
            self._done = int(self.n)
            self._total = int(self.total or 0)

        def update(self, n: float | None = 1) -> bool | None:
            if cancel.is_set():
                raise PullCancelledError
            self._done += int(n or 0)
            report(self._done, self._total)
            return True

    return _Bar


def _sha256_of(path: Path, cancel: threading.Event) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(4 * 1024 * 1024):
            if cancel.is_set():
                raise PullCancelledError
            digest.update(chunk)
    return digest.hexdigest()
