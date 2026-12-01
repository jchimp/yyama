import subprocess
import sys
from collections.abc import Callable

import typer

from tests.support import CliResult, loaded_after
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


# Libraries that a command loads only when it needs them. Each one costs 20 to 100 ms at the
# start of every command (numpy through `gguf` even more), so `cli.py` and the `commands.py`
# modules import them inside the command functions. The tests run a new interpreter: in this
# one, other tests have loaded them all already. They check imports, not times: a time limit
# fails at random on a busy machine.
_LAZY = (
    "numpy",
    "gguf",
    "httpx",
    "huggingface_hub",
    "psutil",
    "pynvml",
    "textual",
    "textual_plotext",
    "pydantic",
    "rich",
    "filelock",
    "importlib.metadata",
    "yyama.installer.extract",
)


def _run_command(*args: str) -> str:
    return (
        "from typer.testing import CliRunner\n"
        "from yyama.cli import app\n"
        f"result = CliRunner().invoke(app, {list(args)!r})\n"
        "assert result.exit_code == 0, result.output\n"
    )


def test_the_import_of_the_cli_loads_no_heavy_library() -> None:
    assert loaded_after("import yyama.cli", _LAZY) == []


def test_version_loads_only_the_metadata() -> None:
    assert loaded_after(_run_command("--version"), _LAZY) == ["importlib.metadata"]


def test_help_loads_no_feature_library() -> None:
    # Typer draws the help with Rich; everything else stays out.
    assert loaded_after(_run_command("--help"), _LAZY) == ["rich"]


def test_ps_loads_no_gguf_hub_tui_or_archive_code() -> None:
    # With no server recorded (a new data folder), `ps` makes no HTTP client either.
    unwanted = (
        "numpy",
        "gguf",
        "huggingface_hub",
        "textual",
        "yyama.installer.extract",
        "httpx",
    )
    assert loaded_after(_run_command("ps"), unwanted) == []


def test_list_loads_no_http_client_and_no_gguf() -> None:
    unwanted = ("httpx", "numpy", "gguf", "huggingface_hub", "textual")
    assert loaded_after(_run_command("list"), unwanted) == []
