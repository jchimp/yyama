from collections.abc import Callable

import pytest

from tests.support import CliResult
from yyama.tui import app as app_module
from yyama.tui import commands

type Cli = Callable[..., CliResult]


def test_tui_help_lists_the_ascii_option(cli: Cli) -> None:
    result = cli("tui", "--help")
    assert result.exit_code == 0
    assert "--ascii" in result.stdout


def test_tui_refuses_to_start_without_a_terminal(cli: Cli) -> None:
    result = cli("tui")
    assert result.exit_code == 1
    assert "The TUI needs a terminal" in result.stderr


@pytest.mark.parametrize(("args", "ascii_mode"), [((), False), (("--ascii",), True)])
def test_tui_runs_the_app(
    cli: Cli, monkeypatch: pytest.MonkeyPatch, args: tuple[str, ...], ascii_mode: bool
) -> None:
    runs: list[bool] = []
    monkeypatch.setattr(commands, "missing_terminals", list)
    monkeypatch.setattr(app_module, "run_app", lambda *, ascii_mode: runs.append(ascii_mode))
    result = cli("tui", *args)
    assert result.exit_code == 0, result.stderr
    assert runs == [ascii_mode]
