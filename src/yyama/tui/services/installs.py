"""llama.cpp installs for the TUI (PRD 4.1): the protocol and the real adapter.

The llama.cpp screen (ROADMAP row 15) owns this module. Add a function here, in the protocol
and in the adapter, and in `tests/tui/fakes/installs.py`.
"""

from dataclasses import dataclass
from typing import Protocol

from yyama.core.http import create_client
from yyama.core.schemas import Backend, Install
from yyama.installer.install import (
    InstallList,
    InstallResult,
    Phase,
    RemoveResult,
    install_llama,
    list_installs,
    remove_install,
    set_default_install,
)
from yyama.tui.services.common import PathsSource
from yyama.tui.transfers import TransferContext, TransferProgress

_PHASE_TEXT: dict[Phase, str | None] = {
    "resolving": "looking up the release",
    "downloading": None,
    "extracting": "extracting",
    "finishing": "finishing",
}


@dataclass(frozen=True)
class InstallRequest:
    """One install to make.

    Attributes:
        tag: The release tag, or None for the newest release.
        backend: The backend, or None to detect it.
        force: Replace an install with the same id.
    """

    tag: str | None = None
    backend: Backend | None = None
    force: bool = False


class InstallsService(Protocol):
    """llama.cpp installs: list, install, default, remove."""

    def list_installs(self) -> InstallList:
        """List the installs, oldest first, and the default.

        Raises:
            YyamaError: A record file is not valid.
        """
        ...

    def install(self, request: InstallRequest, context: TransferContext) -> InstallResult:
        """Download and record an install. Run it as a transfer job (it blocks).

        Raises:
            YyamaError: The release or build does not exist, or the download fails.
            TransferCancelledError: The transfer was cancelled. The work folder is removed.
        """
        ...

    def set_default(self, install_id: str) -> Install:
        """Make an install the default.

        Raises:
            YyamaError: No install has the id.
        """
        ...

    def plan_removal(self, install_id: str) -> RemoveResult:
        """Say what a removal deletes, and delete nothing. Call it before the question.

        Raises:
            YyamaError: No install has the id, or a running server uses it.
        """
        ...

    def remove(self, install_id: str) -> RemoveResult:
        """Remove an install: folder, record, and the default when it is the default.

        Raises:
            YyamaError: No install has the id, a running server uses it, or the folder cannot
                be removed.
        """
        ...


class RealInstalls:
    """`InstallsService` over `yyama.installer.install`."""

    def __init__(self, paths: PathsSource) -> None:
        """Make the adapter.

        Args:
            paths: Gives the locations now.
        """
        self._paths = paths

    def list_installs(self) -> InstallList:
        """See `InstallsService.list_installs`."""
        return list_installs(self._paths())

    def install(self, request: InstallRequest, context: TransferContext) -> InstallResult:
        """See `InstallsService.install`."""

        def progress(phase: Phase, done: int, total: int) -> None:
            # `install_llama` has no cancel flag, but it removes its work folder on any
            # exception, also one from this callback. So a cancel takes effect at the next
            # report: at once during a download, after the archive during an extraction.
            context.check_cancel()
            text = _PHASE_TEXT[phase]
            if text is None:
                context.report(TransferProgress(done, total))
            else:
                context.phase(text)

        with create_client() as client:
            return install_llama(
                client,
                self._paths(),
                tag=request.tag,
                backend=request.backend,
                force=request.force,
                on_progress=progress,
                log=context.phase,
            )

    def set_default(self, install_id: str) -> Install:
        """See `InstallsService.set_default`."""
        return set_default_install(self._paths(), install_id)

    def plan_removal(self, install_id: str) -> RemoveResult:
        """See `InstallsService.plan_removal`."""
        return remove_install(self._paths(), install_id, dry_run=True)

    def remove(self, install_id: str) -> RemoveResult:
        """See `InstallsService.remove`."""
        return remove_install(self._paths(), install_id)
