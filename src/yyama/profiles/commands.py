"""The profile commands: `list` and `profile list|show|create|edit|rename|rm|default` (PRD 4.4).

A command function parses, calls a function of `rules.py` and prints.
"""

import re
from typing import TYPE_CHECKING, Annotated

import typer

# Typer ships its own copy of click; its Context is the type that `parse_args` takes.
from typer import _click as click
from typer.core import TyperCommand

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
from yyama.core.constants import DEFAULT_HOST
from yyama.core.errors import YyamaError
from yyama.core.flags import FLAGS, FlagValue, flag_name, parse_flag_assignment
from yyama.core.paths import Paths, load_paths

if TYPE_CHECKING:
    from yyama.core.schemas import Profile
    from yyama.profiles.rules import Keep

_FLAG_NAMES = ", ".join(spec.name for spec in FLAGS)
_DOUBLE_DASH = "yyama.profiles.double_dash"
_DEFAULT_TEXT = "(llama-server default)"


class _DoubleDashCommand(TyperCommand):
    """A command that remembers whether the user typed `--`.

    Click removes the `--` and gives only the words after it, so `edit p --` (clear the extra
    arguments) and `edit p` (keep them) would look the same. The raw argument list still has
    it when `parse_args` starts.
    """

    def parse_args(self, ctx: click.Context, args: list[str]) -> list[str]:
        ctx.meta[_DOUBLE_DASH] = "--" in args
        return super().parse_args(ctx, args)


def _extra_args(ctx: click.Context, words: list[str] | None) -> list[str] | None:
    """Return the words after `--`, or None when the user typed no `--`.

    Raises:
        YyamaError: Words follow the name with no `--` before them. Such a word is most often
            a typing error, and must not go to `llama-server` silently.
    """
    given = words or []
    if ctx.meta.get(_DOUBLE_DASH) is True:
        return given
    if given:
        raise YyamaError(
            f"Unexpected argument '{given[0]}'.",
            "Put arguments for llama-server after '--', for example: "
            "yyama profile create fast --model m -- --jinja",
        )
    return None


def _quote(arg: str) -> str:
    """Quote for display only. The real start passes the list to the spawn function."""
    return arg if re.fullmatch(r"[A-Za-z0-9_\-./:=<>,@+\\]+", arg) else f'"{arg}"'


def _pick[T](value: T | None, clear: bool, option: str) -> "T | Keep | None":
    """Turn an option and its `--no-<option>` twin into a `ProfileChanges` value."""
    # The rules, the stores and Pydantic are imported in the functions, not at the top:
    # `cli.py` imports this module for every command, also `--help`.
    from yyama.profiles.rules import KEEP

    if clear and value is not None:
        raise YyamaError(f"--{option} and --no-{option} cannot be used together.")
    if clear:
        return None
    return KEEP if value is None else value


def _flag_assignments(texts: list[str] | None) -> dict[str, FlagValue]:
    return dict(parse_flag_assignment(text) for text in texts or [])


def _warn_missing_files(paths: Paths, aliases: list[str | None]) -> None:
    from yyama.profiles.rules import missing_file_warning

    for alias in aliases:
        message = None if alias is None else missing_file_warning(paths, alias)
        if message is not None:
            warn(message)


