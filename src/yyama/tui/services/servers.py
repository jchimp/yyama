"""Servers for the TUI (PRD 4.5 and 4.6): the protocol, and an adapter that is NOT COMPLETE.

The Dashboard screen (ROADMAP row 11) owns this module. Add a function here, in the protocol and
in the adapter, and in `tests/tui/fakes/servers.py`.

The process manager (ROADMAP row 8) and the server statistics (row 10) were not merged when
this shell was built. So `UnavailableServers` raises `YyamaError` for every call. Row 11
replaces it with an adapter over `yyama.server` (and row 10 or 16 adds `token_rates`), and
changes `build_services` in `services/__init__.py` to use it. The protocol follows PRD 4.5 and
the `TuiDeps` of the reference application; row 11 can change it, because no screen uses it
before row 11.
"""

import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, NoReturn, Protocol

from yyama.core.errors import YyamaError
from yyama.core.schemas import RunningServer

type ServerState = Literal["loading", "ready", "not responding"]
"""From `GET /health`: 200 is `ready`, 503 is `loading`, anything else `not responding`."""

type StartStatus = Literal["ready", "already-running", "exited", "aborted"]
type StopStatus = Literal["stopped", "not-running", "not-ours", "unverified"]


@dataclass(frozen=True)
class ManagedServer:
    """A server that yyama started (a record of `state.json` whose process is alive).

    Attributes:
        record: The record.
        url: The root URL, for example `http://127.0.0.1:8080`.
        state: The health state now.
        uptime_seconds: Seconds since the start.
    """

    record: RunningServer
    url: str
    state: ServerState
    uptime_seconds: float


@dataclass(frozen=True)
class ExternalServer:
    """A `llama-server` process that yyama did not start (PRD 4.5, "External servers").

    Attributes:
        pid: The process id.
        host: The address it listens on, or None when it cannot be read.
        port: The port it listens on, or None when it cannot be read.
        command: The command line, so that the user can recognize it, or None.
    """

    pid: int
    host: str | None
    port: int | None
    command: str | None


@dataclass(frozen=True)
class ServerList:
    """The result of `ServersService.list_servers`.

    Attributes:
        managed: The servers that yyama started, sorted by name.
        external: The other `llama-server` processes.
        pruned: One line for each record that was removed because its process ended.
    """

    managed: list[ManagedServer]
    external: list[ExternalServer]
    pruned: list[str]


@dataclass(frozen=True)
class StartOutcome:
    """How a start ended.

    Attributes:
        status: `ready`: the model is loaded. `already-running`: a server of this profile ran
            already; nothing was started. `exited`: the process stopped before it was ready.
            `aborted`: the wait was cancelled; the server was NOT stopped.
        server: The record, or None for `exited` and `aborted`.
        url: The OpenAI-compatible base URL (`.../v1`), or None.
        exit_code: The exit code for `exited`, when known.
        log_tail: The last lines of the log for `exited`.
        log_file: The log file.
        warnings: Lines for the user, for example a log that could not be rotated.
    """

    status: StartStatus
    server: RunningServer | None = None
    url: str | None = None
    exit_code: int | None = None
    log_tail: tuple[str, ...] = ()
    log_file: Path | None = None
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class StopResult:
    """How a stop ended.

    Attributes:
        name: The profile name, or `pid <n>` for an external server.
        pid: The process id.
        status: `stopped`; `not-running` (the record was removed); `not-ours` (the PID belongs
            to another program, nothing was killed, the record was removed); `unverified` (the
            process could not be checked, nothing was killed, the record was kept).
        forced: True when the process was killed.
        detail: One line for the user.
    """

    name: str
    pid: int
    status: StopStatus
    forced: bool
    detail: str


@dataclass(frozen=True)
class TokenRates:
    """Token statistics of one server, from its `/metrics` endpoint (PRD 4.6).

    Attributes:
        name: The profile name of the server.
        prompt_tokens_per_second: None when not available.
        generated_tokens_per_second: None when not available.
        requests_processing: Requests in work, or None.
    """

    name: str
    prompt_tokens_per_second: float | None
    generated_tokens_per_second: float | None
    requests_processing: int | None


class ServersService(Protocol):
    """Running servers: list, start, stop, logs, token rates."""

    def list_servers(self) -> ServerList:
        """List the managed and the external servers. Removes the records of dead processes.

        Raises:
            YyamaError: `state.json` is not valid.
        """
        ...

    def start(self, target: str | None, cancel: threading.Event) -> StartOutcome:
        """Start a profile and wait until it is ready, its process ends, or `cancel` is set.

        It blocks: run it in a worker. A cancel ends the wait, not the server.

        Args:
            target: A profile name or a model alias; None for the default profile.
            cancel: Set it to stop the wait.

        Raises:
            YyamaError: The profile, install or model file is missing, or the port is in use.
        """
        ...

    def stop(self, name: str) -> StopResult:
        """Stop a managed server and remove its record.

        Raises:
            YyamaError: No server has this name, or the process does not stop.
        """
        ...

    def stop_external(self, pid: int) -> StopResult:
        """Stop an external server. The caller asks the user first, always.

        Raises:
            YyamaError: The process is not a `llama-server`, or it does not stop.
        """
        ...

    def tail_log(self, name: str, lines: int) -> list[str]:
        """Return the last lines of the log of a server, also after it stopped.

        Raises:
            YyamaError: There is no log file for this name.
        """
        ...

    def follow_log(
        self, name: str, lines: int, on_text: Callable[[str], None], cancel: threading.Event
    ) -> None:
        """Give the last lines of a log, then each new text, until `cancel` is set.

        It blocks: run it in a worker. `on_text` runs in the worker thread.

        Raises:
            YyamaError: There is no log file for this name.
        """
        ...

    def token_rates(self) -> list[TokenRates]:
        """Read the token statistics of each managed server once (ROADMAP row 10).

        A server that does not answer gives None values, not an error.
        """
        ...


def _not_available() -> NoReturn:
    raise YyamaError(
        "Server control is not available yet: the process manager is not connected.",
        "ROADMAP row 11 connects it.",
    )


class UnavailableServers:
    """PLACEHOLDER ADAPTER: every call raises `YyamaError`. ROADMAP row 11 replaces it.

    It exists so that the app runs, and so that a screen shows a clear error, before the
    process manager (row 8) is connected.
    """

    def list_servers(self) -> ServerList:
        """Raise: not available yet."""
        _not_available()

    def start(self, target: str | None, cancel: threading.Event) -> StartOutcome:
        """Raise: not available yet."""
        _not_available()

    def stop(self, name: str) -> StopResult:
        """Raise: not available yet."""
        _not_available()

    def stop_external(self, pid: int) -> StopResult:
        """Raise: not available yet."""
        _not_available()

    def tail_log(self, name: str, lines: int) -> list[str]:
        """Raise: not available yet."""
        _not_available()

    def follow_log(
        self, name: str, lines: int, on_text: Callable[[str], None], cancel: threading.Event
    ) -> None:
        """Raise: not available yet."""
        _not_available()

    def token_rates(self) -> list[TokenRates]:
        """Raise: not available yet."""
        _not_available()
