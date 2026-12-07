"""The `config` commands: `config get`, `config set`, `config unset` (PRD 4.7)."""

from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer

from yyama.config.keys import SETTING_KEYS
from yyama.core.console import JsonOption, echo, print_json, warn
from yyama.core.paths import resolve_home

if TYPE_CHECKING:
    from yyama.config.settings import Setting, SettingChange

_KEY_LIST = ", ".join(SETTING_KEYS)
_NOT_SET = "(not set)"
_RECORD_KIND = {"installs_dir": "install", "models_dir": "GGUF file"}


def _report(change: "SettingChange") -> None:
    setting = change.setting
    suffix = " (default)" if setting.is_default else ""
    echo(f"{setting.key} is now {setting.value or _NOT_SET}{suffix}.")
    if setting.key in _RECORD_KIND:
        echo("No files were moved.")
        if change.missing > 0:
            warn(
                f"{change.missing} of {change.total} {_RECORD_KIND[setting.key]} records point "
                f"to a file or folder that is not in {setting.value}. Copy the files there with "
                "the same subfolders, or set the folder back."
            )


def _json_row(setting: "Setting") -> dict[str, object]:
    return {"key": setting.key, "value": setting.value, "is_default": setting.is_default}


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
) -> None:
    """Set a setting. A folder is created when it does not exist; no files are moved."""
    from yyama.config.settings import check_key, set_setting

    _report(set_setting(resolve_home(), check_key(key), value, Path.cwd()))


def unset(key: Annotated[str, typer.Argument(help=f"One of: {_KEY_LIST}.")]) -> None:
    """Remove a setting, so that its default applies."""
    from yyama.config.settings import check_key, unset_setting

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
