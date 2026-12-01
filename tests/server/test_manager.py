from datetime import timedelta
from pathlib import Path

import pytest

from tests.server.fakes import (
    FakeHealth,
    FakeProcess,
    FakeSystem,
    add_install,
    add_model,
    add_record,
    records,
    write_log,
)
from yyama.core.errors import YyamaError
from yyama.core.paths import Paths
from yyama.core.schemas import Config, ModelSource, Profile
from yyama.core.store import profile_exists, read_profile, update_config, write_profile
from yyama.server.manager import (
    AlreadyRunning,
    Exited,
    Ready,
    StartedServer,
    TimedOut,
    format_command,
    list_servers,
    resolve_run_target,
    start_server,
    stop_all_servers,
    stop_server,
    wait_until_ready,
)


@pytest.fixture
def ready(paths: Paths) -> Path:
    """An install and the model `smol`. Returns the path of `llama-server`."""
    exe = add_install(paths)
    add_model(paths, "smol")
    return exe


def _started(paths: Paths, system: FakeSystem, target: str | None = "smol") -> StartedServer:
    result = start_server(paths, target, deps=system.deps())
    assert isinstance(result, StartedServer)
    return result


def _set_config(paths: Paths, **values: object) -> None:
    def change(config: Config) -> Config:
        for key, value in values.items():
            setattr(config, key, value)
        return config

    update_config(paths, change)


# --- resolve_run_target -------------------------------------------------------------------


def test_a_profile_wins_over_a_model_of_the_same_name(paths: Paths, ready: Path) -> None:
    add_model(paths, "other")
    write_profile(paths, Profile(name="smol", model="other"))
    target = resolve_run_target(paths, "smol")
    assert target.profile.model == "other"
    assert not target.created_profile


def test_a_model_alias_makes_its_profile(paths: Paths, ready: Path) -> None:
    target = resolve_run_target(paths, "SMOL")
    assert target.created_profile
    assert target.profile.name == "smol"
    assert profile_exists(paths, "smol")
    assert not resolve_run_target(paths, "smol").created_profile


def test_a_missing_model_file_fails_and_makes_no_profile(paths: Paths) -> None:
    add_model(paths, "gone", on_disk=False)
    with pytest.raises(YyamaError, match="was not found"):
        resolve_run_target(paths, "gone")
    assert not profile_exists(paths, "gone")


def test_no_name_uses_the_default_profile(paths: Paths, ready: Path) -> None:
    write_profile(paths, Profile(name="fast", model="smol"))
    _set_config(paths, default_profile="fast")
    assert resolve_run_target(paths, None).profile.name == "fast"


def test_no_name_and_no_default_fails(paths: Paths) -> None:
    with pytest.raises(YyamaError, match="no default profile is set") as caught:
        resolve_run_target(paths, None)
    assert "yyama profile default" in (caught.value.hint or "")


def test_a_default_profile_without_file_fails(paths: Paths) -> None:
    _set_config(paths, default_profile="gone")
    with pytest.raises(YyamaError, match="'gone' does not exist"):
        resolve_run_target(paths, None)


def test_an_unknown_name_lists_profiles_and_models(paths: Paths, ready: Path) -> None:
    write_profile(paths, Profile(name="fast", model="smol"))
    with pytest.raises(YyamaError, match=r"Profiles: fast\. Models: smol\.") as caught:
        resolve_run_target(paths, "nope")
    assert "yyama pull" in (caught.value.hint or "")


def test_a_reference_that_is_not_local_names_pull(paths: Paths) -> None:
    with pytest.raises(YyamaError, match="is not local") as caught:
        resolve_run_target(paths, "user/repo:Q4_K_M")
    assert caught.value.hint == "Download it first with `yyama pull user/repo:Q4_K_M`."


def test_a_reference_finds_the_model_it_was_pulled_from(paths: Paths) -> None:
    add_model(paths, "smol", source=ModelSource(repo="u/r", quant="Q4", filename="a.gguf"))
    assert resolve_run_target(paths, "u/r:Q4").profile.name == "smol"
    assert resolve_run_target(paths, "u/r").profile.name == "smol"


# --- start_server ---------------------------------------------------------------------------


