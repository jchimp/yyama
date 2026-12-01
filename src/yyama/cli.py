"""The `yyama` command: a Typer application that collects the commands of every feature.

A feature adds its commands in `<feature>/commands.py`, in `register(app)`. Do not add
commands here.

Nothing here may import `textual`, directly or through a feature: `yyama --help` must stay
fast and must work without a terminal UI. For the same reason a `commands.py` imports its
feature modules and the heavy libraries (Pydantic, `httpx`, `gguf`, `psutil`, Rich) inside the
command functions: every command imports all `commands.py` modules, to build the command tree.
"""

from typing import Annotated

import typer

# Typer ships its own copy of click; its Context is the type in the method that _Group overrides.
from typer import _click as click
from typer.core import TyperGroup

from yyama.config import commands as config_commands
from yyama.core.console import echo, print_error
from yyama.core.errors import YyamaError
from yyama.files import commands as files_commands
from yyama.hf import commands as hf_commands
from yyama.installer import commands as installer_commands
from yyama.metrics import commands as metrics_commands
from yyama.profiles import commands as profiles_commands
from yyama.server import commands as server_commands
from yyama.tui import commands as tui_commands


class _Group(TyperGroup):
    """The root command group. It turns a `YyamaError` into a message and an exit code."""

    def invoke(self, ctx: click.Context) -> object:
        try:
            return super().invoke(ctx)
        except YyamaError as error:
            print_error(error)
            raise typer.Exit(code=1) from error


app = typer.Typer(
    name="yyama",
    cls=_Group,
    help="Manage llama.cpp: installs, GGUF files, profiles and llama-server processes.",
    no_args_is_help=True,
    # Local variables in a traceback can hold a token (HF_TOKEN, GITHUB_TOKEN).
    pretty_exceptions_show_locals=False,
)


def _print_version(value: bool) -> None:
    if value:
        # Read here, not at the top: the version loads `importlib.metadata`.
        from yyama import __version__

        echo(f"yyama {__version__}")
        raise typer.Exit


@app.callback()
def _root(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            help="Print the version and exit.",
            callback=_print_version,
            is_eager=True,
        ),
    ] = False,
) -> None:
    """Manage llama.cpp: installs, GGUF files, profiles and llama-server processes."""


for _feature in (
    installer_commands,
    hf_commands,
    files_commands,
    profiles_commands,
    server_commands,
    metrics_commands,
    config_commands,
    tui_commands,
):
    _feature.register(app)


def main() -> None:
    """Run the `yyama` command. The entry point of the `yyama` script."""
    app()
