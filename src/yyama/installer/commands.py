"""The `llama` commands: `install`, `list`, `use`, `rm` (PRD 4.1).

Each command parses, calls a plain function of `install.py`, and prints.
"""

import sys
from collections.abc import Callable
from typing import TYPE_CHECKING, Annotated

import typer

from yyama.core.console import (
    DryRunOption,
    JsonOption,
    YesOption,
    confirm,
    echo,
    print_json,
    print_table,
    warn,
)
from yyama.core.constants import BACKENDS, Backend
from yyama.core.errors import YyamaError
from yyama.core.paths import load_paths

if TYPE_CHECKING:
    import httpx

    from yyama.installer.install import InstallList, Phase, ProgressFn

_BACKEND_LIST = ", ".join(BACKENDS)


def _open_client() -> "httpx.Client":
    # One place to make the client, so that a test can give one with a fake transport.
    # The feature and `httpx` are imported in the functions, not at the top: `cli.py` imports
    # this module for every command, also `--help`.
    from yyama.core.http import create_client

    return create_client()


def _check_backend(text: str) -> Backend:
    for backend in BACKENDS:
        if backend == text:
            return backend
    raise YyamaError(f"'{text}' is not a backend.", f"Use one of: {_BACKEND_LIST}.")


def _megabytes(size: int) -> str:
    return f"{size / (1024 * 1024):.1f}"


def _make_reporters(*, interactive: bool) -> tuple["ProgressFn", Callable[[str], None]]:
    """Make the progress printer and the log printer of one install. Both write to stderr.

    They share state: in a terminal the progress line is redrawn in place and has no line end,
    so a log line must end it first, or the two run together.

    Only the download is printed as a percent. An install can have two archives (CUDA on
    Windows). It extracts the first before it downloads the second, and the `extracting` reports
    use the same total as the downloads. Printed as "Extracted: 47%" they would stand between two
    "Downloading" lines and read like an error. The log lines ("Extracting 1 of 2: ...") say
    which step runs.

    Args:
        interactive: True when stderr is a terminal: the progress line is redrawn in place.
    """
    last_step = -1
    line_open = False

    def show(phase: "Phase", done: int, total: int) -> None:
        nonlocal last_step, line_open
        if phase != "downloading" or total == 0:
            return
        percent = min(100, done * 100 // total)
        line = f"Downloading: {percent}% ({_megabytes(done)} of {_megabytes(total)} MB)"
        if interactive:
            # One redraw per percent. A redraw per chunk makes the terminal flicker.
            if percent != last_step:
                last_step = percent
                line_open = percent != 100
                end = "\n" if percent == 100 else ""
                typer.echo(f"\r{line}{end}", err=True, nl=False)
            return
        # In a log file a redrawn line is noise, so print a line every 10 percent.
        step = percent // 10
        if step != last_step:
            last_step = step
            typer.echo(line, err=True)

    def log(line: str) -> None:
        nonlocal line_open
        if line_open:
            typer.echo(err=True)
            line_open = False
        if line.startswith("Warning: "):
            warn(line.removeprefix("Warning: "))
        else:
            typer.echo(line, err=True)

    return show, log


def install(
    tag: Annotated[
        str | None,
        typer.Argument(help="llama.cpp release tag, for example b6123. Default: the latest."),
    ] = None,
    backend: Annotated[
        str | None,
        typer.Option("--backend", help=f"Backend to install ({_BACKEND_LIST}). Default: detected."),
    ] = None,
    force: Annotated[
        bool, typer.Option("--force", help="Replace the install when it exists.")
    ] = False,
) -> None:
    """Download a prebuilt llama.cpp release and record it."""
    from yyama.installer.install import install_llama

    chosen = None if backend is None else _check_backend(backend)
    paths = load_paths()
    on_progress, log = _make_reporters(interactive=sys.stderr.isatty())
    with _open_client() as client:
        result = install_llama(
            client,
            paths,
            tag=tag,
            backend=chosen,
            force=force,
            on_progress=on_progress,
            log=log,
        )
    if result.status == "exists":
        echo(
            f"{result.install.id} is already installed. Nothing was changed. "
            "Use --force to download it again."
        )
        return
    echo(f"Installed {result.install.id}.")
    if result.became_default:
        echo(f"{result.install.id} is now the default install.")


def _show_list(listing: "InstallList", as_json: bool) -> None:
    if as_json:
        print_json(
            [
                {**item.model_dump(mode="json"), "is_default": item.id == listing.default_install}
                for item in listing.installs
            ]
        )
        return
    if not listing.installs:
        echo("No llama.cpp version is installed. Run `yyama llama install`.")
        return
    print_table(
        ["Default", "ID", "Backend", "Installed"],
        [
            [
                "*" if item.id == listing.default_install else "",
                item.id,
                item.backend,
                item.installed_at.strftime("%Y-%m-%d %H:%M"),
            ]
            for item in listing.installs
        ],
    )
    if listing.default_install is None:
        echo("No default install is set. Use `yyama llama use <id>`.")


def list_command(as_json: JsonOption = False) -> None:
    """Show the installed llama.cpp versions. The default is marked with `*`."""
    from yyama.installer.install import list_installs

    _show_list(list_installs(load_paths()), as_json)


def use(
    install_id: Annotated[str, typer.Argument(help="Install id, as `llama list` shows it.")],
) -> None:
    """Set the default llama.cpp install."""
    from yyama.installer.install import set_default_install

    installed = set_default_install(load_paths(), install_id)
    echo(f"{installed.id} is now the default install.")


def rm(
    install_id: Annotated[str, typer.Argument(help="Install id, as `llama list` shows it.")],
    yes: YesOption = False,
    dry_run: DryRunOption = False,
) -> None:
    """Remove an installed llama.cpp version. It is refused while a server uses it."""
    from yyama.installer.install import remove_install

    paths = load_paths()
    # The dry run is also the plan that the question shows. It raises when a server uses the
    # install, so the question is never asked for an install that cannot go.
    plan = remove_install(paths, install_id, dry_run=True)
    folder = str(plan.dir) if plan.dir_exists else f"{plan.dir} (already absent)"
    echo(f"Will remove the folder {folder}.")
    echo(f"Will remove the record of {install_id}.")
    if plan.was_default:
        echo(f"Will clear the default install, because {install_id} is the default.")
    if not confirm(f"Remove {install_id} and its folder?", yes=yes, dry_run=dry_run):
        return
    remove_install(paths, install_id)
    echo(f"Removed {install_id}.")
    if plan.was_default:
        echo(
            f"{install_id} was the default install. No default is set now. "
            "Use `yyama llama use <id>` to set one."
        )


def register(app: typer.Typer) -> None:
    """Add the `llama` group: `install`, `list`, `use` and `rm`.

    `yyama llama` alone lists the installs.

    Args:
        app: The root application of `cli.py`.
    """
    group = typer.Typer(help="Install and manage llama.cpp versions.", no_args_is_help=False)

    @group.callback(invoke_without_command=True)
    def _default(ctx: typer.Context, as_json: JsonOption = False) -> None:
        """Install and manage llama.cpp versions. With no command, list the installs."""
        if ctx.invoked_subcommand is None:
            from yyama.installer.install import list_installs

            _show_list(list_installs(load_paths()), as_json)

    group.command("install")(install)
    group.command("list")(list_command)
    group.command("use")(use)
    group.command("rm")(rm)
    app.add_typer(group, name="llama")
