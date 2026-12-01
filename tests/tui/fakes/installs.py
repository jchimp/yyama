"""Fake of `InstallsService`. The llama.cpp screen (ROADMAP row 15) adds to it."""

import threading

from yyama.core.errors import YyamaError
from yyama.core.schemas import Install
from yyama.installer.install import InstallList, InstallResult, RemoveResult
from yyama.tui.services.installs import InstallRequest
from yyama.tui.transfers import TransferContext, TransferProgress


class FakeInstalls:
    """Installs in memory.

    `install` reports a quarter of `install_total`, sets `started`, then waits until `release`
    is set (it then returns `install_result` or raises `error`) or until the transfer is
    cancelled.
    """

    def __init__(self) -> None:
        self.installs: list[Install] = []
        self.default_install: str | None = None
        self.calls: list[tuple[str, object]] = []
        self.install_total = 1000
        self.started = threading.Event()
        self.release = threading.Event()
        self.install_result: InstallResult | None = None
        self.error: YyamaError | None = None
        self.removal: RemoveResult | None = None

    def list_installs(self) -> InstallList:
        self.calls.append(("list_installs", None))
        if self.error is not None:
            raise self.error
        return InstallList(list(self.installs), self.default_install)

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

    def plan_removal(self, install_id: str) -> RemoveResult:
        self.calls.append(("plan_removal", install_id))
        if self.removal is None:
            raise YyamaError("FakeInstalls has no removal.")
        return self.removal

    def remove(self, install_id: str) -> RemoveResult:
        self.calls.append(("remove", install_id))
        if self.removal is None:
            raise YyamaError("FakeInstalls has no removal.")
        self.installs = [item for item in self.installs if item.id != install_id]
        return self.removal
