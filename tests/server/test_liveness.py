"""The liveness check, and its use by the features that ask "does a server run?"."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from tests.server.fakes import (
    FakeProcess,
    FakeProcesses,
    add_install,
    add_model,
    add_record,
    records,
)
from tests.support import CliResult
from yyama.core.errors import YyamaError
from yyama.core.paths import Paths
from yyama.core.schemas import Profile
from yyama.core.store import write_profile
from yyama.files.usage import find_users
from yyama.installer.install import remove_install
from yyama.profiles.rules import list_profiles, plan_delete, rename_profile
from yyama.server import processes
from yyama.server.liveness import identify_info, live_servers, reconcile_servers
from yyama.server.processes import ProcessInfo

START = datetime(2026, 1, 1, tzinfo=UTC)

type Cli = Callable[..., CliResult]


def _info(
    *,
    name: str | None = "llama-server.exe",
    exe: str | None = None,
    started_at: datetime | None = START,
) -> ProcessInfo:
    return ProcessInfo(11, name, exe, started_at)


def test_the_started_process_is_ours(paths: Paths) -> None:
    record = add_record(paths, "smol", 11, started_at=START)
    assert identify_info(paths, record, _info()).identity == "ours"
    later = _info(started_at=START + timedelta(seconds=3))
    assert identify_info(paths, record, later).identity == "ours"


def test_no_process_is_gone(paths: Paths) -> None:
    record = add_record(paths, "smol", 11)
    assert identify_info(paths, record, None).identity == "gone"


@pytest.mark.parametrize(
    "info",
    [
        _info(name="notepad.exe"),
        _info(started_at=START + timedelta(minutes=1)),
        _info(name=None, started_at=START - timedelta(hours=1)),
    ],
)
def test_another_process_with_the_pid_is_foreign(paths: Paths, info: ProcessInfo) -> None:
    record = add_record(paths, "smol", 11, started_at=START)
    assert identify_info(paths, record, info).identity == "foreign"


def test_a_missing_fact_is_unknown_never_ours(paths: Paths) -> None:
    record = add_record(paths, "smol", 11, started_at=START)
    assert identify_info(paths, record, _info(name=None)).identity == "unknown"
    assert identify_info(paths, record, _info(started_at=None)).identity == "unknown"


def test_the_executable_must_be_the_one_of_the_install(paths: Paths, tmp_path: Path) -> None:
    exe = add_install(paths)
    record = add_record(paths, "smol", 11, started_at=START)
    assert identify_info(paths, record, _info(exe=str(exe))).identity == "ours"
    other = tmp_path / "llama-server.exe"
    other.write_bytes(b"")
    assert identify_info(paths, record, _info(exe=str(other))).identity == "foreign"


def test_without_install_record_the_name_decides(paths: Paths) -> None:
    record = add_record(paths, "smol", 11, started_at=START)
    assert identify_info(paths, record, _info(exe="/x/llama-server")).identity == "ours"


def test_reconcile_removes_only_the_ended_records(paths: Paths) -> None:
    table = FakeProcesses()
    table.add(FakeProcess(11, started_at=START))
    add_record(paths, "b-live", 11, started_at=START)
    add_record(paths, "a-dead", 12, started_at=START, port=8081)
    result = reconcile_servers(paths, table)
    assert [item.name for item in result.live] == ["b-live"]
    assert [(item.server.name, item.reason) for item in result.pruned] == [("a-dead", "gone")]
    assert [item.name for item in records(paths)] == ["b-live"]


def test_live_servers_uses_the_system_table_by_default(
    paths: Paths, monkeypatch: pytest.MonkeyPatch
) -> None:
    table = FakeProcesses()
    monkeypatch.setattr(processes, "SYSTEM_PROCESSES", table)
    add_record(paths, "dead", 12)
    assert live_servers(paths) == []
    assert records(paths) == []


def test_no_state_file_is_written_when_nothing_ended(paths: Paths) -> None:
    assert live_servers(paths, FakeProcesses()) == []
    assert not paths.state_file.exists()


# --- The features use the live servers --------------------------------------------------------
# The conftest of this folder gives an empty process table, so every record here is of a
# server that ended.


def test_a_dead_server_does_not_block_files_rm(paths: Paths) -> None:
    add_model(paths, "smol")
    add_record(paths, "smol", 11)
    assert not find_users(paths, "smol").in_use
    assert records(paths) == []


def test_a_live_server_still_blocks_files_rm(paths: Paths, monkeypatch: pytest.MonkeyPatch) -> None:
    table = FakeProcesses()
    table.add(FakeProcess(11, started_at=START))
    monkeypatch.setattr(processes, "SYSTEM_PROCESSES", table)
    add_record(paths, "smol", 11, started_at=START)
    usage = find_users(paths, "smol")
    assert [user.describe() for user in usage.users] == ["server 'smol' (model, PID 11)"]


def test_a_dead_server_does_not_block_llama_rm(paths: Paths) -> None:
    add_install(paths)
    add_record(paths, "smol", 11)
    remove_install(paths, "b1-cpu", dry_run=True)


def test_a_live_server_still_blocks_llama_rm(paths: Paths, monkeypatch: pytest.MonkeyPatch) -> None:
    table = FakeProcesses()
    table.add(FakeProcess(11, started_at=START))
    monkeypatch.setattr(processes, "SYSTEM_PROCESSES", table)
    add_install(paths)
    add_record(paths, "smol", 11, started_at=START)
    with pytest.raises(YyamaError, match="used by a running server: smol"):
        remove_install(paths, "b1-cpu", dry_run=True)


def test_a_dead_server_does_not_block_profile_rename_and_rm(paths: Paths) -> None:
    write_profile(paths, Profile(name="fast", model="smol"))
    add_record(paths, "fast", 11)
    plan_delete(paths, "fast")
    rename_profile(paths, "fast", "quick")


def test_a_dead_server_does_not_show_as_running_in_list(
    paths: Paths, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_profile(paths, Profile(name="fast", model="smol"))
    add_record(paths, "fast", 11)
    assert [row.running for row in list_profiles(paths).rows] == [False]
    table = FakeProcesses()
    table.add(FakeProcess(11, started_at=START))
    monkeypatch.setattr(processes, "SYSTEM_PROCESSES", table)
    add_record(paths, "fast", 11, started_at=START)
    assert [row.running for row in list_profiles(paths).rows] == [True]
    with pytest.raises(YyamaError, match="running server 'fast'"):
        plan_delete(paths, "fast")


def test_list_command_shows_stopped_for_a_dead_server(paths: Paths, cli: Cli) -> None:
    write_profile(paths, Profile(name="fast", model="smol"))
    add_record(paths, "fast", 11)
    result = cli("list", "--json")
    assert '"running": false' in result.stdout