def test_start_spawns_with_an_argument_list_and_records_the_server(
    paths: Paths, ready: Path, system: FakeSystem
) -> None:
    result = _started(paths, system)

    request = system.spawn.requests[0]
    assert request.command == ready
    assert request.cwd == paths.install_dir("b1-cpu")
    assert request.log_file == paths.log_file("smol")
    assert request.args[:2] == ["-m", str(paths.model_path("user/repo/smol.gguf"))]
    assert "--metrics" in request.args
    assert request.args[request.args.index("--port") + 1] == "8080"
    # Linux: the folder of the executable goes first in the library path.
    assert request.env["LD_LIBRARY_PATH"] == str(ready.parent)
    assert result.created_profile
    assert records(paths) == [result.server]
    assert result.server.pid == 1000
    assert result.server.started_at == system.clock.now()
    log = paths.log_file("smol").read_text(encoding="utf-8")
    assert "[yyama] 2026-01-01T00:00:00+00:00 start of 'smol': " in log
    assert "--metrics" in log


def test_start_passes_the_profile_settings_and_its_files(
    paths: Paths, ready: Path, system: FakeSystem
) -> None:
    add_model(paths, "proj", kind="mmproj")
    add_model(paths, "draft")
    write_profile(
        paths,
        Profile(name="fast", model="smol", mmproj="proj", draft_model="draft", gpu_layers="all"),
    )
    result = _started(paths, system, "fast")
    args = system.spawn.requests[0].args
    assert args[args.index("--mmproj") + 1] == str(paths.model_path("user/repo/proj.gguf"))
    assert args[args.index("--model-draft") + 1] == str(paths.model_path("user/repo/draft.gguf"))
    assert args[args.index("-ngl") + 1] == "all"
    assert result.server.mmproj == "proj"
    assert result.server.draft_model == "draft"


def test_start_fails_when_the_projector_is_gone_and_names_the_option(
    paths: Paths, ready: Path, system: FakeSystem
) -> None:
    write_profile(paths, Profile(name="fast", model="smol", mmproj="proj"))
    with pytest.raises(YyamaError, match="uses the projector 'proj'") as caught:
        start_server(paths, "fast", deps=system.deps())
    assert "--no-mmproj" in (caught.value.hint or "")
    assert system.spawn.requests == []


def test_start_names_llama_install_when_nothing_is_installed(
    paths: Paths, system: FakeSystem
) -> None:
    add_model(paths, "smol")
    with pytest.raises(YyamaError, match=r"No llama.cpp version is installed") as caught:
        start_server(paths, "smol", deps=system.deps())
    assert caught.value.hint == "Use `yyama llama install` first."


def test_start_fails_for_an_unknown_install_of_the_profile(
    paths: Paths, ready: Path, system: FakeSystem
) -> None:
    write_profile(paths, Profile(name="fast", model="smol", install="b9-cuda"))
    with pytest.raises(YyamaError, match=r"'b9-cuda' \(set in the profile 'fast'\)"):
        start_server(paths, "fast", deps=system.deps())


def test_start_fails_when_the_server_file_is_missing(
    paths: Paths, ready: Path, system: FakeSystem
) -> None:
    ready.unlink()
    with pytest.raises(YyamaError, match="has no llama-server file") as caught:
        start_server(paths, "smol", deps=system.deps())
    assert "--force" in (caught.value.hint or "")


def test_start_fails_when_the_model_file_is_missing_and_keeps_the_record(
    paths: Paths, ready: Path, system: FakeSystem
) -> None:
    write_profile(paths, Profile(name="fast", model="smol"))
    paths.model_path("user/repo/smol.gguf").unlink()
    with pytest.raises(YyamaError, match="was not found"):
        start_server(paths, "fast", deps=system.deps())
    assert system.spawn.requests == []


def test_a_spawn_error_writes_no_record(paths: Paths, ready: Path, system: FakeSystem) -> None:
    system.spawn.error = PermissionError("denied")
    with pytest.raises(YyamaError, match="Could not start"):
        start_server(paths, "smol", deps=system.deps())
    assert records(paths) == []


