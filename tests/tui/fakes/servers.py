"""Fake of `ServersService`. The Dashboard screen (ROADMAP row 11) adds to it."""

import threading
from collections.abc import Callable

from yyama.core.errors import YyamaError
from yyama.tui.services.servers import ServerList, StartOutcome, StopResult, TokenRates


class FakeServers:
    """Servers in memory. Nothing runs; set the results that a test needs."""

    def __init__(self) -> None:
        self.servers = ServerList([], [], [])
        self.rates: list[TokenRates] = []
        self.logs: dict[str, list[str]] = {}
        self.start_outcome = StartOutcome("aborted")
        self.stop_result: StopResult | None = None
        self.calls: list[tuple[str, object]] = []
        self.error: YyamaError | None = None

    def _check(self, name: str, argument: object = None) -> None:
        self.calls.append((name, argument))
        if self.error is not None:
            raise self.error

    def list_servers(self) -> ServerList:
        self._check("list_servers")
        return self.servers

    def start(self, target: str | None, cancel: threading.Event) -> StartOutcome:
        self._check("start", target)
        return self.start_outcome

    def stop(self, name: str) -> StopResult:
        self._check("stop", name)
        if self.stop_result is None:
            raise YyamaError(f"No server '{name}' is recorded.")
        return self.stop_result

    def stop_external(self, pid: int) -> StopResult:
        self._check("stop_external", pid)
        if self.stop_result is None:
            raise YyamaError(f"No llama-server has the PID {pid}.")
        return self.stop_result

    def tail_log(self, name: str, lines: int) -> list[str]:
        self._check("tail_log", name)
        if name not in self.logs:
            raise YyamaError(f"There is no log for '{name}'.")
        return self.logs[name][-lines:]

    def follow_log(
        self, name: str, lines: int, on_text: Callable[[str], None], cancel: threading.Event
    ) -> None:
        for line in self.tail_log(name, lines):
            on_text(f"{line}\n")
        cancel.wait()

    def token_rates(self) -> list[TokenRates]:
        self._check("token_rates")
        return list(self.rates)
