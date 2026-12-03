"""Servers for the TUI (PRD 4.5 and 4.6): the protocol, and the adapter over `yyama.server`.

The Dashboard screen (ROADMAP row 11) owns this module. Add a function here, in the protocol and
in the adapter, and in `tests/tui/fakes/servers.py`.

The statistics come from one `StatsSampler` (`yyama.metrics.sampler`) that the adapter owns
for the life of the app: its history (5 minutes) belongs to the app, not to a screen. The
adapter runs no loop itself; the Dashboard screen calls `sample_stats()` once per second from
a worker, and calls `close()` when the app ends.
"""

import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal, Protocol

from yyama.core.clock import Clock
from yyama.core.errors import YyamaError
from yyama.core.schemas import RunningServer
from yyama.metrics.hardware import sample_hardware
from yyama.metrics.sampler import (
    GpuHistory,
    History,
    ServerHistory,
    ServerStats,
    StatsSampler,
    StatsSnapshot,
)
from yyama.metrics.types import GpuSample, HardwareSample
from yyama.server import external as external_module
from yyama.server import logs as logs_module
from yyama.server import manager
from yyama.server.deps import ServerDeps
from yyama.server.display import connection_lines as cli_connection_lines
from yyama.server.display import format_uptime as cli_format_uptime
from yyama.server.display import pruned_line
from yyama.server.external import ExternalServer
from yyama.server.liveness import live_servers
from yyama.server.network import ServerState, openai_base_url
from yyama.tui.services.common import PathsSource

# The screen imports these types from here: a screen imports no feature module directly.
__all__ = [
    "ExternalServer",
    "GpuHistory",
    "GpuSample",
    "HardwareSample",
    "History",
    "ManagedServer",
    "RealServers",
    "ServerHistory",
    "ServerList",
    "ServerState",
    "ServerStats",
    "ServersService",
    "StartOutcome",
    "StartStatus",
    "StatsSnapshot",
    "StopResult",
    "StopStatus",
    "connection_lines",
    "format_uptime",
]

type StartStatus = Literal["ready", "already-running", "exited", "timeout", "aborted"]
type StopStatus = Literal["stopped", "not-running", "not-ours", "unverified"]


@dataclass(frozen=True)
class ManagedServer:
    """A server that yyama started (a record of `state.json` whose process is alive).

    Attributes:
        record: The record.
        url: The root URL, for example `http://127.0.0.1:8080`.
        base_url: The OpenAI-compatible base URL, for example `http://127.0.0.1:8080/v1`.
        state: The answer of `/health` when the list was made.
        uptime_seconds: Seconds since the start, when the list was made.
    """

    record: RunningServer
    url: str
    base_url: str
    state: ServerState
    uptime_seconds: float


@dataclass(frozen=True)
class ServerList:
    """The result of `ServersService.list_servers`.

    Attributes:
        managed: The servers that yyama started, sorted by name.
        external: The other `llama-server` processes, sorted by PID.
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
            `timeout`: the server still loads after the time limit; it was NOT stopped.
            `aborted`: the wait was cancelled; the server was NOT stopped.
        name: The profile name.
        server: The record, or None for `exited`.
        url: The OpenAI-compatible base URL (`.../v1`), or None for `exited`.
        elapsed_seconds: The time of the wait, for `ready` and `timeout`.
        exit_code: The exit code for `exited`, when known.
        log_tail: The last lines of the log for `exited`.
        log_file: The log file.
        warnings: Lines for the user, for example a log that could not be rotated.
    """

    status: StartStatus
    name: str
    server: RunningServer | None = None
    url: str | None = None
    elapsed_seconds: float | None = None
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


def connection_lines(host: str, port: int) -> list[str]:
    """Return the base URL and the PowerShell and Bash blocks, as `yyama run` prints them.

    Args:
        host: The listen address of the server.
        port: Its port.
    """
    return cli_connection_lines(host, port)


def format_uptime(seconds: float) -> str:
    """Write a duration as `ps` does, for example `2h 5m`.

    Args:
        seconds: The duration.
    """
    return cli_format_uptime(seconds)