def list_(as_json: JsonOption = False) -> None:
    """List the profiles with status running or stopped. The default profile is marked."""
    from yyama.profiles.rules import list_profiles

    result = list_profiles(load_paths())
    if as_json:
        print_json(
            {
                "default_profile": result.default_profile,
                "profiles": [
                    {
                        **row.profile.model_dump(mode="json", exclude_none=True),
                        "default": row.is_default,
                        "running": row.running,
                    }
                    for row in result.rows
                ],
                "broken": [
                    {"name": item.name, "file": str(item.file), "error": item.error}
                    for item in result.broken
                ],
            }
        )
    elif not result.rows and not result.broken:
        echo(
            "No profiles. Make one with `yyama profile create <name> --model <alias>`, "
            "or start a local model with `yyama run <alias>`."
        )
    elif result.rows:
        print_table(
            ["Name", "Model", "Port", "Status", "Default"],
            [
                [
                    row.profile.name,
                    row.profile.model,
                    "auto" if row.profile.port is None else str(row.profile.port),
                    "running" if row.running else "stopped",
                    "yes" if row.is_default else "no",
                ]
                for row in result.rows
            ],
        )
    if result.broken:
        for item in result.broken:
            typer.echo(item.error, err=True)
        # After the valid profiles are printed, so the list is still usable and the exit code
        # tells a script that something is wrong.
        raise YyamaError(
            f"{len(result.broken)} profile file(s) are not valid.",
            "Fix the file, or delete it with `yyama profile rm <name>`.",
        )


def _describe(profile: "Profile", is_default: bool, file: str) -> list[str]:
    flags = " ".join(f"{name}={value}" for name, value in profile.flags.items())

    def optional(value: object) -> str:
        return _DEFAULT_TEXT if value is None else str(value)

    rows = [
        ("name", profile.name),
        ("model", profile.model),
        ("install", profile.install or "(default install)"),
        ("host", profile.host),
        ("port", "(free port chosen at start)" if profile.port is None else str(profile.port)),
        ("ctx-size", optional(profile.ctx_size)),
        ("gpu-layers", optional(profile.gpu_layers)),
        ("threads", optional(profile.threads)),
        ("mmproj", profile.mmproj or "(none)"),
        ("draft model", profile.draft_model or "(none)"),
        ("flags", flags or _DEFAULT_TEXT),
        ("extra args", " ".join(_quote(a) for a in profile.extra_args) or "(none)"),
        ("default", "yes" if is_default else "no"),
        ("file", file),
    ]
    return [f"{label + ':':<13}{value}" for label, value in rows]


def show(name: Annotated[str, typer.Argument(help="Profile name.")]) -> None:
    """Show one profile and the llama-server arguments it produces."""
    from yyama.core.store import read_profile
    from yyama.profiles.args import preview_args
    from yyama.profiles.rules import get_default_profile

    paths = load_paths()
    profile = read_profile(paths, name)
    is_default = get_default_profile(paths) == profile.name
    for line in _describe(profile, is_default, str(paths.profile_file(name))):
        echo(line)
    echo()
    echo("llama-server arguments (values in <> are set at start):")
    echo("  " + " ".join(_quote(arg) for arg in preview_args(profile)))


def create(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument(help="Profile name.")],
    model: Annotated[str, typer.Option(help="Alias of a local model.")],
    words: Annotated[
        list[str] | None, typer.Argument(help="Arguments for llama-server, after '--'.")
    ] = None,
    install: Annotated[
        str | None, typer.Option(help="llama.cpp install id. Default: the default install.")
    ] = None,
    host: Annotated[
        str, typer.Option(help="Address to listen on.", show_default=True)
    ] = DEFAULT_HOST,
    port: Annotated[
        int | None,
        typer.Option(min=1, max=65535, help="Fixed port. Default: a free port at start."),
    ] = None,
    ctx_size: Annotated[
        int | None, typer.Option(min=1, help="Context size (llama-server -c).")
    ] = None,
    gpu_layers: Annotated[
        str | None,
        typer.Option(help="Layers on the GPU: a number, 'auto' or 'all' (llama-server -ngl)."),
    ] = None,
    threads: Annotated[
        int | None, typer.Option(min=1, help="CPU threads (llama-server -t).")
    ] = None,
    mmproj: Annotated[str | None, typer.Option(help="Alias of a local projector.")] = None,
    draft_model: Annotated[
        str | None, typer.Option(help="Alias of a local draft model (--model-draft).")
    ] = None,
    set_: Annotated[
        list[str] | None,
        typer.Option(
            "--set",
            metavar="FLAG=VALUE",
            help=f"A common llama-server flag, for example temp=0.7. Repeat it. "
            f"Flags: {_FLAG_NAMES}.",
        ),
    ] = None,
) -> None:
    """Create a profile. Words after '--' go to llama-server unchanged."""
    from yyama.profiles.rules import create_profile, parse_gpu_layers

    extra = _extra_args(ctx, words)
    paths = load_paths()
    created = create_profile(
        paths,
        name=name,
        model=model,
        install=install,
        host=host,
        port=port,
        ctx_size=ctx_size,
        gpu_layers=None if gpu_layers is None else parse_gpu_layers(gpu_layers),
        threads=threads,
        mmproj=mmproj,
        draft_model=draft_model,
        flags=_flag_assignments(set_),
        extra_args=extra,
    )
    echo(f"Created profile '{created.name}' ({paths.profile_file(created.name)}).")
    _warn_missing_files(paths, [created.model, created.mmproj, created.draft_model])


