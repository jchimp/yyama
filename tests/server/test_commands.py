from collections.abc import Callable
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
from tests.support import CliResult, PromptAnswers
from yyama.core.paths import Paths
from yyama.server import external, manager
from yyama.server.commands import format_uptime

type Cli = Callable[..., CliResult]


@pytest.fixture(autouse=True)
def fake_world(system: FakeSystem, monkeypatch: pytest.MonkeyPatch) -> FakeSystem:
    """The commands call the plain functions with no deps; those then get the fakes."""
    monkeypatch.setattr(manager, "ServerDeps", system.deps)
    monkeypatch.setattr(external, "ServerDeps", system.deps)
    return system


@pytest.fixture
def ready(paths: Paths) -> Path:
    exe = add_install(paths)
    add_model(paths, "smol")
    return exe


# --- run ------------------------------------------------------------------------------------


def test_run_waits_then_prints_the_url_and_the_variables(
    cli: Cli, ready: Path, system: FakeSystem
) -> None:
    system.health = FakeHealth(503, 200)
    result = cli("run", "smol")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == [
        "OpenAI-compatible base URL: http://127.0.0.1:8080/v1",
        "",
        "PowerShell:",
        '  $env:OPENAI_BASE_URL = "http://127.0.0.1:8080/v1"',
        '  $env:OPENAI_API_KEY = "sk-no-key-required"',
        "",
        "Bash:",
        '  export OPENAI_BASE_URL="http://127.0.0.1:8080/v1"',
        '  export OPENAI_API_KEY="sk-no-key-required"',
    ]
    assert "Made the profile 'smol' for the model 'smol'." in result.stderr
    assert "Started 'smol' (PID 1000) on 127.0.0.1:8080." in result.stderr
    assert "Waiting until 'smol' is ready: it loads the model (0 s)" in result.stderr
    assert "'smol' is ready (PID 1000, loaded in 0.5 s)." in result.stderr


def test_run_says_that_the_server_runs_already(cli: Cli, ready: Path, system: FakeSystem) -> None:
    cli("run", "smol")
    result = cli("run", "smol")
    assert result.exit_code == 0
    assert "'smol' is already running (PID 1000)" in result.stderr
    assert "OpenAI-compatible base URL" in result.stdout
    assert len(system.spawn.requests) == 1


def test_run_no_wait_and_port(cli: Cli, ready: Path, system: FakeSystem) -> None:
    system.health = FakeHealth(0)
    result = cli("run", "smol", "--port", "9300", "--no-wait")
    assert result.exit_code == 0
    assert "http://127.0.0.1:9300/v1" in result.stdout
    assert system.health.urls == []


def test_run_shows_the_log_and_cleans_up_when_the_server_ends(
    cli: Cli, paths: Paths, ready: Path, system: FakeSystem
) -> None:
    system.spawn.exit_code = 1
    write_log(paths.log_file("smol"), "error: invalid argument: -ngl\n")
    result = cli("run", "smol")
    assert result.exit_code == 1
    assert "  error: invalid argument: -ngl" in result.stderr
    assert "ended before it was ready (exit code 1)" in result.stderr
    assert "yyama logs smol" in result.stderr
    assert records(paths) == []


def test_run_timeout_does_not_stop_the_server(
    cli: Cli, paths: Paths, ready: Path, system: FakeSystem
) -> None:
    system.health = FakeHealth(503)
    result = cli("run", "smol", "--timeout", "2")
    assert result.exit_code == 1
    assert "was not ready after 2 seconds. It was NOT stopped" in result.stderr
    assert system.processes.kills == []
    assert len(records(paths)) == 1


def test_run_never_downloads(cli: Cli, system: FakeSystem) -> None:
    result = cli("run", "user/repo:Q4_K_M")
    assert result.exit_code == 1
    assert "Download it first with `yyama pull user/repo:Q4_K_M`." in result.stderr
    assert system.spawn.requests == []


# --- stop -----------------------------------------------------------------------------------


def test_stop_one_and_all(cli: Cli, ready: Path) -> None:
    cli("run", "smol")
    result = cli("stop", "smol")
    assert result.exit_code == 0
    assert result.stdout == "Stopped 'smol' (PID 1000).\n"
    cli("run", "smol")
    assert cli("stop", "--all").stdout == "Stopped 'smol' (PID 1001).\n"
    assert cli("stop", "--all").stdout == "No server is recorded. Nothing to stop.\n"