class ServersService(Protocol):
    """Running servers: list, start, stop, logs, statistics."""

    def list_servers(self) -> ServerList:
        """List the managed and the external servers. Removes the records of dead processes.

        Raises:
            YyamaError: `state.json` is not valid.
        """
        ...

    def start(self, target: str, cancel: threading.Event) -> StartOutcome:
        """Start a profile and wait until it is ready, its process ends, or `cancel` is set.

        It blocks: run it in a worker. A cancel ends the wait, never the server.

        Args:
            target: A profile name.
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

    def stop_external(self, server: ExternalServer) -> StopResult:
        """Stop an external server. The caller asks the user first, always.

        Args:
            server: The server as `list_servers` gave it. When its PID belongs to another
                process now (another start time), nothing is stopped.

        Raises:
            YyamaError: The process is not that `llama-server` any more, or it does not stop.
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

    def sample_stats(self) -> StatsSnapshot:
        """Take one sample of the servers and the hardware, and add it to the history.

        It blocks (up to 2 seconds for a server that hangs): call it from a worker, once per
        second. A server that does not answer gives None values, not an error.

        Raises:
            YyamaError: `state.json` is not valid, or the statistics were closed.
        """
        ...

    def stats_history(self) -> History:
        """Return a copy of the series of all samples so far (5 minutes at most)."""
        ...

    def close(self) -> None:
        """Release the statistics (the HTTP client). Call it once, when the app ends.

        A sample that runs at that moment ends first; nothing waits for it.
        """
        ...


class _WaitCancelledError(Exception):
    """Ends `wait_until_ready` from inside its sleep. It never leaves the adapter."""


class _CancelClock:
    """A clock whose sleep ends at once when the wait is cancelled.

    `wait_until_ready` takes no cancel signal, but it sleeps through its clock between two
    health checks, so a cancel is seen within one poll interval.
    """

    def __init__(self, inner: Clock, cancel: threading.Event) -> None:
        self._inner = inner
        self._cancel = cancel

    def now(self) -> datetime:
        return self._inner.now()

    def monotonic(self) -> float:
        return self._inner.monotonic()

    def sleep(self, seconds: float) -> None:
        if self._cancel.wait(seconds):
            raise _WaitCancelledError


_STOP_STATUS: dict[manager.StopOutcome, StopStatus] = {
    "stopped": "stopped",
    "not running": "not-running",
    "not ours": "not-ours",
    "unverified": "unverified",
}


