"""Fakes of the outside world of the server feature: processes, spawn, ports, health."""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import httpx

from tests.support import FakeClock
from yyama.core.http import create_client
from yyama.core.paths import Paths
from yyama.core.schemas import (
    Config,
    FileKind,
    Install,
    InstallsFile,
    ModelFile,
    ModelsFile,
    ModelSource,
    RunningServer,
    StateFile,
)
from yyama.core.store import open_stores, update_config
from yyama.server.deps import ServerDeps
from yyama.server.processes import ProcessInfo, is_server_name
from yyama.server.spawn import SpawnRequest


@dataclass
class FakeProcess:
    """One process of the fake table."""

    pid: int
    name: str | None = "llama-server.exe"
    exe: str | None = None
    started_at: datetime | None = None
    cmdline: tuple[str, ...] = ()
    ports: list[int] = field(default_factory=list[int])
    ends_on_request: bool = True
    ends_on_kill: bool = True


class FakeProcesses:
    """A process table that holds only what the test adds.

    `unknown_pids_alive=True` makes every other PID a process whose data cannot be read: the
    liveness check keeps such a record (`unknown`). The tests of other features use it, so
    that a record they write counts as a running server.
    """

    def __init__(self, *, unknown_pids_alive: bool = False) -> None:
        self.unknown_pids_alive = unknown_pids_alive
        self.processes: dict[int, FakeProcess] = {}
        self.requests: list[int] = []
        self.kills: list[int] = []
        self.request_works = True

    def add(self, process: FakeProcess) -> FakeProcess:
        self.processes[process.pid] = process
        return process

    def end(self, pid: int) -> None:
        self.processes.pop(pid, None)

    def inspect(self, pid: int) -> ProcessInfo | None:
        process = self.processes.get(pid)
        if process is None:
            return ProcessInfo(pid, None, None, None) if self.unknown_pids_alive else None
        return ProcessInfo(
            process.pid, process.name, process.exe, process.started_at, process.cmdline
        )

    def find_servers(self) -> list[ProcessInfo]:
        found: list[ProcessInfo] = []
        for process in self.processes.values():
            if process.name is not None and is_server_name(process.name):
                info = self.inspect(process.pid)
                if info is not None:
                    found.append(info)
        return found

    def listening_ports(self, pid: int) -> list[int]:
        process = self.processes.get(pid)
        return [] if process is None else list(process.ports)

    def request_stop(self, pid: int) -> bool:
        self.requests.append(pid)
        process = self.processes.get(pid)
        if process is not None and process.ends_on_request and self.request_works:
            self.end(pid)
        return self.request_works

    def kill(self, pid: int) -> None:
        self.kills.append(pid)
        process = self.processes.get(pid)
        if process is not None and process.ends_on_kill:
            self.end(pid)


@dataclass
class FakeHandle:
    """A started fake server. `code` is the exit code once it ended."""

    pid: int
    code: int | None = None

    def poll(self) -> int | None:
        return self.code


class FakeServerSpawn:
    """Records each start and adds a `llama-server` process to the fake table."""

    def __init__(self, processes: FakeProcesses, clock: FakeClock) -> None:
        self.processes = processes
        self.clock = clock
        self.requests: list[SpawnRequest] = []
        self.handles: list[FakeHandle] = []
        self.error: OSError | None = None
        # When set, the started process has ended at once with this exit code.
        self.exit_code: int | None = None
        self.next_pid = 1000

    def __call__(self, request: SpawnRequest) -> FakeHandle:
        if self.error is not None:
            raise self.error
        self.requests.append(request)
        pid = self.next_pid
        self.next_pid += 1
        self.processes.add(
            FakeProcess(
                pid,
                name=request.command.name,
                exe=str(request.command),
                started_at=self.clock.now(),
                cmdline=(str(request.command), *request.args),
            )
        )
        handle = FakeHandle(pid)
        if self.exit_code is not None:
            handle.code = self.exit_code
            self.processes.end(pid)
        self.handles.append(handle)
        return handle


class FakePorts:
    """A port check: every port is free except the ones in `busy`."""

    def __init__(self) -> None:
        self.busy: set[int] = set()
        self.checked: list[int] = []

    def __call__(self, host: str, port: int) -> bool:
        self.checked.append(port)
        return port not in self.busy


