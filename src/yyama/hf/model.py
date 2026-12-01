"""Types of the Hugging Face feature, and the interface to the Hub.

All access to `huggingface_hub` is behind `HubClient`, so that the logic of this feature runs
in unit tests with a fake and with no network. The real implementation is in `client.py`.
"""

import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

from yyama.core.errors import YyamaError

DEFAULT_SEARCH_LIMIT = 20
MAX_SEARCH_LIMIT = 100


@dataclass(frozen=True)
class SearchHit:
    """One repository found by a search."""

    repo: str
    """`user/repo`."""
    downloads: int
    likes: int
    last_modified: datetime | None
    gated: bool
    """True when the user must accept terms on the website before a download works."""


@dataclass(frozen=True)
class RepoFile:
    """One file of a repository."""

    path: str
    """Path inside the repository, with `/`."""
    size_bytes: int
    sha256: str | None = None
    """Hex SHA-256 of the content, when the Hub gives a real one (Git LFS files)."""


@dataclass(frozen=True)
class DownloadResult:
    """What one file download did."""

    downloaded_bytes: int
    """Bytes received from the network in this run."""
    resumed_bytes: int
    """Bytes that an earlier, partial download had left on the disk."""


type FileProgress = Callable[[int, int], None]
"""Called as `(bytes done, bytes total)` for the file in work. `done` includes resumed bytes."""


class PullCancelledError(YyamaError):
    """The user cancelled a download. The partial files are kept."""

    def __init__(self) -> None:
        super().__init__(
            "Cancelled. The partial download is kept and no model was added.",
            "Run the same command again to continue.",
        )


class HubClient(Protocol):
    """What the feature needs from Hugging Face. `HfHubClient` is the real one."""

    def search(self, query: str, limit: int) -> list[SearchHit]:
        """Find GGUF repositories, most downloaded first."""
        ...

    def list_files(self, repo: str) -> list[RepoFile]:
        """List every file of the main branch of a repository, with sizes."""
        ...

    def download_file(
        self,
        repo: str,
        file: RepoFile,
        destination: Path,
        *,
        on_progress: FileProgress,
        cancel: threading.Event,
    ) -> DownloadResult:
        """Download one file to `destination`, and continue a partial download of it.

        The file gets its final name only when it is complete. A partial download stays on
        the disk next to `destination`, so that the next call continues it. It runs in the
        caller's thread, and it is safe in a worker thread.

        Raises:
            PullCancelledError: `cancel` was set. The partial file is kept.
            YyamaError: The download failed.
        """
        ...
