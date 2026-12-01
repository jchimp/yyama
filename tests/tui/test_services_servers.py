"""The servers adapter of the TUI over `yyama.server`, with fake processes, ports and health."""

import threading
from pathlib import Path

import pytest

from tests.server.fakes import (
    FakeHealth,
    FakeProcess,
    FakeProcesses,
    FakeSystem,
    add_install,
    add_model,
    add_record,
    make_system,
    records,
    write_log,
)
from tests.support import FakeClock
from yyama.core.errors import YyamaError
from yyama.core.paths import Paths
from yyama.core.schemas import Profile, RunningServer
from yyama.core.store import write_profile
from yyama.metrics.sampler import StatsSampler
from yyama.metrics.types import HardwareSample
from yyama.server import processes
from yyama.tui.services.servers import RealServers, connection_lines


@pytest.fixture(autouse=True)
def no_real_processes(monkeypatch: pytest.MonkeyPatch) -> None:
    """The liveness check must not see the processes of the machine."""
    monkeypatch.setattr(processes, "SYSTEM_PROCESSES", FakeProcesses())


@pytest.fixture
def system(fake_clock: FakeClock) -> FakeSystem:
    return make_system(fake_clock)


@pytest.fixture
def ready(paths: Paths) -> Path:
    """An install, the model `smol` and its profile. Returns the path of `llama-server`."""
    exe = add_install(paths)
    add_model(paths, "smol")
    write_profile(paths, Profile(name="smol", model="smol", port=8161))
    return exe


def adapter(paths: Paths, system: FakeSystem, **options: object) -> RealServers:
    return RealServers(lambda: paths, deps=system.deps(), **options)  # pyright: ignore[reportArgumentType]


def running(paths: Paths, system: FakeSystem, exe: Path, name: str, pid: int) -> RunningServer:
    """A recorded server whose process is alive."""
    record = add_record(paths, name, pid, port=8161, started_at=system.clock.now())
    system.processes.add(FakeProcess(pid, exe=str(exe), started_at=system.clock.now()))
    return record


def test_list_gives_managed_external_and_pruned(
    paths: Paths, ready: Path, system: FakeSystem
) -> None:
    running(paths, system, ready, "smol", 1000)
    add_record(paths, "gone", 1001)
    system.processes.add(FakeProcess(2000, cmdline=("llama-server", "--port", "9000")))
    listing = adapter(paths, system).list_servers()
    [managed] = listing.managed
    assert managed.record.name == "smol"
    assert managed.state == "ready"
    assert managed.base_url == "http://127.0.0.1:8161/v1"
    assert [(item.pid, item.port) for item in listing.external] == [(2000, 9000)]
    assert len(listing.pruned) == 1
    assert "Removed the record of 'gone' (PID 1001)" in listing.pruned[0]


def test_start_waits_until_ready(paths: Paths, ready: Path, system: FakeSystem) -> None:
    system.health = FakeHealth(503, 503, 200)
    outcome = adapter(paths, system).start("smol", threading.Event())
    assert outcome.status == "ready"
    assert outcome.name == "smol"
    assert outcome.url == "http://127.0.0.1:8161/v1"
    assert outcome.elapsed_seconds is not None
    assert [item.name for item in records(paths)] == ["smol"]


def test_start_returns_the_log_tail_when_the_process_ends(
    paths: Paths, ready: Path, system: FakeSystem
) -> None:
    system.spawn.exit_code = 1
    write_log(paths.log_file("smol"), "loading\nerror: bad model\n")
    outcome = adapter(paths, system).start("smol", threading.Event())
    assert outcome.status == "exited"
    assert outcome.exit_code == 1
    assert "error: bad model" in outcome.log_tail
    assert records(paths) == []


def test_a_cancel_ends_the_wait_and_not_the_server(
    paths: Paths, ready: Path, system: FakeSystem
) -> None:
    system.health = FakeHealth(503)
    cancel = threading.Event()
    cancel.set()
    outcome = adapter(paths, system).start("smol", cancel)
    assert outcome.status == "aborted"
    assert outcome.server is not None
    # The server runs on: its record is kept and nothing was asked to stop.
    assert [item.name for item in records(paths)] == ["smol"]
    assert system.processes.requests == []
    assert system.processes.kills == []


def test_start_of_a_running_profile_starts_nothing(
    paths: Paths, ready: Path, system: FakeSystem
) -> None:
    running(paths, system, ready, "smol", 1000)
    outcome = adapter(paths, system).start("smol", threading.Event())
    assert outcome.status == "already-running"
    assert system.spawn.requests == []


