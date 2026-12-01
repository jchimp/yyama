"""Fake of `InstallsService`: installs in memory, and an install that waits for the test."""

import threading
from pathlib import Path

from yyama.core.errors import YyamaError
from yyama.core.schemas import Install, RunningServer
from yyama.installer.install import InstallList, InstallResult, RemoveResult
from yyama.tui.services.installs import (
    InstallRequest,
    InstallRow,
    InstallsOverview,
    ReleaseInfo,
)
from yyama.tui.transfers import TransferContext, TransferProgress


class FakeInstalls:
    """Installs in memory.

    `install` reports a quarter of `install_total`, sets `started`, then waits until `release`
    is set (it then returns `install_result` or raises `error`) or until the transfer is
    cancelled.

    `lookup_release` returns `release_info`, or raises `lookup_error`. `servers` are the live
    servers: `plan_removal` and `remove` refuse an install that one of them uses, as the real
    adapter does.
    """

    def __init__(self) -> None:
        self.installs: list[Install] = []
        self.default_install: str | None = None
        self.servers: list[RunningServer] = []
        self.root = Path("installs")
        self.missing_folders: set[str] = set()
        self.calls: list[tuple[str, object]] = []
        self.install_total = 1000
        self.started = threading.Event()
        self.release = threading.Event()
        self.install_result: InstallResult | None = None
        self.release_info: ReleaseInfo | None = None
        self.lookup_error: YyamaError | None = None
        self.error: YyamaError | None = None
        self.remove_error: YyamaError | None = None

    def list_installs(self) -> InstallList:
        self.calls.append(("list_installs", None))
        if self.error is not None:
            raise self.error
        return InstallList(list(self.installs), self.default_install)

    def overview(self) -> InstallsOverview:
        self.calls.append(("overview", None))
        if self.error is not None:
            raise self.error
        rows = [
            InstallRow(
                install=install,
                folder=self.root / install.id,
                server=self.root / install.id / install.server_path,
                folder_exists=install.id not in self.missing_folders,
                is_default=install.id == self.default_install,
                used_by=tuple(item for item in self.servers if item.install == install.id),
            )
            for install in self.installs
        ]
        return InstallsOverview(rows, self.default_install, self.root)

    def lookup_release(self, tag: str | None, context: TransferContext) -> ReleaseInfo:
        self.calls.append(("lookup_release", tag))
        context.check_cancel()
        if self.lookup_error is not None:
            raise self.lookup_error
        if self.release_info is None:
            raise YyamaError("FakeInstalls has no release_info.")
        return self.release_info

    def install(self, request: InstallRequest, context: TransferContext) -> InstallResult:
        self.calls.append(("install", request))
        context.report(TransferProgress(self.install_total // 4, self.install_total))
        self.started.set()
        while not self.release.wait(0.01):
            context.check_cancel()
        if self.error is not None:
            raise self.error
        if self.install_result is None:
            raise YyamaError("FakeInstalls has no install_result.")
        return self.install_result

    def set_default(self, install_id: str) -> Install:
        self.calls.append(("set_default", install_id))
        for install in self.installs:
            if install.id == install_id:
                self.default_install = install_id
                return install
        raise YyamaError(f"No llama.cpp install has the id '{install_id}'.")

    def _removal(self, install_id: str, *, dry_run: bool) -> RemoveResult:
        install = next((item for item in self.installs if item.id == install_id), None)
        if install is None:
            raise YyamaError(f"No llama.cpp install has the id '{install_id}'.")
        if self.remove_error is not None:
            raise self.remove_error
        users = [item.name for item in self.servers if item.install == install_id]
        if users:
            raise YyamaError(
                f"Install '{install_id}' is used by a running server: {', '.join(users)}.",
                "Stop it with `yyama stop <name>`, then try again.",
            )
        return RemoveResult(
            install,
            self.root / install_id,
            install_id not in self.missing_folders,
            install_id == self.default_install,
            dry_run=dry_run,
        )

    def plan_removal(self, install_id: str) -> RemoveResult:
        self.calls.append(("plan_removal", install_id))
        return self._removal(install_id, dry_run=True)

    def remove(self, install_id: str) -> RemoveResult:
        self.calls.append(("remove", install_id))
        result = self._removal(install_id, dry_run=False)
        self.installs = [item for item in self.installs if item.id != install_id]
        if self.default_install == install_id:
            self.default_install = None
        return result
