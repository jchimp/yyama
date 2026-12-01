"""The parts that talk to the real system: psutil, sockets, the environment, HTTP."""

import os
import socket
import sys
from pathlib import Path

import httpx
import pytest

from tests.server.fakes import FakeHealth
from tests.support import FakeChild, FakeSpawn
from yyama.core.http import create_client
from yyama.server.network import (
    connect_host,
    is_port_free,
    openai_base_url,
    probe_health,
    server_url,
)
from yyama.server.processes import PsutilProcesses, is_server_name
from yyama.server.spawn import server_env


def test_server_names() -> None:
    assert is_server_name("llama-server")
    assert is_server_name("LLAMA-SERVER.EXE")
    assert not is_server_name("llama-cli.exe")


def test_inspect_reads_this_process() -> None:
    # This test process, not a new one: unit tests start no process.
    info = PsutilProcesses().inspect(os.getpid())
    assert info is not None
    assert info.pid == os.getpid()
    assert info.name is not None
    assert info.started_at is not None
    assert info.started_at.tzinfo is not None


def test_inspect_of_a_pid_that_no_process_has() -> None:
    assert PsutilProcesses().inspect(2**22 + 7) is None


def test_listening_ports_reads_a_socket_of_this_process() -> None:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        assert port in PsutilProcesses().listening_ports(os.getpid())


def test_windows_stop_request_runs_the_helper_with_the_pid() -> None:
    spawn = FakeSpawn(child=FakeChild(code=0))
    table = PsutilProcesses(spawn=spawn, platform="win32")
    assert table.request_stop(1234)
    [args] = spawn.calls
    assert args[0] == sys.executable
    assert args[1:3] == ["-I", "-c"]
    assert "GenerateConsoleCtrlEvent(1, pid)" in args[3]
    assert args[4] == "1234"


def test_windows_stop_request_reports_a_helper_failure() -> None:
    assert not PsutilProcesses(
        spawn=FakeSpawn(child=FakeChild(code=2)), platform="win32"
    ).request_stop(1)
    assert not PsutilProcesses(
        spawn=FakeSpawn(error=FileNotFoundError("python")), platform="win32"
    ).request_stop(1)


def test_server_env_puts_the_folder_first_on_linux_only() -> None:
    folder = Path("/opt/llama")
    assert server_env({}, "linux", folder)["LD_LIBRARY_PATH"] == str(folder)
    assert (
        server_env({"LD_LIBRARY_PATH": "/usr/lib"}, "linux", folder)["LD_LIBRARY_PATH"]
        == f"{folder}:/usr/lib"
    )
    assert server_env({"A": "1"}, "win32", folder) == {"A": "1"}
    assert "DYLD_LIBRARY_PATH" in server_env({}, "darwin", folder)


def test_urls_use_the_loopback_for_all_addresses() -> None:
    assert connect_host("0.0.0.0") == "127.0.0.1"
    assert server_url("::", 8080) == "http://[::1]:8080"
    assert openai_base_url("127.0.0.1", 8080) == "http://127.0.0.1:8080/v1"


def test_a_port_that_is_held_is_not_free() -> None:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        assert not is_port_free("127.0.0.1", port)
    assert not is_port_free("host.invalid", 8080)


@pytest.mark.parametrize(
    ("code", "state"),
    [(200, "ready"), (503, "loading"), (500, "not responding"), (0, "not responding")],
)
def test_health_states(code: int, state: str) -> None:
    health = FakeHealth(code)
    with create_client(transport=httpx.MockTransport(health.handler)) as client:
        assert probe_health(client, "0.0.0.0", 9000) == state
    assert health.urls == ["http://127.0.0.1:9000/health"]