def test_a_timeout_does_not_stop_the_server(paths: Paths, ready: Path, system: FakeSystem) -> None:
    system.health = FakeHealth(503)
    outcome = adapter(paths, system, ready_timeout=0.0).start("smol", threading.Event())
    assert outcome.status == "timeout"
    assert [item.name for item in records(paths)] == ["smol"]


def test_start_errors_are_yyama_errors(paths: Paths, system: FakeSystem) -> None:
    with pytest.raises(YyamaError, match="No profile and no local model"):
        adapter(paths, system).start("nothing", threading.Event())


def test_stop_maps_the_outcome(paths: Paths, ready: Path, system: FakeSystem) -> None:
    running(paths, system, ready, "smol", 1000)
    result = adapter(paths, system).stop("smol")
    assert (result.name, result.pid, result.status) == ("smol", 1000, "stopped")
    assert records(paths) == []


def test_stop_of_a_dead_server_says_not_running(paths: Paths, system: FakeSystem) -> None:
    add_install(paths)
    add_record(paths, "smol", 1000)
    assert adapter(paths, system).stop("smol").status == "not-running"


def test_stop_external_checks_the_process_again(paths: Paths, system: FakeSystem) -> None:
    system.processes.add(FakeProcess(2000, cmdline=("llama-server", "--port", "9000")))
    servers = adapter(paths, system)
    [external] = servers.list_servers().external
    result = servers.stop_external(external)
    assert (result.pid, result.status) == (2000, "stopped")
    assert 2000 not in system.processes.processes


def test_stop_external_refuses_a_process_that_changed(paths: Paths, system: FakeSystem) -> None:
    system.processes.add(FakeProcess(2000, started_at=None))
    servers = adapter(paths, system)
    [external] = servers.list_servers().external
    system.processes.add(FakeProcess(2000, started_at=system.clock.now()))
    with pytest.raises(YyamaError, match="changed since the question"):
        servers.stop_external(external)
    assert 2000 in system.processes.processes


def test_logs_are_read_and_followed(paths: Paths, system: FakeSystem) -> None:
    write_log(paths.log_file("smol"), "one\ntwo\n")
    servers = adapter(paths, system)
    assert servers.tail_log("smol", 1) == ["two"]
    texts: list[str] = []
    stop = threading.Event()
    stop.set()
    servers.follow_log("smol", 5, texts.append, stop)
    assert texts == ["one\ntwo\n"]


class RecordingSampler(StatsSampler):
    """A sampler with no servers whose hardware read can wait for the test."""

    def __init__(self, gate: threading.Event | None = None) -> None:
        self.gate = gate
        self.entered = threading.Event()
        self.closed = 0
        super().__init__(lambda: [], hardware=self._hardware_sample)

    def _hardware_sample(self) -> HardwareSample:
        self.entered.set()
        if self.gate is not None:
            self.gate.wait(5)
        return HardwareSample(timestamp=1.0, cpu_percent=10.0)

    def close(self) -> None:
        self.closed += 1
        super().close()


def test_one_sampler_keeps_the_history_and_closes_once(paths: Paths, system: FakeSystem) -> None:
    made: list[RecordingSampler] = []

    def make() -> StatsSampler:
        made.append(RecordingSampler())
        return made[-1]

    servers = adapter(paths, system, make_sampler=make)
    assert servers.stats_history().cpu_percent == []
    for _ in range(3):
        servers.sample_stats()
    assert len(made) == 1
    assert servers.stats_history().cpu_percent == [10.0, 10.0, 10.0]
    servers.close()
    servers.close()
    assert made[0].closed == 1
    with pytest.raises(YyamaError, match="closed"):
        servers.sample_stats()


def test_a_close_during_a_sample_waits_for_its_end(paths: Paths, system: FakeSystem) -> None:
    gate = threading.Event()
    sampler = RecordingSampler(gate)
    servers = adapter(paths, system, make_sampler=lambda: sampler)
    worker = threading.Thread(target=servers.sample_stats)
    worker.start()
    assert sampler.entered.wait(5)
    servers.close()
    # The tick uses the HTTP client still; it is closed when the tick ends.
    assert sampler.closed == 0
    gate.set()
    worker.join(5)
    assert sampler.closed == 1


def test_connection_lines_are_those_of_the_cli() -> None:
    lines = connection_lines("0.0.0.0", 8161)
    assert lines[0] == "OpenAI-compatible base URL: http://127.0.0.1:8161/v1"
    assert '  $env:OPENAI_BASE_URL = "http://127.0.0.1:8161/v1"' in lines
    assert '  export OPENAI_BASE_URL="http://127.0.0.1:8161/v1"' in lines