def edit(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument(help="Profile name.")],
    words: Annotated[
        list[str] | None,
        typer.Argument(
            help="Arguments for llama-server, after '--'. They replace the extra arguments; "
            "'--' alone removes them."
        ),
    ] = None,
    model: Annotated[str | None, typer.Option(help="Alias of a local model.")] = None,
    install: Annotated[str | None, typer.Option(help="llama.cpp install id.")] = None,
    host: Annotated[str | None, typer.Option(help="Address to listen on.")] = None,
    port: Annotated[int | None, typer.Option(min=1, max=65535, help="Fixed port.")] = None,
    ctx_size: Annotated[
        int | None, typer.Option(min=1, help="Context size (llama-server -c).")
    ] = None,
    gpu_layers: Annotated[
        str | None,
        typer.Option(help="Layers on the GPU: a number, 'auto' or 'all' (llama-server -ngl)."),
    ] = None,
    threads: Annotated[
        int | None, typer.Option(min=1, help="CPU threads (llama-server -t).")
    ] = None,
    mmproj: Annotated[str | None, typer.Option(help="Alias of a local projector.")] = None,
    draft_model: Annotated[
        str | None, typer.Option(help="Alias of a local draft model (--model-draft).")
    ] = None,
    set_: Annotated[
        list[str] | None,
        typer.Option(
            "--set",
            metavar="FLAG=VALUE",
            help=f"A common llama-server flag, for example temp=0.7. Repeat it. "
            f"Flags: {_FLAG_NAMES}.",
        ),
    ] = None,
    unset: Annotated[
        list[str] | None,
        typer.Option(metavar="FLAG", help="Remove a flag value that --set gave. Repeat it."),
    ] = None,
    no_install: Annotated[
        bool, typer.Option("--no-install", help="Remove the install id.")
    ] = False,
    no_port: Annotated[bool, typer.Option("--no-port", help="Remove the fixed port.")] = False,
    no_ctx_size: Annotated[
        bool, typer.Option("--no-ctx-size", help="Remove the context size.")
    ] = False,
    no_gpu_layers: Annotated[
        bool, typer.Option("--no-gpu-layers", help="Remove the GPU layers setting.")
    ] = False,
    no_threads: Annotated[
        bool, typer.Option("--no-threads", help="Remove the number of threads.")
    ] = False,
    no_mmproj: Annotated[bool, typer.Option("--no-mmproj", help="Remove the projector.")] = False,
    no_draft_model: Annotated[
        bool, typer.Option("--no-draft-model", help="Remove the draft model.")
    ] = False,
) -> None:
    """Change a profile. A field that you do not name stays as it is."""
    from yyama.profiles.rules import KEEP, ProfileChanges, edit_profile, parse_gpu_layers

    extra = _extra_args(ctx, words)
    layers = None if gpu_layers is None else parse_gpu_layers(gpu_layers)
    changes = ProfileChanges(
        model=KEEP if model is None else model,
        install=_pick(install, no_install, "install"),
        host=KEEP if host is None else host,
        port=_pick(port, no_port, "port"),
        ctx_size=_pick(ctx_size, no_ctx_size, "ctx-size"),
        gpu_layers=_pick(layers, no_gpu_layers, "gpu-layers"),
        threads=_pick(threads, no_threads, "threads"),
        mmproj=_pick(mmproj, no_mmproj, "mmproj"),
        draft_model=_pick(draft_model, no_draft_model, "draft-model"),
        set_flags=_flag_assignments(set_),
        unset_flags=tuple(flag_name(text) for text in unset or []),
        extra_args=KEEP if extra is None else extra,
    )
    fields = changes.changed_fields()
    if not fields:
        raise YyamaError(
            "Nothing to change.", "Give at least one option, or '--' and extra arguments."
        )
    paths = load_paths()
    updated = edit_profile(paths, name, changes)
    echo(f"Updated profile '{updated.name}': {', '.join(fields)}.")
    _warn_missing_files(
        paths,
        [
            updated.model if "model" in fields else None,
            updated.mmproj if "mmproj" in fields else None,
            updated.draft_model if "draft_model" in fields else None,
        ],
    )


