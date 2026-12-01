"""The commands `search`, `repo` and `pull` (PRD 4.2).

Each command parses, calls the plain functions of this feature, and prints. The logic is in
`browse.py` and `pull.py`, so that the TUI can call it too.
"""

import threading
from collections.abc import Callable, Generator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Annotated

import typer

from yyama.core.console import JsonOption, echo, make_console, print_json, print_table, warn
from yyama.core.paths import load_paths
from yyama.files.display import format_size
from yyama.hf.browse import list_repo_entries, search_repos
from yyama.hf.files import RepoEntry
from yyama.hf.model import DEFAULT_SEARCH_LIMIT, HubClient, PullCancelledError

if TYPE_CHECKING:
    from yyama.hf.pull import ProgressFn, PullProgress, PullResult

_NOT_AVAILABLE = "n/a"
_CANCEL_WAIT_SECONDS = 15.0


def make_client() -> HubClient:
    """Make the real client, with `HF_TOKEN` from the environment. A test replaces it."""
    # Imported here: `huggingface_hub` takes 0.2 s to load, and every `yyama` command, also
    # `--help`, imports this module.
    from yyama.hf.client import HfHubClient, read_token

    return HfHubClient(read_token())


def _entry_row(entry: RepoEntry) -> dict[str, object]:
    return {
        "file": entry.file,
        "quant": entry.quant,
        "size_bytes": entry.size_bytes,
        "part_count": entry.part_count,
        "parts": [{"path": part.path, "size_bytes": part.size_bytes} for part in entry.parts],
        "mmproj": entry.mmproj,
    }


def search(
    query: Annotated[str, typer.Argument(help="Search text, for example 'qwen3 4b'.")],
    limit: Annotated[
        int, typer.Option("--limit", "-n", help="Number of results (1 to 100).")
    ] = DEFAULT_SEARCH_LIMIT,
    as_json: JsonOption = False,
) -> None:
    """Search Hugging Face for GGUF model repositories."""
    hits = search_repos(make_client(), query, limit)
    if as_json:
        print_json(
            [
                {
                    "repo": hit.repo,
                    "downloads": hit.downloads,
                    "likes": hit.likes,
                    "last_modified": hit.last_modified.isoformat() if hit.last_modified else None,
                    "gated": hit.gated,
                }
                for hit in hits
            ]
        )
        return
    if not hits:
        echo(f"No GGUF repository on Hugging Face matches '{query}'.")
        return
    print_table(
        ["Repo", "Downloads", "Likes", "Modified"],
        [
            [
                hit.repo,
                str(hit.downloads),
                str(hit.likes),
                # The date is enough to see if a repository is current.
                hit.last_modified.date().isoformat() if hit.last_modified else _NOT_AVAILABLE,
            ]
            for hit in hits
        ],
    )
    typer.echo("Use `yyama repo <repo>` to see the files and quantizations of one.", err=True)


def repo(
    name: Annotated[str, typer.Argument(metavar="REPO", help="Repository: user/repo.")],
    as_json: JsonOption = False,
) -> None:
    """List the GGUF files of a Hugging Face repository."""
    repo_name, entries = list_repo_entries(make_client(), name)
    if as_json:
        print_json([_entry_row(entry) for entry in entries])
        return
    if not entries:
        echo(f"{repo_name} has no GGUF file.")
        return
    rows: list[list[str]] = []
    for entry in entries:
        notes: list[str] = []
        if entry.mmproj:
            notes.append("projector, pulled with a model")
        if entry.part_count > 1:
            notes.append(
                f"{entry.part_count} parts"
                if entry.complete
                else f"{len(entry.parts)} of {entry.part_count} parts, not complete"
            )
        rows.append(
            [
                "-" if entry.mmproj else (entry.quant or _NOT_AVAILABLE),
                format_size(entry.size_bytes),
                f"{entry.file}  ({'; '.join(notes)})" if notes else entry.file,
            ]
        )
    print_table(["Quant", "Size", "File"], rows)
    typer.echo(
        f"To download one: yyama pull {repo_name}:<QUANT>, or "
        f"yyama pull {repo_name} --file <FILE>.",
        err=True,
    )


