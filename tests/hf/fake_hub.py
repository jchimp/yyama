"""A fake Hugging Face client for the tests, and the real API responses as test data."""

import json
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from tests.files.gguf_files import make_gguf
from yyama.core.errors import YyamaError
from yyama.hf.model import DownloadResult, FileProgress, PullCancelledError, RepoFile, SearchHit

_DATA = Path(__file__).parent / "data" / "real_responses.json"
_CHUNKS = 4


def real_tree(name: str) -> tuple[str, list[RepoFile]]:
    """Load a captured tree (see `data/real_responses.json`) as `(repo, files)`.

    The sizes are the real ones, so a test sees what the real API gave.
    """
    raw: dict[str, Any] = json.loads(_DATA.read_text(encoding="utf-8"))[name]
    files = [
        RepoFile(
            path=item["path"],
            size_bytes=item["lfs"]["size"] if "lfs" in item else item["size"],
            sha256=item["lfs"]["oid"] if "lfs" in item else None,
        )
        for item in raw["items"]
        if item["type"] == "file"
    ]
    return raw["repo"], files


def real_search() -> list[SearchHit]:
    """The captured search response as hits."""
    raw: dict[str, Any] = json.loads(_DATA.read_text(encoding="utf-8"))["SEARCH_SMOLLM2"]
    return [
        SearchHit(
            repo=item["id"],
            downloads=item["downloads"],
            likes=item["likes"],
            last_modified=datetime.fromisoformat(item["lastModified"]).astimezone(UTC),
            gated=item["gated"] is not False,
        )
        for item in raw["items"]
    ]


class FakeHub:
    """The `HubClient` interface with files in memory. No network.

    A download writes a small valid GGUF, padded to the size of the `RepoFile`, in four steps,
    through a partial file `<name>.fake.incomplete`. It continues a partial file, as the real
    client does.
    """

    def __init__(self) -> None:
        self.repos: dict[str, list[RepoFile]] = {}
        self.hits: list[SearchHit] = []
        self.errors: dict[str, YyamaError] = {}
        self.downloads: list[tuple[str, str]] = []
        """`(repo, path)` of each download, in order."""
        self.searches: list[tuple[str, int]] = []
        self.cancel_at_call: int | None = None
        """Set the cancel event at this progress call (counted over the whole life of the hub)."""
        self._calls = 0

    def add_repo(self, repo: str, files: list[RepoFile]) -> None:
        """Add a repository."""
        self.repos[repo] = files

    def search(self, query: str, limit: int) -> list[SearchHit]:
        """Return the hits, cut to the limit."""
        self.searches.append((query, limit))
        return self.hits[:limit]

    def list_files(self, repo: str) -> list[RepoFile]:
        """Return the files of a repository, or raise the error that a test set."""
        if repo in self.errors:
            raise self.errors[repo]
        if repo not in self.repos:
            raise YyamaError(f"Hugging Face has no the file list of {repo} (HTTP 404).")
        return self.repos[repo]

    def download_file(
        self,
        repo: str,
        file: RepoFile,
        destination: Path,
        *,
        on_progress: FileProgress,
        cancel: threading.Event,
    ) -> DownloadResult:
        """Write the file in steps. Stop at a cancel and keep the partial file."""
        self.downloads.append((repo, file.path))
        destination.parent.mkdir(parents=True, exist_ok=True)
        partial = destination.with_name(f"{destination.name}.fake.incomplete")
        resumed = partial.stat().st_size if partial.exists() else 0
        done = resumed
        on_progress(done, file.size_bytes)
        step = max(1, file.size_bytes // _CHUNKS)
        while done < file.size_bytes:
            self._calls += 1
            if self._calls == self.cancel_at_call:
                cancel.set()
            if cancel.is_set():
                raise PullCancelledError
            amount = min(step, file.size_bytes - done)
            with partial.open("ab") as handle:
                handle.write(b"\0" * amount)
            done += amount
            on_progress(done, file.size_bytes)
        header = make_gguf(destination.with_name("header.tmp"))
        content = header.read_bytes()
        header.unlink()
        destination.write_bytes(content + b"\0" * max(0, file.size_bytes - len(content)))
        partial.unlink()
        return DownloadResult(downloaded_bytes=file.size_bytes - resumed, resumed_bytes=resumed)