class FakeHealth:
    """Answers of `/health`: the next status code from `codes`, then the last one again.

    A code of 0 is "no answer" (a connection error).
    """

    def __init__(self, *codes: int) -> None:
        self.codes = list(codes) or [200]
        self.urls: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.urls.append(str(request.url))
        code = self.codes.pop(0) if len(self.codes) > 1 else self.codes[0]
        if code == 0:
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(code)

    def opener(self) -> Callable[[], httpx.Client]:
        def open_client() -> httpx.Client:
            return create_client(transport=httpx.MockTransport(self.handler))

        return open_client


@dataclass
class FakeSystem:
    """All fakes together, and the `ServerDeps` that use them."""

    processes: FakeProcesses
    spawn: FakeServerSpawn
    ports: FakePorts
    health: FakeHealth
    clock: FakeClock
    platform: str = "linux"

    def deps(self) -> ServerDeps:
        return ServerDeps(
            processes=self.processes,
            spawn=self.spawn,
            port_free=self.ports,
            open_client=self.health.opener(),
            clock=self.clock,
            env={"PATH": "/usr/bin"},
            platform=self.platform,
        )


def make_system(clock: FakeClock, platform: str = "linux") -> FakeSystem:
    """Make a fake system with no process, all ports free, and a ready `/health`."""
    processes = FakeProcesses()
    return FakeSystem(
        processes=processes,
        spawn=FakeServerSpawn(processes, clock),
        ports=FakePorts(),
        health=FakeHealth(200),
        clock=clock,
        platform=platform,
    )


def write_log(path: Path, text: str) -> None:
    """Write a log file, with its folder."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")


INSTALL_ID = "b1-cpu"
SERVER_FILE = "llama-server.exe"


def add_install(paths: Paths, install_id: str = INSTALL_ID, *, default: bool = True) -> Path:
    """Record an install whose `llama-server` file exists. Returns the path of the file."""
    exe = paths.install_dir(install_id) / SERVER_FILE
    exe.parent.mkdir(parents=True, exist_ok=True)
    exe.write_bytes(b"")
    record = Install(
        id=install_id,
        tag=install_id.split("-")[0],
        backend="cpu",
        server_path=SERVER_FILE,
        installed_at=datetime(2026, 1, 1, tzinfo=UTC),
    )

    def add(current: InstallsFile) -> InstallsFile:
        current.installs.append(record)
        return current

    open_stores(paths).installs.update(add)
    if default:

        def set_default(config: Config) -> Config:
            config.default_install = install_id
            return config

        update_config(paths, set_default)
    return exe


def add_model(
    paths: Paths,
    alias: str,
    *,
    kind: FileKind = "model",
    source: ModelSource | None = None,
    on_disk: bool = True,
) -> Path:
    """Record a GGUF file (and write it, unless `on_disk` is False). Returns its path."""
    record_path = f"user/repo/{alias}.gguf"
    path = paths.model_path(record_path)
    if on_disk:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"GGUF")
    record = ModelFile(
        alias=alias,
        file=record_path,
        size_bytes=4,
        added_at=datetime(2026, 1, 1, tzinfo=UTC),
        kind=kind,
        source=source,
    )

    def add(current: ModelsFile) -> ModelsFile:
        current.models.append(record)
        return current

    open_stores(paths).models.update(add)
    return path


def add_record(
    paths: Paths,
    name: str,
    pid: int,
    *,
    model: str = "smol",
    port: int = 8080,
    started_at: datetime | None = None,
    install: str = INSTALL_ID,
) -> RunningServer:
    """Write a server record to `state.json`."""
    record = RunningServer(
        name=name,
        model=model,
        install=install,
        pid=pid,
        host="127.0.0.1",
        port=port,
        started_at=started_at or datetime(2026, 1, 1, tzinfo=UTC),
    )

    def add(current: StateFile) -> StateFile:
        current.servers.append(record)
        return current

    open_stores(paths).state.update(add)
    return record


def records(paths: Paths) -> list[RunningServer]:
    """The records in `state.json`, as stored."""
    return open_stores(paths).state.read().servers
