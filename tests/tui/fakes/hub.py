"""Fake of `HubService`. The Hugging Face screen (ROADMAP row 12) adds to it."""

import threading

from yyama.core.errors import YyamaError
from yyama.hf.files import RepoEntry
from yyama.hf.model import DEFAULT_SEARCH_LIMIT, PullCancelledError, SearchHit
from yyama.hf.pull import PullResult
from yyama.tui.services.hub import PullRequest
from yyama.tui.transfers import TransferContext, TransferProgress


class FakeHub:
    """Search results and repositories in memory.

    `pull` reports a quarter of `pull_total`, sets `started`, then waits until `release` is set
    (it then returns `pull_result` or raises `error`) or until the transfer is cancelled (it
    then raises `PullCancelledError`, as the real pull does).
    """

    def __init__(self) -> None:
        self.hits: list[SearchHit] = []
        self.repos: dict[str, list[RepoEntry]] = {}
        self.calls: list[tuple[str, object]] = []
        self.pull_total = 4 * 1024 * 1024
        self.started = threading.Event()
        self.release = threading.Event()
        self.pull_result: PullResult | None = None
        self.error: YyamaError | None = None

    def search(self, query: str, limit: int = DEFAULT_SEARCH_LIMIT) -> list[SearchHit]:
        self.calls.append(("search", query))
        if self.error is not None:
            raise self.error
        return self.hits[:limit]

    def repo_files(self, repo: str) -> tuple[str, list[RepoEntry]]:
        self.calls.append(("repo_files", repo))
        if self.error is not None:
            raise self.error
        if repo not in self.repos:
            raise YyamaError(f"The repository {repo} was not found.")
        return repo, list(self.repos[repo])

    def pull(self, request: PullRequest, context: TransferContext) -> PullResult:
        self.calls.append(("pull", request))
        context.report(TransferProgress(self.pull_total // 4, self.pull_total, file="model.gguf"))
        self.started.set()
        while not self.release.wait(0.01):
            if context.cancel.is_set():
                raise PullCancelledError
        if self.error is not None:
            raise self.error
        if self.pull_result is None:
            raise YyamaError("FakeHub has no pull_result.")
        return self.pull_result
