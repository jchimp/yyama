"""The `config` commands: `config get`, `config set`, `config unset` (PRD 4.7)."""

from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer

from yyama.config.keys import SETTING_KEYS, FolderKey
from yyama.core.console import (
    DryRunOption,
    JsonOption,
    YesOption,
    confirm,
    echo,
    make_console,
    print_json,
    warn,
)
from yyama.core.errors import YyamaError
from yyama.core.paths import resolve_home

if TYPE_CHECKING:
    from yyama.config.move import MovePlan, MoveResult
    from yyama.config.settings import Setting, SettingChange

MoveOption = Annotated[
    bool,
    typer.Option(
        "--move",
        help="For installs_dir and models_dir: move the files of the records to the new "
        "folder. Files that are there already with the same size are not copied. Use "
        "--dry-run to see the effect, and --yes to skip the question.",
    ),
]

_KEY_LIST = ", ".join(SETTING_KEYS)
_NOT_SET = "(not set)"
_RECORD_KIND = {"installs_dir": "install", "models_dir": "GGUF file"}


def _report(change: "SettingChange", *, moved: bool = False) -> None:
    setting = change.setting
    suffix = " (default)" if setting.is_default else ""
    echo(f"{setting.key} is now {setting.value or _NOT_SET}{suffix}.")
    if setting.key in _RECORD_KIND:
        if not moved:
            echo("No files were moved.")
        if change.missing > 0:
            warn(
                f"{change.missing} of {change.total} {_RECORD_KIND[setting.key]} records point "
                f"to a file or folder that is not in {setting.value}. Copy the files there with "
                "the same subfolders, or set the folder back."
            )


def _json_row(setting: "Setting") -> dict[str, object]:
    return {"key": setting.key, "value": setting.value, "is_default": setting.is_default}


def _folder_key(key: str) -> FolderKey:
    from yyama.config.settings import check_key, is_folder_key

    checked = check_key(key)
    if not is_folder_key(checked):
        raise YyamaError(
            f"--move is not for '{checked}'.", "Use it with installs_dir or models_dir."
        )
    return checked


def _refuse_without_move(yes: bool, dry_run: bool) -> None:
    if yes or dry_run:
        raise YyamaError(
            "--yes and --dry-run are only for a move.", "Add --move, or remove the option."
        )


def _run_move(home: Path, plan: "MovePlan") -> "MoveResult":
    """Move the files, with a progress bar on a terminal. Ctrl+C cancels."""
    from rich.progress import (
        BarColumn,
        DownloadColumn,
        Progress,
        TextColumn,
        TimeRemainingColumn,
        TransferSpeedColumn,
    )

    from yyama.config.move import MoveCancelledError, MoveProgress, execute_move

    console = make_console(stderr=True)
    # A rename takes no time, and a log file gets the result lines only.
    if plan.same_drive or not console.is_terminal:
        try:
            return execute_move(home, plan)
        except KeyboardInterrupt:
            raise MoveCancelledError from None
    progress = Progress(
        TextColumn("{task.description}"),
        BarColumn(),
        DownloadColumn(),
        TransferSpeedColumn(),
        TimeRemainingColumn(),
        console=console,
    )
    task = progress.add_task("", total=plan.bytes_to_move)

    def show(report: MoveProgress) -> None:
        progress.update(
            task,
            description=f"[{report.file_index}/{report.file_count}] {report.file}",
            completed=report.done_bytes,
        )

    with progress:
        try:
            return execute_move(home, plan, on_progress=show)
        except KeyboardInterrupt:
            # `execute_move` has removed the file that was in work.
            raise MoveCancelledError from None


def _move(key: str, value: str | None, yes: bool, dry_run: bool) -> None:
    """Move the files of the records to a new folder, then set the folder."""
    from yyama.config.move import check_move, describe_plan, plan_move
    from yyama.files.display import format_size

    home = resolve_home()
    plan = plan_move(home, _folder_key(key), value, Path.cwd(), create=not dry_run)
    for line in describe_plan(plan):
        echo(line)
    # Before the question: a move that will be refused must not ask first.
    check_move(plan)
    if not confirm("Move the files?", yes=yes, dry_run=dry_run):
        return
    result = _run_move(home, plan)
    _report(result.change, moved=True)
    echo(f"{result.moved} files moved ({format_size(result.moved_bytes)}).")
    if result.not_deleted:
        warn(
            f"{len(result.not_deleted)} original files could not be deleted. The move is "
            f"complete; delete them yourself: {', '.join(str(p) for p in result.not_deleted)}"
        )


def get(
    key: Annotated[str | None, typer.Argument(help=f"One of: {_KEY_LIST}.")] = None,
    as_json: JsonOption = False,
) -> None:
    """Show the settings, or the value of one setting."""
    # The feature is imported in each command, not at the top: `cli.py` imports this module
    # for every command, also `--help`, and the stores load Pydantic.
    from yyama.config.settings import check_key, read_setting, read_settings

    home = resolve_home()
    if key is not None:
        setting = read_setting(home, check_key(key))
        if as_json:
            print_json(_json_row(setting))
        else:
            # The value only, so that a script can use the output (for example as a path).
            echo(setting.value or "")
        return
    settings = read_settings(home)
    if as_json:
        print_json([_json_row(setting) for setting in settings])
        return
    width = max(len(setting.key) for setting in settings)
    for setting in settings:
        marker = "  (default)" if setting.is_default and setting.value is not None else ""
        echo(f"{setting.key.ljust(width)}  {setting.value or _NOT_SET}{marker}")


def set_(
    key: Annotated[str, typer.Argument(help=f"One of: {_KEY_LIST}.")],
    value: Annotated[
        str,
        typer.Argument(
            help="A folder (for example D:\\Models), a theme (dark or light), a Dashboard "
            "layout (classic, log or charts), an install id, "
            "a profile name, or a port."
        ),
    ],
    move: MoveOption = False,
    yes: YesOption = False,
    dry_run: DryRunOption = False,
) -> None:
    """Set a setting. A folder is created when it does not exist.

    No files are moved, unless --move is given for installs_dir or models_dir.
    """
    from yyama.config.settings import check_key, set_setting

    if move:
        _move(key, value, yes, dry_run)
        return
    _refuse_without_move(yes, dry_run)
    _report(set_setting(resolve_home(), check_key(key), value, Path.cwd()))


def unset(
    key: Annotated[str, typer.Argument(help=f"One of: {_KEY_LIST}.")],
    move: MoveOption = False,
    yes: YesOption = False,
    dry_run: DryRunOption = False,
) -> None:
    """Remove a setting, so that its default applies.

    With --move, for installs_dir or models_dir: move the files to the default folder.
    """
    from yyama.config.settings import check_key, unset_setting

    if move:
        _move(key, None, yes, dry_run)
        return
    _refuse_without_move(yes, dry_run)
    _report(unset_setting(resolve_home(), check_key(key)))


def register(app: typer.Typer) -> None:
    """Add the `config` command group to the application.

    Args:
        app: The root application of `cli.py`.
    """
    group = typer.Typer(
        help=f"Show and change settings: {_KEY_LIST}.",
        no_args_is_help=True,
    )
    group.command("get")(get)
    group.command("set")(set_)
    group.command("unset")(unset)
    app.add_typer(group, name="config")
