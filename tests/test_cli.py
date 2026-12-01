import subprocess
import sys
from collections.abc import Callable

import typer

from tests.support import CliResult
from yyama import __version__
from yyama.cli import app
from yyama.core.errors import YyamaError

type Cli = Callable[..., CliResult]


def test_help_lists_the_config_commands(cli: Cli) -> None:
    result = cli("--help")
    assert result.exit_code == 0
    assert "config" in result.stdout


def test_version(cli: Cli) -> None:
    result = cli("--version")
    assert result.exit_code == 0
    assert result.stdout == f"yyama {__version__}\n"


def test_a_user_error_goes_to_stderr_with_exit_code_1(cli: Cli) -> None:
    probe = typer.Typer()

    @probe.command("fail")
    def fail() -> None:  # pyright: ignore[reportUnusedFunction]
        raise YyamaError("No model 'x'.", "Use `yyama pull` first.")

    app.add_typer(probe, name="probe")
    try:
        result = cli("probe", "fail")
    finally:
        app.registered_groups.pop()
    assert result.exit_code == 1
    assert result.stdout == ""
    assert result.stderr == "Error: No model 'x'.\nUse `yyama pull` first.\n"


def test_help_does_not_load_textual() -> None:
    # A new interpreter: in this one, another test may have loaded textual already.
    code = (
        "import sys\n"
        "from typer.testing import CliRunner\n"
        "from yyama.cli import app\n"
        "result = CliRunner().invoke(app, ['--help'])\n"
        "assert result.exit_code == 0, result.output\n"
        "loaded = sorted(name for name in sys.modules if name.split('.')[0] == 'textual')\n"
        "print(loaded)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60, check=False
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "[]"
