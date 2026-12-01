"""Commands of this feature. Empty until ROADMAP row 9 (TUI shell) fills it."""

import typer


def register(app: typer.Typer) -> None:
    """Add the commands of this feature: `tui`.

    ROADMAP row 9 (TUI shell) fills it.

    Import `textual` only inside the command function, never at the top of this module:
    `yyama --help` must not load it.

    Args:
        app: The root application of `cli.py`.
    """