def rename(
    name: Annotated[str, typer.Argument(help="Current profile name.")],
    new_name: Annotated[str, typer.Argument(help="New profile name.")],
) -> None:
    """Rename a profile. The default profile setting follows the new name."""
    from yyama.profiles.rules import rename_profile

    result = rename_profile(load_paths(), name, new_name)
    echo(f"Renamed profile '{name}' to '{result.profile.name}'.")
    if result.default_updated:
        echo(f"The default profile is now '{result.profile.name}'.")


def rm(
    name: Annotated[str, typer.Argument(help="Profile name.")],
    yes: YesOption = False,
    dry_run: DryRunOption = False,
) -> None:
    """Delete a profile. Asks for confirmation."""
    from yyama.profiles.rules import delete_profile, plan_delete

    paths = load_paths()
    # Checked for a dry run too: it must show what the real run does.
    plan = plan_delete(paths, name)
    echo(f"Would delete profile '{name}' ({plan.file}).")
    if plan.was_default:
        echo(f"'{name}' is the default profile. That setting would be cleared.")
    if not confirm(f"Delete profile '{name}'?", yes=yes, dry_run=dry_run):
        return
    result = delete_profile(paths, name)
    echo(f"Deleted profile '{name}' ({result.file}).")
    if result.was_default:
        echo(f"'{name}' was the default profile. No default profile is set now.")


def default(
    name: Annotated[
        str | None, typer.Argument(help="Profile name. Without it, show the default.")
    ] = None,
) -> None:
    """Set the default profile, or show it when no name is given."""
    from yyama.profiles.rules import get_default_profile, set_default_profile

    paths = load_paths()
    if name is not None:
        set_default_profile(paths, name)
        echo(f"The default profile is now '{name}'.")
        return
    current = get_default_profile(paths)
    if current is None:
        echo("No default profile is set.")
        return
    echo(current)
    if not paths.profile_file(current).is_file():
        warn(f"the profile '{current}' does not exist (no file {paths.profile_file(current)}).")


def register(app: typer.Typer) -> None:
    """Add `list` and the `profile` command group to the application.

    Args:
        app: The root application of `cli.py`.
    """
    app.command("list")(list_)
    group = typer.Typer(
        help="Create, change and delete profiles (a model plus llama-server settings).",
        no_args_is_help=True,
    )
    group.command("list")(list_)
    group.command("show")(show)
    group.command("create", cls=_DoubleDashCommand)(create)
    group.command("edit", cls=_DoubleDashCommand)(edit)
    group.command("rename")(rename)
    group.command("rm")(rm)
    group.command("default")(default)
    app.add_typer(group, name="profile")