def test_a_large_log_becomes_the_old_log(paths: Paths, ready: Path, system: FakeSystem) -> None:
    write_log(paths.log_file("smol"), "x" * (10 * 1024 * 1024 + 1))
    result = _started(paths, system)
    assert result.log_warning is None
    assert paths.old_log_file("smol").stat().st_size == 10 * 1024 * 1024 + 1
    assert paths.log_file("smol").stat().st_size < 1000


# --- ports ----------------------------------------------------------------------------------


def test_the_first_free_port_from_the_range_start(
    paths: Paths, ready: Path, system: FakeSystem
) -> None:
    _set_config(paths, port_range_start=9000)
    system.ports.busy = {9000, 9001}
    assert _started(paths, system).server.port == 9002


def test_the_port_of_a_recorded_server_is_skipped(
    paths: Paths, ready: Path, system: FakeSystem
) -> None:
    system.processes.add(FakeProcess(77, started_at=system.clock.now()))
    add_record(paths, "other", 77, port=8080, started_at=system.clock.now())
    assert _started(paths, system).server.port == 8081


def test_a_fixed_port_and_port_option(paths: Paths, ready: Path, system: FakeSystem) -> None:
    write_profile(paths, Profile(name="fast", model="smol", port=9100))
    assert _started(paths, system, "fast").server.port == 9100
    result = start_server(paths, "smol", port=9200, deps=system.deps())
    assert isinstance(result, StartedServer)
    assert result.server.port == 9200


def test_a_fixed_port_in_use_fails_and_starts_nothing(
    paths: Paths, ready: Path, system: FakeSystem
) -> None:
    system.ports.busy = {9100}
    with pytest.raises(YyamaError, match=r"port 9100 on 127.0.0.1 is in use"):
        start_server(paths, "smol", port=9100, deps=system.deps())
    assert system.spawn.requests == []


def test_a_fixed_port_of_a_recorded_server_fails(
    paths: Paths, ready: Path, system: FakeSystem
) -> None:
    system.processes.add(FakeProcess(77, started_at=system.clock.now()))
    add_record(paths, "other", 77, port=9100, started_at=system.clock.now())
    with pytest.raises(YyamaError, match="used by the server 'other'"):
        start_server(paths, "smol", port=9100, deps=system.deps())


# --- one server per profile -----------------------------------------------------------------


def test_a_running_profile_is_not_started_twice(
    paths: Paths, ready: Path, system: FakeSystem
) -> None:
    first = _started(paths, system)
    second = start_server(paths, "smol", deps=system.deps())
    assert isinstance(second, AlreadyRunning)
    assert second.server == first.server
    assert len(system.spawn.requests) == 1


def test_a_record_of_a_dead_process_is_replaced(
    paths: Paths, ready: Path, system: FakeSystem
) -> None:
    first = _started(paths, system)
    system.processes.end(first.server.pid)
    second = _started(paths, system)
    assert second.removed_stale is not None
    assert second.removed_stale.reason == "gone"
    assert records(paths) == [second.server]


def test_a_reused_pid_is_not_taken_for_the_server(
    paths: Paths, ready: Path, system: FakeSystem
) -> None:
    first = _started(paths, system)
    system.processes.end(first.server.pid)
    system.processes.add(FakeProcess(first.server.pid, name="notepad.exe"))
    second = _started(paths, system)
    assert second.removed_stale is not None
    assert second.removed_stale.reason == "foreign"
    assert first.server.pid not in system.processes.kills


# --- wait_until_ready -----------------------------------------------------------------------


def test_wait_returns_ready_after_loading(paths: Paths, ready: Path, system: FakeSystem) -> None:
    system.health = FakeHealth(0, 503, 503, 200)
    result = _started(paths, system)
    seen: list[str] = []
    waited = wait_until_ready(
        paths,
        result.server,
        handle=result.handle,
        on_progress=lambda _, state: seen.append(state),
        deps=system.deps(),
    )
    assert isinstance(waited, Ready)
    assert seen == ["not responding", "loading", "loading"]
    assert waited.elapsed == pytest.approx(1.5)
    assert system.health.urls[-1] == "http://127.0.0.1:8080/health"


