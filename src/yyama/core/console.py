"""Output for the CLI: text, tables, JSON, errors, and the confirmation of a delete.

Every command prints through these functions, so `NO_COLOR`, `--json`, `--yes` and `--dry-run`
work the same everywhere.

- `echo()` writes plain text to stdout. It does not read Rich markup, so a path with `[...]`
  in it prints as it is.
- `print_table()` writes a table to stdout.
- `print_json()` writes JSON to stdout, for `--json`.
- `warn()` and `print_error()` write to stderr.
- `confirm()` implements the rule for a command that deletes something.
"""

import json
import os
import sys
from collections.abc import Callable, Iterable, Sequence
from typing import TYPE_CHECKING, Annotated

import typer

from yyama.core.errors import YyamaError

if TYPE_CHECKING:
    from rich.console import Console

JsonOption = Annotated[bool, typer.Option("--json", help="Print JSON, for scripts.")]
"""The `--json` option. Every list command takes it."""

YesOption = Annotated[bool, typer.Option("--yes", "-y", help="Do not ask for confirmation.")]
"""The `--yes` option. Every command that deletes something takes it."""

DryRunOption = Annotated[
    bool, typer.Option("--dry-run", help="Show the effect and change nothing.")
]
"""The `--dry-run` option. Every command that deletes something takes it."""

DRY_RUN_DONE = "Dry run: nothing was changed."


def colors_enabled() -> bool:
    """Return False when `NO_COLOR` is set to any value that is not empty (no-color.org)."""
    return os.environ.get("NO_COLOR", "") == ""


def make_console(*, stderr: bool = False) -> "Console":
    """Make a Rich console for stdout or stderr.

    A new console for each use: it writes to the current `sys.stdout` or `sys.stderr` (a test
    runner replaces them) and reads `NO_COLOR` now, not at import.

    Args:
        stderr: True for stderr.
    """
    # Rich is imported where it is used, not at the top: every command imports this module,
    # and most print plain text only. A short start time counts for each command.
    from rich.console import Console

    return Console(stderr=stderr, highlight=False, no_color=not colors_enabled())


def echo(text: str = "") -> None:
    """Write one line of plain text to stdout. Rich markup is not read."""
    typer.echo(text)


def warn(text: str) -> None:
    """Write a warning to stderr. It does not stop the command."""
    typer.echo(f"Warning: {text}", err=True)


def print_error(error: YyamaError) -> None:
    """Write an error for the user to stderr: the message, then the hint on its own line."""
    typer.echo(f"Error: {error.message}", err=True)
    if error.hint:
        typer.echo(error.hint, err=True)


def print_table(
    columns: Sequence[str],
    rows: Iterable[Sequence[str]],
    *,
    title: str | None = None,
) -> None:
    """Write a table to stdout.

    Args:
        columns: The column headings.
        rows: The cells, one sequence per row, as text. Write `n/a` for a value that is not
            available; do not leave the cell empty.
        title: A title above the table.
    """
    from rich.table import Table
    from rich.text import Text

    table = Table(title=title, show_edge=False, header_style="bold")
    for column in columns:
        table.add_column(column)
    for row in rows:
        # Cells are data, not markup: a `[` in a file name must print as it is.
        table.add_row(*(Text(cell) for cell in row))
    make_console().print(table)


def print_json(data: object) -> None:
    """Write data as JSON to stdout, for `--json`.

    Args:
        data: Plain values, lists, dicts, Pydantic models, paths and datetimes. Pydantic
            models use their field names.
    """
    from pydantic_core import to_jsonable_python

    typer.echo(json.dumps(to_jsonable_python(data), indent=2, ensure_ascii=False))


def ask_on_terminal(question: str) -> bool:
    """Ask a yes/no question on the terminal. The default answer is no.

    The question goes to stderr, so that stdout stays clean for a pipe.

    Raises:
        YyamaError: The input is not a terminal. A prompt would then wait forever or read
            unrelated input.
    """
    if not sys.stdin.isatty():
        raise YyamaError(
            "Cannot ask for confirmation: the input is not a terminal.",
            "Use --yes to go on without a question, or --dry-run to see the effect.",
        )
    return typer.confirm(question, default=False, err=True)


def confirm(
    question: str,
    *,
    yes: bool,
    dry_run: bool,
    ask: Callable[[str], bool] | None = None,
) -> bool:
    """Apply the rule for a command that deletes something.

    Show the plan before the call (what will be deleted). Then:

    - `--dry-run`: print `DRY_RUN_DONE` and return False. The caller changes nothing. A dry
      run wins over `--yes`.
    - `--yes`: return True with no question.
    - else ask. Yes returns True; no raises.

    Use it like this::

        for line in describe(plan):
            echo(line)
        if not confirm(f"Delete profile '{name}'?", yes=yes, dry_run=dry_run):
            return
        delete(plan)

    Args:
        question: The question, for example "Delete profile 'fast'?".
        yes: The value of `--yes`.
        dry_run: The value of `--dry-run`.
        ask: Asks the question and returns True for yes. None means `ask_on_terminal`.

    Returns:
        True when the caller must do the change, False for a dry run.

    Raises:
        YyamaError: The user said no, or there is no terminal to ask on.
    """
    if dry_run:
        echo(DRY_RUN_DONE)
        return False
    if yes:
        return True
    # Looked up at call time, so a test can replace `ask_on_terminal`.
    asker = ask if ask is not None else ask_on_terminal
    if not asker(question):
        raise YyamaError("Not confirmed. Nothing was changed.")
    return True
