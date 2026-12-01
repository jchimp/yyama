"""The `files` commands: `files`, `files show`, `files rename`, `files rm` (PRD 4.3).

Each command parses, calls the plain functions of this feature, and prints. The logic is in
`records.py`, `scan.py` and `usage.py`, so that the TUI can call it too.
"""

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
from yyama.core.paths import Paths, load_paths
from yyama.files.display import format_size

if TYPE_CHECKING:
    from yyama.core.schemas import ModelFile
    from yyama.files.records import ModelEntry

_NOT_AVAILABLE = "n/a"


def _scan_and_report(paths: Paths) -> None:
    # The feature modules are imported in the functions, not at the top: `cli.py` imports
    # this module for every command, also `--help`, and they load Pydantic and `gguf` (numpy).
    from yyama.files.scan import scan

    # The reference scans before every command that looks up a file, so a file that was
    # copied in by hand is found. Notices go to stderr: stdout stays for data.
    result = scan(paths)
    for model in result.added:
        typer.echo(f"Added '{model.alias}' for the new file {model.file}.", err=True)
    for warning in result.warnings:
        warn(warning)


def _quantization(model: "ModelFile") -> str:
    # The label that the user pulled wins: the header has only a coarse type, and a
    # `UD-Q4_K_XL` file from Hugging Face has the header type Q4_K_M.
    if model.source is not None and model.source.quant is not None:
        return model.source.quant
    return model.quantization or _NOT_AVAILABLE


def _number(value: int | None) -> str:
    return _NOT_AVAILABLE if value is None else str(value)


def _json_row(entry: "ModelEntry") -> dict[str, object]:
    return {**entry.model.model_dump(mode="json"), "status": entry.status, "path": str(entry.path)}


def _list(as_json: bool) -> None:
    from yyama.files.records import list_models

    paths = load_paths()
    _scan_and_report(paths)
    entries = list_models(paths)
    if as_json:
        print_json([_json_row(entry) for entry in entries])
        return
    if not entries:
        echo(f"No GGUF files in {paths.models_dir}.")
        return
    print_table(
        ["Alias", "Status", "Size", "Quant", "Arch", "Context", "Source"],
        [
            [
                entry.model.alias,
                entry.status,
                format_size(entry.model.size_bytes),
                _quantization(entry.model),
                entry.model.architecture or _NOT_AVAILABLE,
                _number(entry.model.context_length),
                entry.model.source.repo if entry.model.source else "local",
            ]
            for entry in entries
        ],
    )


def files(ctx: typer.Context, as_json: JsonOption = False) -> None:
    """List the local GGUF files. Files that were copied in by hand get an alias first."""
    if ctx.invoked_subcommand is None:
        _list(as_json)


def list_(as_json: JsonOption = False) -> None:
    """List the local GGUF files (the same as `yyama files`)."""
    _list(as_json)


def show(alias: Annotated[str, typer.Argument(help="Alias of a file.")]) -> None:
    """Show the details and the stored metadata of one file."""
    from yyama.files.records import get_model, missing_file_error

    paths = load_paths()
    _scan_and_report(paths)
    entry = get_model(paths, alias)
    # A script that runs `show` to check a file must see a failure, not a record with no
    # file. `files` still lists the record, and `files rm` removes it.
    if entry.missing:
        raise missing_file_error(entry)
    model = entry.model
    source = model.source
    fields = [
        ("Alias", model.alias),
        ("File", str(entry.path)),
        ("Kind", "multimodal projector (mmproj)" if model.kind == "mmproj" else "model"),
        ("Projector", model.mmproj or _NOT_AVAILABLE),
        ("Status", entry.status),
        ("Size", f"{format_size(model.size_bytes)} ({model.size_bytes} bytes)"),
        ("Added", model.added_at.isoformat()),
        ("Source", "local file" if source is None else f"{source.repo} ({source.filename})"),
        ("Name", model.display_name or _NOT_AVAILABLE),
        ("Architecture", model.architecture or _NOT_AVAILABLE),
        ("Quantization", _quantization(model)),
        ("Context length", _number(model.context_length)),
        ("Layers", _number(model.block_count)),
    ]
    for label, value in fields:
        echo(f"{f'{label}:':<16}{value}")


def rename(
    alias: Annotated[str, typer.Argument(help="Current alias.")],
    new_alias: Annotated[str, typer.Argument(help="New alias.")],
) -> None:
    """Change the alias of a file. The file on the disk is not renamed."""
    from yyama.files.records import rename_model

    paths = load_paths()
    _scan_and_report(paths)
    result = rename_model(paths, alias, new_alias)
    echo(f"Renamed '{result.old_alias}' to '{result.model.alias}'.")
    # The reference does not change profiles on a rename. A profile that names the old alias
    # now points at nothing, so the user must hear it.
    for user in result.still_named_by.users:
        warn(f"{user.describe()} still names '{result.old_alias}'.")
    if result.still_named_by.in_use:
        warn(
            f"Profiles were not changed. Edit them to use '{result.model.alias}'; a running "
            "server keeps working until it is stopped."
        )


def rm(
    alias: Annotated[str, typer.Argument(help="Alias of a file.")],
    yes: YesOption = False,
    dry_run: DryRunOption = False,
) -> None:
    """Delete a file and its record. For a file that is not found: the record only."""
    from yyama.files.records import plan_removal, remove_model
    from yyama.files.usage import ensure_not_in_use

    paths = load_paths()
    _scan_and_report(paths)
    plan = plan_removal(paths, alias)
    name = plan.model.alias
    # Before the question, and also for a dry run: a dry run must show the refusal.
    usage = ensure_not_in_use(paths, name, "delete")
    for profile in usage.unreadable_profiles:
        warn(f"Profile '{profile}' is not valid and could not be checked for use of '{name}'.")
    if plan.files:
        echo(f"Delete file '{name}':")
        for file in plan.files:
            echo(f"  {file.path}  ({format_size(file.size_bytes)})")
        echo(f"Total: {len(plan.files)} file(s), {format_size(plan.total_bytes)}.")
        question = f"Delete these files and the record '{name}'?"
    else:
        echo(
            f"Remove the record of '{name}'. Its file ({plan.model.file}) is not on the disk, "
            "so no file is deleted."
        )
        question = f"Remove the record '{name}'?"
    if not confirm(question, yes=yes, dry_run=dry_run):
        return
    remove_model(paths, name)
    echo(f"Deleted '{name}'.")


def register(app: typer.Typer) -> None:
    """Add the commands of this feature: `files`, `files show`, `files rename`, `files rm`.

    Args:
        app: The root application of `cli.py`.
    """
    group = typer.Typer(
        help="List and manage the local GGUF files: models and projectors (mmproj).",
        invoke_without_command=True,
    )
    group.callback()(files)
    group.command("list")(list_)
    group.command("show")(show)
    group.command("rename")(rename)
    group.command("rm")(rm)
    app.add_typer(group, name="files")