def test_wait_returns_the_log_tail_when_the_process_ends(
    paths: Paths, ready: Path, system: FakeSystem
) -> None:
    system.health = FakeHealth(503)
    result = _started(paths, system)
    with paths.log_file("smol").open("a", encoding="utf-8") as log:
        log.write("error: unknown argument: --bad\n")
    handle = system.spawn.handles[0]
    handle.code = 1
    system.processes.end(handle.pid)
    waited = wait_until_ready(paths, result.server, handle=handle, deps=system.deps())
    assert isinstance(waited, Exited)
    assert waited.exit_code == 1
    assert waited.log_tail[-1] == "error: unknown argument: --bad"
    assert records(paths) == []


def test_wait_sees_an_end_by_the_pid_without_a_handle(
    paths: Paths, ready: Path, system: FakeSystem
) -> None:
    result = _started(paths, system)
    system.processes.end(result.server.pid)
    waited = wait_until_ready(paths, result.server, deps=system.deps())
    assert isinstance(waited, Exited)
    assert waited.exit_code is None


def test_wait_times_out_and_stops_nothing(paths: Paths, ready: Path, system: FakeSystem) -> None:
    system.health = FakeHealth(503)
    result = _started(paths, system)
    waited = wait_until_ready(
        paths, result.server, timeout=3, handle=result.handle, deps=system.deps()
    )
    assert isinstance(waited, TimedOut)
    assert system.processes.kills == []
    assert records(paths) == [result.server]


# --- list_servers ---------------------------------------------------------------------------


def test_list_gives_the_state_uptime_and_external_servers(
    paths: Paths, ready: Path, system: FakeSystem
) -> None:
    system.health = FakeHealth(503)
    result = _started(paths, system)
    system.processes.add(FakeProcess(4000, cmdline=("llama-server", "--port", "9000")))
    system.clock.advance(65)
    listing = list_servers(paths, deps=system.deps())
    [status] = listing.servers
    assert status.server == result.server
    assert status.state == "loading"
    assert status.uptime_seconds == 65
    assert status.url == "http://127.0.0.1:8080"
    assert [(item.pid, item.port) for item in listing.external] == [(4000, 9000)]


def test_list_removes_dead_and_reused_records(paths: Paths, system: FakeSystem) -> None:
    now = system.clock.now()
    system.processes.add(FakeProcess(11, started_at=now))
    system.processes.add(FakeProcess(12, name="python.exe", started_at=now))
    system.processes.add(FakeProcess(13, started_at=now + timedelta(minutes=5)))
    for name, pid in (("live", 11), ("reused", 12), ("dead", 10), ("later", 13)):
        add_record(paths, name, pid, started_at=now, port=8000 + pid)
    listing = list_servers(paths, check_health=False, deps=system.deps())
    assert [item.server.name for item in listing.servers] == ["live"]
    assert {(item.server.name, item.reason) for item in listing.pruned} == {
        ("reused", "foreign"),
        ("dead", "gone"),
        ("later", "foreign"),
    }
    assert [item.name for item in records(paths)] == ["live"]
    # A recorded server is not listed again as external.
    assert [item.pid for item in listing.external] == [13]


def test_list_keeps_a_record_that_cannot_be_checked(paths: Paths, system: FakeSystem) -> None:
    system.processes.add(FakeProcess(11, name=None))
    add_record(paths, "hidden", 11)
    listing = list_servers(paths, check_health=False, deps=system.deps())
    assert [item.server.name for item in listing.servers] == ["hidden"]
    assert listing.pruned == []


# --- stop -----------------------------------------------------------------------------------


def test_stop_asks_first_and_removes_the_record(
    paths: Paths, ready: Path, system: FakeSystem
) -> None:
    result = _started(paths, system)
    stopped = stop_server(paths, "smol", deps=system.deps())
    assert stopped.outcome == "stopped"
    assert not stopped.forced
    assert system.processes.requests == [result.server.pid]
    assert system.processes.kills == []
    assert records(paths) == []


def test_stop_kills_after_the_grace_time(paths: Paths, ready: Path, system: FakeSystem) -> None:
    result = _started(paths, system)
    system.processes.processes[result.server.pid].ends_on_request = False
    stopped = stop_server(paths, "smol", grace_seconds=2, deps=system.deps())
    assert stopped.forced
    assert system.processes.kills == [result.server.pid]
    assert sum(system.clock.sleeps) == pytest.approx(2)