class RealServers:
    """`ServersService` over `yyama.server` and one `StatsSampler`."""

    def __init__(
        self,
        paths: PathsSource,
        *,
        hardware: Callable[[], HardwareSample] = sample_hardware,
        deps: ServerDeps | None = None,
        make_sampler: Callable[[], StatsSampler] | None = None,
        ready_timeout: float = manager.DEFAULT_READY_TIMEOUT,
    ) -> None:
        """Make the adapter. The sampler is made at the first `sample_stats()`.

        Args:
            paths: Gives the locations now.
            hardware: Reads CPU, RAM and GPUs. The same reader must serve all samples (it
                keeps the CPU meter), so give the reader of the hardware service.
            deps: The outside world of the process manager. None for the real one.
            make_sampler: Makes the sampler. None for one over `live_servers`; tests give one
                with fakes.
            ready_timeout: Longest wait for a model load, in seconds.
        """
        self._paths = paths
        self._hardware = hardware
        self._deps = deps
        self._make_sampler = make_sampler
        self._ready_timeout = ready_timeout
        self._lock = threading.Lock()
        self._sampler: StatsSampler | None = None
        self._sampling = False
        self._closed = False

    def list_servers(self) -> ServerList:
        """See `ServersService.list_servers`."""
        listing = manager.list_servers(self._paths(), deps=self._deps)
        managed = [
            ManagedServer(
                record=item.server,
                url=item.url,
                base_url=openai_base_url(item.server.host, item.server.port),
                # `list_servers` asks `/health` by default, so the state is always set.
                state=item.state or "not responding",
                uptime_seconds=item.uptime_seconds,
            )
            for item in listing.servers
        ]
        return ServerList(managed, listing.external, [pruned_line(item) for item in listing.pruned])

    def start(self, target: str, cancel: threading.Event) -> StartOutcome:
        """See `ServersService.start`."""
        paths = self._paths()
        system = self._deps or ServerDeps()
        result = manager.start_server(paths, target, deps=system)
        server = result.server
        url = openai_base_url(server.host, server.port)
        if isinstance(result, manager.AlreadyRunning):
            return StartOutcome(
                "already-running", server.name, server, url, log_file=result.log_file
            )
        warnings: list[str] = []
        if result.removed_stale is not None:
            warnings.append(pruned_line(result.removed_stale))
        if result.log_warning is not None:
            warnings.append(f"Warning: {result.log_warning}")
        wait_deps = ServerDeps(
            processes=system.processes,
            spawn=system.spawn,
            port_free=system.port_free,
            open_client=system.open_client,
            clock=_CancelClock(system.clock, cancel),
            env=system.env,
            platform=system.platform,
        )
        try:
            waited = manager.wait_until_ready(
                paths, server, timeout=self._ready_timeout, handle=result.handle, deps=wait_deps
            )
        except _WaitCancelledError:
            return StartOutcome(
                "aborted",
                server.name,
                server,
                url,
                log_file=result.log_file,
                warnings=tuple(warnings),
            )
        if isinstance(waited, manager.Exited):
            return StartOutcome(
                "exited",
                server.name,
                exit_code=waited.exit_code,
                log_tail=tuple(waited.log_tail),
                log_file=waited.log_file,
                warnings=tuple(warnings),
            )
        status: StartStatus = "ready" if isinstance(waited, manager.Ready) else "timeout"
        return StartOutcome(
            status,
            server.name,
            server,
            url,
            elapsed_seconds=waited.elapsed,
            log_file=result.log_file,
            warnings=tuple(warnings),
        )

    def stop(self, name: str) -> StopResult:
        """See `ServersService.stop`."""
        result = manager.stop_server(self._paths(), name, deps=self._deps)
        return StopResult(
            name=result.server.name,
            pid=result.server.pid,
            status=_STOP_STATUS[result.outcome],
            forced=result.forced,
            detail=result.detail,
        )

    def stop_external(self, server: ExternalServer) -> StopResult:
        """See `ServersService.stop_external`."""
        result = external_module.stop_external(self._paths(), server, deps=self._deps)
        return StopResult(
            name=f"pid {server.pid}",
            pid=server.pid,
            status="stopped",
            forced=result.end.forced,
            detail=f"Stopped the external llama-server (PID {server.pid}).",
        )

    def tail_log(self, name: str, lines: int) -> list[str]:
        """See `ServersService.tail_log`."""
        return logs_module.tail_log(self._paths(), name, lines)

    def follow_log(
        self, name: str, lines: int, on_text: Callable[[str], None], cancel: threading.Event
    ) -> None:
        """See `ServersService.follow_log`."""
        logs_module.follow_log(self._paths(), name, on_text=on_text, stop=cancel, lines=lines)

    def _new_sampler(self) -> StatsSampler:
        if self._make_sampler is not None:
            return self._make_sampler()
        processes = None if self._deps is None else self._deps.processes
        # The paths are read at each tick: the Settings tab can change the folders.
        return StatsSampler(lambda: live_servers(self._paths(), processes), hardware=self._hardware)

    def sample_stats(self) -> StatsSnapshot:
        """See `ServersService.sample_stats`."""
        with self._lock:
            if self._closed:
                raise YyamaError("The statistics were closed: the app is ending.")
            if self._sampler is None:
                self._sampler = self._new_sampler()
            sampler = self._sampler
            self._sampling = True
        try:
            return sampler.tick()
        finally:
            with self._lock:
                self._sampling = False
                # `close()` came during the tick and left the client open for it.
                if self._closed:
                    sampler.close()

    def stats_history(self) -> History:
        """See `ServersService.stats_history`."""
        with self._lock:
            sampler = self._sampler
        if sampler is None:
            return History([], [], {}, {})
        return sampler.history()

    def close(self) -> None:
        """See `ServersService.close`."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            # A tick in work uses the client; it closes the sampler itself when it ends.
            if self._sampler is not None and not self._sampling:
                self._sampler.close()
