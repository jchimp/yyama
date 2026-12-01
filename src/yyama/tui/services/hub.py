"""Hugging Face for the TUI (PRD 4.2): the protocol and the real adapter.

The Hugging Face screen (ROADMAP row 12) owns this module. Add a function here, in the protocol
and in the adapter, and in `tests/tui/fakes/hub.py`.
"""

import threading
from dataclasses import dataclass
from typing import Protocol

from yyama.hf.browse import list_repo_entries, search_repos
from yyama.hf.files import RepoEntry
from yyama.hf.model import DEFAULT_SEARCH_LIMIT, HubClient, SearchHit
from yyama.hf.pull import PullProgress, PullResult, pull_model
from yyama.tui.services.common import PathsSource
from yyama.tui.transfers import TransferContext, TransferProgress


@dataclass(frozen=True)
class PullRequest:
    """One model to pull. The fields are those of `yyama pull`.

    Attributes:
        ref: `user/repo` or `user/repo:QUANT`.
        alias: The alias, or None to derive it from the file name.
        file: An exact file name or path in the repository, in place of `:QUANT`.
        mmproj: A projector to pull with the model, or None to choose one.
        no_mmproj: Pull no projector.
    """

    ref: str
    alias: str | None = None
    file: str | None = None
    mmproj: str | None = None
    no_mmproj: bool = False


class HubService(Protocol):
    """Hugging Face: search, repository files, pull."""

    def search(self, query: str, limit: int = DEFAULT_SEARCH_LIMIT) -> list[SearchHit]:
        """Search GGUF repositories, most downloaded first. Network.

        Raises:
            YyamaError: The limit is out of range, or the request failed.
        """
        ...

    def repo_files(self, repo: str) -> tuple[str, list[RepoEntry]]:
        """List the GGUF files of a repository. Network.

        Returns:
            The repository name and its entries (split parts as one entry).

        Raises:
            YyamaError: The name is not `user/repo`, or the request failed.
        """
        ...

    def pull(self, request: PullRequest, context: TransferContext) -> PullResult:
        """Download a model and register it. Run it as a transfer job (it blocks).

        Raises:
            YyamaError: The request is not valid, the disk is full, or a download failed.
            PullCancelledError: The transfer was cancelled. The partial files are kept.
        """
        ...


class RealHub:
    """`HubService` over `yyama.hf`, with `HF_TOKEN` from the environment."""

    def __init__(self, paths: PathsSource) -> None:
        """Make the adapter. The Hub client is made at the first use.

        Args:
            paths: Gives the locations now.
        """
        self._paths = paths
        self._client: HubClient | None = None
        self._lock = threading.Lock()

    def _hub(self) -> HubClient:
        # Made at the first use: `huggingface_hub` takes a moment to import, and the TUI must
        # start at once. Two workers can ask at the same time, hence the lock.
        with self._lock:
            if self._client is None:
                from yyama.hf.client import HfHubClient, read_token

                self._client = HfHubClient(read_token())
            return self._client

    def search(self, query: str, limit: int = DEFAULT_SEARCH_LIMIT) -> list[SearchHit]:
        """See `HubService.search`."""
        return search_repos(self._hub(), query, limit)

    def repo_files(self, repo: str) -> tuple[str, list[RepoEntry]]:
        """See `HubService.repo_files`."""
        return list_repo_entries(self._hub(), repo)

    def pull(self, request: PullRequest, context: TransferContext) -> PullResult:
        """See `HubService.pull`."""

        def progress(report: PullProgress) -> None:
            context.report(
                TransferProgress(
                    done_bytes=report.overall_done_bytes,
                    total_bytes=report.overall_total_bytes,
                    file=report.file,
                    file_index=report.file_index,
                    file_count=report.file_count,
                )
            )

        return pull_model(
            self._hub(),
            self._paths(),
            request.ref,
            alias=request.alias,
            file=request.file,
            mmproj=request.mmproj,
            no_mmproj=request.no_mmproj,
            on_progress=progress,
            cancel=context.cancel,
        )
