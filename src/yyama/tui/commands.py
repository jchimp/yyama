"""The `tui` command (PRD 5)."""

import sys
from typing import Annotated

import typer

from yyama.core.errors import YyamaError


def missing_terminals() -> list[str]:
    """Return the names of the standard streams that are not a terminal (`stdin`, `stdout`)."""
    streams = (("stdin", sys.stdin), ("stdout", sys.stdout))
    return [name for name, stream in streams if not stream.isatty()]


def tui(
    ascii_mode: Annotated[
        bool,
        typer.Option(
            "--ascii", help="Draw with ASCII characters only, for a font with no box characters."
        ),
    ] = False,
) -> None:
    """Open the TUI: Dashboard, Hugging Face, Files, Profiles, llama.cpp and Settings tabs.

    Quit with q. The servers go on running.
    """
    missing = missing_terminals()
    if missing:
        # Checked before Textual starts: without a terminal it fails with a long traceback.
        verb = "is" if len(missing) == 1 else "are"
        raise YyamaError(
            f"The TUI needs a terminal, but {' and '.join(missing)} {verb} not a terminal.",
            "Run `yyama tui` in a terminal window. In a script, use the other commands.",
        )
    # Imported here and not at the top: `yyama --help` must not load Textual.
    from yyama.tui.app import run_app

    run_app(ascii_mode=ascii_mode)


def register(app: typer.Typer) -> None:
    """Add the commands of this feature: `tui`.

    Args:
        app: The root application of `cli.py`.
    """
    app.command("tui")(tui)
