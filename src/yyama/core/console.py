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


def _no_terminal() -> YyamaError:
    """Return the error for a confirmation that has no terminal to ask on."""
    return YyamaError(
        "Cannot ask for confirmation: the input is not a terminal.",
        "Use --yes to go on without a question, or --dry-run to see the effect.",
    )


def _stdin_is_terminal() -> bool:
    """Return True when stdin is a real terminal that a person can type on.

    `isatty()` alone is not enough on Windows: it returns True for the NUL device
    (`< NUL`), because NUL is a character device. A console handle answers
    `GetConsoleMode`; NUL, a pipe and a file do not. `ctypes` is in the standard library,
    so this adds no dependency. A closed stdin (`None`, or a closed file) is not a terminal.
    """
    stdin = sys.stdin
    try:
        if stdin is None or not stdin.isatty():
            return False
    except ValueError:  # A closed file.
        return False
    if sys.platform != "win32":
        return True
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetStdHandle.restype = wintypes.HANDLE
    kernel32.GetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.LPDWORD]
    mode = wintypes.DWORD()
    handle = kernel32.GetStdHandle(-10)  # STD_INPUT_HANDLE
    return bool(kernel32.GetConsoleMode(handle, ctypes.byref(mode)))


def ask_on_terminal(question: str) -> bool:
    """Ask a yes/no question on the terminal. The default answer is no.

    The question goes to stderr, so that stdout stays clean for a pipe.

    Raises:
        YyamaError: The input is not a terminal, or it ends before an answer. A prompt would
            then wait forever or read unrelated input.
    """
    if not _stdin_is_terminal():
        raise _no_terminal()
    # Not `typer.confirm`: it turns end-of-file and Ctrl+C into the same `Abort`, and the
    # two need different messages. Our own loop sees end-of-file as an empty read, and lets
    # Ctrl+C go up as `KeyboardInterrupt`. The end-of-file check is also a second guard for
    # a stdin that passes `_stdin_is_terminal` but has no data.
    while True:
        typer.echo(f"{question} [y/N]: ", err=True, nl=False)
        try:
            line = sys.stdin.readline()
        except (OSError, ValueError) as error:
            raise _no_terminal() from error
        if line == "":
            typer.echo(err=True)
            raise _no_terminal()
        answer = line.strip().lower()
        if answer in ("y", "yes"):
            return True
        if answer in ("", "n", "no"):
            return False
        typer.echo("Error: invalid input", err=True)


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
