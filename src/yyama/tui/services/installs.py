"""llama.cpp installs for the TUI (PRD 4.1): the protocol and the real adapter.

The llama.cpp screen owns this module.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from yyama.core.http import create_client
from yyama.core.schemas import Backend, Install, RunningServer
from yyama.installer.assets import available_backends
from yyama.installer.github import resolve_release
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
from yyama.installer.target import NvidiaInfo, choose_backend, detect_target, probe_nvidia
from yyama.server.liveness import live_servers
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


@dataclass(frozen=True)
class InstallRow:
    """One install as the llama.cpp screen shows it.

    Attributes:
        install: The record.
        folder: The folder of the install.
        server: The path of its `llama-server` program.
        folder_exists: False when the folder is gone and only the record is left.
        is_default: True when it is the default install.
        used_by: The live servers that run from it.
    """

    install: Install
    folder: Path
    server: Path
    folder_exists: bool
    is_default: bool
    used_by: tuple[RunningServer, ...]


@dataclass(frozen=True)
class InstallsOverview:
    """The installs with what the screen needs to show them.

    Attributes:
        rows: The installs, oldest first.
        default_install: The id of the default install, or None.
        installs_dir: The folder of all installs.
    """

    rows: list[InstallRow]
    default_install: str | None
    installs_dir: Path


@dataclass(frozen=True)
class ReleaseInfo:
    """A release that is looked up before an install, and the builds it has for this machine.

    Attributes:
        tag: The tag of the release that has the binaries.
        pointed_from: The tag of the stable release that pointed to it, or None.
        detected: The backend that the detection chooses.
        reason: One sentence that says why.
        backends: The backends that the release has a build of for this machine.
        installed: The ids of the installs that exist now.
    """

    tag: str
    pointed_from: str | None
    detected: Backend
    reason: str
    backends: tuple[Backend, ...]
    installed: tuple[str, ...]


class InstallsService(Protocol):
    """llama.cpp installs: list, look up a release, install, default, remove."""

    def list_installs(self) -> InstallList:
        """List the installs, oldest first, and the default.

        Raises:
            YyamaError: A record file is not valid.
        """
        ...

    def overview(self) -> InstallsOverview:
        """List the installs with their folders and the live servers that use each.

        Raises:
            YyamaError: A record file is not valid.
        """
        ...

    def lookup_release(self, tag: str | None, context: TransferContext) -> ReleaseInfo:
        """Find a release and the backend for this machine. Run it as a transfer job.

        Args:
            tag: The release tag, or None for the newest release.
            context: The transfer context, for the cancel flag.

        Raises:
            YyamaError: The release does not exist, GitHub cannot be reached, or the system
                is not supported.
            TransferCancelledError: The transfer was cancelled.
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

    def overview(self) -> InstallsOverview:
        """See `InstallsService.overview`."""
        paths = self._paths()
        listing = list_installs(paths)
        servers = live_servers(paths)
        rows: list[InstallRow] = []
        for install in listing.installs:
            folder = paths.install_dir(install.id)
            rows.append(
                InstallRow(
                    install=install,
                    folder=folder,
                    server=paths.install_path(install.id, install.server_path),
                    folder_exists=folder.is_dir(),
                    is_default=install.id == listing.default_install,
                    used_by=tuple(item for item in servers if item.install == install.id),
                )
            )
        return InstallsOverview(rows, listing.default_install, paths.installs_dir)

    def lookup_release(self, tag: str | None, context: TransferContext) -> ReleaseInfo:
        """See `InstallsService.lookup_release`."""
        target = detect_target()
        with create_client() as client:
            resolved = resolve_release(client, tag)
        context.check_cancel()
        available = available_backends(resolved.release.assets, target)
        nvidia = NvidiaInfo(present=False) if target.os == "macos" else probe_nvidia()
        choice = choose_backend(target, nvidia, available)
        installed = tuple(item.id for item in list_installs(self._paths()).installs)
        return ReleaseInfo(
            tag=resolved.release.tag_name,
            pointed_from=resolved.pointed_from,
            detected=choice.backend,
            reason=choice.reason,
            backends=tuple(available),
            installed=installed,
        )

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
        paths = self._paths()
        return remove_install(
            paths, install_id, dry_run=True, running_servers=lambda: live_servers(paths)
        )

    def remove(self, install_id: str) -> RemoveResult:
        """See `InstallsService.remove`."""
        paths = self._paths()
        # `live_servers` and not a plain read of `state.json`: the record of a crashed server
        # must not block a removal.
        return remove_install(paths, install_id, running_servers=lambda: live_servers(paths))