def test_stop_kills_at_once_when_the_request_cannot_be_sent(
    paths: Paths, ready: Path, system: FakeSystem
) -> None:
    result = _started(paths, system)
    system.processes.request_works = False
    stopped = stop_server(paths, "smol", deps=system.deps())
    assert stopped.forced
    assert system.processes.kills == [result.server.pid]
    assert system.clock.sleeps == []


def test_stop_does_not_kill_a_reused_pid(paths: Paths, ready: Path, system: FakeSystem) -> None:
    result = _started(paths, system)
    pid = result.server.pid
    system.processes.end(pid)
    system.processes.add(FakeProcess(pid, name="llama-server.exe", exe=str(ready)))
    system.processes.processes[pid].started_at = system.clock.now() + timedelta(hours=1)
    stopped = stop_server(paths, "smol", deps=system.deps())
    assert stopped.outcome == "not ours"
    assert system.processes.requests == []
    assert system.processes.kills == []
    assert records(paths) == []


def test_stop_does_not_kill_another_install_that_got_the_pid(
    paths: Paths, ready: Path, system: FakeSystem
) -> None:
    result = _started(paths, system)
    pid = result.server.pid
    system.processes.processes[pid].exe = str(paths.home / "elsewhere" / "llama-server.exe")
    stopped = stop_server(paths, "smol", deps=system.deps())
    assert stopped.outcome == "not ours"
    assert system.processes.kills == []


def test_stop_keeps_a_record_that_cannot_be_checked(paths: Paths, system: FakeSystem) -> None:
    system.processes.add(FakeProcess(11, name=None))
    add_record(paths, "hidden", 11)
    stopped = stop_server(paths, "hidden", deps=system.deps())
    assert stopped.outcome == "unverified"
    assert system.processes.kills == []
    assert len(records(paths)) == 1


def test_stop_of_a_gone_process_removes_the_record(paths: Paths, system: FakeSystem) -> None:
    add_record(paths, "dead", 11)
    assert stop_server(paths, "dead", deps=system.deps()).outcome == "not running"
    assert records(paths) == []


def test_stop_of_an_unknown_name_lists_the_records(paths: Paths, system: FakeSystem) -> None:
    add_record(paths, "dead", 11)
    with pytest.raises(YyamaError, match=r"No server 'x' is recorded\. Recorded servers: dead\."):
        stop_server(paths, "x", deps=system.deps())


def test_stop_fails_and_keeps_the_record_when_the_kill_does_not_work(
    paths: Paths, ready: Path, system: FakeSystem
) -> None:
    result = _started(paths, system)
    process = system.processes.processes[result.server.pid]
    process.ends_on_request = False
    process.ends_on_kill = False
    with pytest.raises(YyamaError, match="did not end"):
        stop_server(paths, "smol", grace_seconds=1, kill_wait_seconds=1, deps=system.deps())
    assert len(records(paths)) == 1


def test_stop_all_checks_each_server(paths: Paths, ready: Path, system: FakeSystem) -> None:
    write_profile(paths, Profile(name="fast", model="smol"))
    first = _started(paths, system)
    second = _started(paths, system, "fast")
    system.processes.end(second.server.pid)
    results = stop_all_servers(paths, deps=system.deps())
    assert {(item.server.name, item.outcome) for item in results} == {
        ("smol", "stopped"),
        ("fast", "not running"),
    }
    assert system.processes.requests == [first.server.pid]
    assert records(paths) == []
    assert stop_all_servers(paths, deps=system.deps()) == []


def test_format_command_quotes_only_what_needs_it() -> None:
    exe = Path("/opt/llama-server")
    line = format_command(exe, ["-m", "/a b/m.gguf", "--port", "8080"])
    assert line == f'{exe} -m "/a b/m.gguf" --port 8080'


def test_the_created_profile_has_default_settings(
    paths: Paths, ready: Path, system: FakeSystem
) -> None:
    _started(paths, system)
    profile = read_profile(paths, "smol")
    assert profile == Profile(name="smol", model="smol")