@contextmanager
def _progress_display() -> Generator["ProgressFn"]:
    """Show the progress of a pull on stderr: a Rich bar on a terminal, lines in a log."""
    # Imported here, as `pull_model` in `pull`: `cli.py` imports this module for every
    # command, also `--help`, and only a pull shows a bar or stores a file.
    from rich.progress import (
        BarColumn,
        DownloadColumn,
        Progress,
        TaskID,
        TextColumn,
        TimeRemainingColumn,
        TransferSpeedColumn,
    )

    console = make_console(stderr=True)
    if not console.is_terminal:
        yield _line_printer()
        return
    progress = Progress(
        TextColumn("{task.description}"),
        BarColumn(),
        DownloadColumn(),
        TransferSpeedColumn(),
        TimeRemainingColumn(),
        console=console,
    )
    tasks: dict[int, TaskID] = {}

    def update(report: "PullProgress") -> None:
        task = tasks.get(report.file_index)
        if task is None:
            count = f" [{report.file_index}/{report.file_count}]" if report.file_count > 1 else ""
            # The bytes of an earlier run are in `completed` from the start, so the speed
            # shows only what this run receives.
            tasks[report.file_index] = progress.add_task(
                f"{report.file}{count}", total=report.total_bytes, completed=report.done_bytes
            )
            return
        progress.update(task, completed=report.done_bytes, total=report.total_bytes)

    with progress:
        yield update


def _line_printer() -> "ProgressFn":
    """Make a progress function that prints a line for each 10 percent, for a log file."""
    last_step: dict[int, int] = {}

    def print_line(report: "PullProgress") -> None:
        percent = 100 if report.total_bytes == 0 else report.done_bytes * 100 // report.total_bytes
        step = percent // 10
        if last_step.get(report.file_index) == step:
            return
        last_step[report.file_index] = step
        count = f" [{report.file_index}/{report.file_count}]" if report.file_count > 1 else ""
        typer.echo(
            f"Downloading {report.file}{count}: {percent}% "
            f"({format_size(report.done_bytes)} of {format_size(report.total_bytes)})",
            err=True,
        )

    return print_line


def _run_until_interrupted(work: Callable[[threading.Event], "PullResult"]) -> "PullResult":
    """Run `work` in a thread, and set its cancel event on Ctrl+C.

    The pull runs in a thread so that Ctrl+C is seen at once, also while the network is slow.
    The first Ctrl+C asks the download to stop and waits for it. The partial file stays.
    """
    cancel = threading.Event()
    outcome: list[PullResult | BaseException] = []

    def target() -> None:
        try:
            outcome.append(work(cancel))
        except BaseException as error:  # re-raised in the main thread
            outcome.append(error)

    thread = threading.Thread(target=target, name="yyama-pull", daemon=True)
    thread.start()
    try:
        while thread.is_alive():
            thread.join(0.1)
    except KeyboardInterrupt:
        cancel.set()
        typer.echo("Cancelling. The partial download is kept.", err=True)
        thread.join(_CANCEL_WAIT_SECONDS)
        if not outcome:
            raise PullCancelledError from None
    result = outcome[0]
    if isinstance(result, BaseException):
        raise result
    return result


def pull(
    model: Annotated[
        str,
        typer.Argument(
            metavar="MODEL", help="user/repo or user/repo:QUANT, for example user/some-GGUF:Q4_K_M."
        ),
    ],
    alias: Annotated[
        str | None, typer.Option("--alias", help="Local alias (default: from the file name).")
    ] = None,
    file: Annotated[
        str | None,
        typer.Option("--file", help="Exact file name in the repository, in place of :QUANT."),
    ] = None,
    mmproj: Annotated[
        str | None,
        typer.Option(
            "--mmproj",
            help="Projector to pull with the model (default: F16, then BF16, then F32).",
        ),
    ] = None,
    no_mmproj: Annotated[
        bool, typer.Option("--no-mmproj", help="Do not pull a projector with the model.")
    ] = False,
) -> None:
    """Download a model from Hugging Face and add it to the local files."""
    from yyama.hf.pull import pull_model

    client = make_client()
    paths = load_paths()
    with _progress_display() as show:
        result = _run_until_interrupted(
            lambda cancel: pull_model(
                client,
                paths,
                model,
                alias=alias,
                file=file,
                mmproj=mmproj,
                no_mmproj=no_mmproj,
                on_progress=show,
                cancel=cancel,
            )
        )
    for warning in result.warnings:
        warn(warning)
    if result.resumed_bytes > 0:
        typer.echo(
            f"Continued a partial download at {format_size(result.resumed_bytes)}.", err=True
        )
    alias_text = result.model.alias
    if result.status == "exists":
        echo(
            f"'{alias_text}' is present and complete ({result.file_path}). Nothing was downloaded."
        )
    else:
        echo(
            f"Pulled '{alias_text}' ({format_size(result.model.size_bytes)}) to {result.file_path}."
        )
    if result.projector is not None:
        echo(
            f"Projector: '{result.projector.alias}' ({result.projector.file}). A new profile of "
            f"'{alias_text}' uses it (llama-server --mmproj)."
        )


def register(app: typer.Typer) -> None:
    """Add the commands of this feature: `search`, `repo`, `pull`.

    Args:
        app: The root application of `cli.py`.
    """
    app.command("search")(search)
    app.command("repo")(repo)
    app.command("pull")(pull)