def test_stop_reports_a_record_of_a_dead_server(cli: Cli, paths: Paths) -> None:
    add_record(paths, "smol", 77)
    result = cli("stop", "smol")
    assert result.exit_code == 0
    assert "'smol' was not running. No process has the PID 77." in result.stdout


def test_stop_needs_exactly_one_target(cli: Cli) -> None:
    for args in ((), ("smol", "--all"), ("--all", "--pid", "5")):
        result = cli("stop", *args)
        assert result.exit_code == 1
        assert "Give one of" in result.stderr
    assert "--pid only" in cli("stop", "smol", "--yes").stderr


def test_stop_pid_dry_run_stops_nothing(cli: Cli, system: FakeSystem) -> None:
    system.processes.add(FakeProcess(4000, cmdline=("llama-server", "--port", "9000")))
    result = cli("stop", "--pid", "4000", "--dry-run")
    assert result.exit_code == 0
    assert "Will stop the external llama-server with the PID 4000: port 9000" in result.stdout
    assert "Dry run: nothing was changed." in result.stdout
    assert system.processes.kills == []
    assert system.processes.requests == []


def test_stop_pid_asks_and_stops(
    cli: Cli, system: FakeSystem, answer_prompts: PromptAnswers
) -> None:
    system.processes.add(FakeProcess(4000))
    answer_prompts.reply = False
    result = cli("stop", "--pid", "4000")
    assert result.exit_code == 1
    assert system.processes.requests == []
    assert answer_prompts.questions == ["Stop the llama-server with the PID 4000?"]
    answer_prompts.reply = True
    result = cli("stop", "--pid", "4000")
    assert result.exit_code == 0
    assert "Stopped the external llama-server (PID 4000)." in result.stdout


def test_stop_pid_without_terminal_needs_yes(cli: Cli, system: FakeSystem) -> None:
    system.processes.add(FakeProcess(4000))
    result = cli("stop", "--pid", "4000")
    assert result.exit_code == 1
    assert "not a terminal" in result.stderr
    assert cli("stop", "--pid", "4000", "--yes").exit_code == 0


def test_stop_pid_refuses_another_program(cli: Cli, system: FakeSystem) -> None:
    system.processes.add(FakeProcess(4000, name="explorer.exe"))
    result = cli("stop", "--pid", "4000", "--yes")
    assert result.exit_code == 1
    assert "not llama-server" in result.stderr
    assert system.processes.kills == []


# --- ps -------------------------------------------------------------------------------------


def test_ps_with_nothing(cli: Cli) -> None:
    result = cli("ps")
    assert result.stdout == "No server is running. Start one with `yyama run <profile-or-model>`.\n"


def test_ps_table_and_json(cli: Cli, paths: Paths, ready: Path, system: FakeSystem) -> None:
    cli("run", "smol")
    system.processes.add(FakeProcess(4000, cmdline=("llama-server", "--port", "9000")))
    add_record(paths, "dead", 77, port=8090)
    result = cli("ps")
    assert "Removed the record of 'dead' (PID 77)" in result.stderr
    assert "smol" in result.stdout
    assert "(external)" in result.stdout
    assert " 9000 " in result.stdout
    result = cli("ps", "--json")
    assert '"name": "smol"' in result.stdout
    assert '"status": "ready"' in result.stdout
    assert '"pid": 4000' in result.stdout
    assert '"removed": []' in result.stdout


# --- logs -----------------------------------------------------------------------------------


def test_logs_default_and_lines(cli: Cli, paths: Paths) -> None:
    write_log(paths.log_file("smol"), "".join(f"{n}\n" for n in range(80)))
    assert cli("logs", "smol").stdout.splitlines() == [str(n) for n in range(30, 80)]
    assert cli("logs", "smol", "-n", "2").stdout == "78\n79\n"


def test_logs_without_a_log(cli: Cli) -> None:
    result = cli("logs", "smol")
    assert result.exit_code == 1
    assert "There is no log for 'smol'" in result.stderr


def test_format_uptime() -> None:
    assert format_uptime(5) == "5s"
    assert format_uptime(65) == "1m 5s"
    assert format_uptime(3 * 3600 + 120) == "3h 2m"
    assert format_uptime(2 * 86_400 + 3600) == "2d 1h"
