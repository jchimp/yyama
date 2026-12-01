from datetime import timedelta

import pytest

from tests.server.fakes import FakeProcess, FakeSystem, add_record, make_system
from tests.support import FakeClock
from yyama.core.errors import YyamaError
from yyama.core.paths import Paths
from yyama.server.external import list_external_servers, plan_stop_external, stop_external


def test_lists_servers_with_port_from_the_command_line_or_the_socket(system: FakeSystem) -> None:
    table = system.processes
    table.add(
        FakeProcess(
            30,
            cmdline=("llama-server", "-m", "C:\\models\\big.gguf", "--port=9001", "--host", "::"),
        )
    )
    table.add(
        FakeProcess(20, name="llama-server", cmdline=("llama-server", "-hf", "u/r"), ports=[8085])
    )
    table.add(FakeProcess(10, cmdline=("llama-server",)))
    table.add(FakeProcess(40, name="python.exe"))
    table.add(FakeProcess(50))
    found = list_external_servers(table, managed_pids={50})
    assert [(item.pid, item.port, item.model, item.host) for item in found] == [
        (10, None, None, None),
        (20, 8085, "u/r", None),
        (30, 9001, "big.gguf", "::"),
    ]


def test_plan_refuses_a_pid_that_is_not_a_llama_server(paths: Paths, system: FakeSystem) -> None:
    system.processes.add(FakeProcess(40, name="python.exe"))
    system.processes.add(FakeProcess(41, name=None))
    with pytest.raises(YyamaError, match=r"is python.exe, not llama-server"):
        plan_stop_external(paths, 40, system.deps())
    with pytest.raises(YyamaError, match="cannot be read"):
        plan_stop_external(paths, 41, system.deps())
    with pytest.raises(YyamaError, match="No process has the PID 42"):
        plan_stop_external(paths, 42, system.deps())
    assert system.processes.kills == []


def test_plan_refuses_a_server_that_yyama_started(paths: Paths, system: FakeSystem) -> None:
    system.processes.add(FakeProcess(50, started_at=system.clock.now()))
    add_record(paths, "smol", 50, started_at=system.clock.now())
    with pytest.raises(YyamaError, match="which yyama started") as caught:
        plan_stop_external(paths, 50, system.deps())
    assert caught.value.hint == "Stop it with `yyama stop smol`."


def test_stop_asks_first_on_linux(paths: Paths, system: FakeSystem) -> None:
    system.processes.add(FakeProcess(30, started_at=system.clock.now()))
    planned = plan_stop_external(paths, 30, system.deps())
    result = stop_external(paths, planned, system.deps())
    assert not result.end.forced
    assert system.processes.requests == [30]
    assert system.processes.kills == []


def test_stop_kills_at_once_on_windows(paths: Paths, fake_clock: FakeClock) -> None:
    windows = make_system(fake_clock, platform="win32")
    windows.processes.add(FakeProcess(30, started_at=fake_clock.now()))
    planned = plan_stop_external(paths, 30, windows.deps())
    result = stop_external(paths, planned, windows.deps())
    assert result.end.forced
    assert windows.processes.requests == []
    assert windows.processes.kills == [30]


def test_stop_refuses_when_the_pid_changed_since_the_question(
    paths: Paths, system: FakeSystem
) -> None:
    system.processes.add(FakeProcess(30, started_at=system.clock.now()))
    planned = plan_stop_external(paths, 30, system.deps())
    system.processes.add(FakeProcess(30, started_at=system.clock.now() + timedelta(seconds=5)))
    with pytest.raises(YyamaError, match="changed since the question"):
        stop_external(paths, planned, system.deps())
    assert system.processes.kills == []
