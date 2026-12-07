"""Read and change the settings of `config.toml`. The CLI and the TUI call these functions."""

import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import TypeGuard

from yyama.config.keys import FOLDER_KEYS, SETTING_KEYS, FolderKey, SettingKey
from yyama.core.errors import YyamaError
from yyama.core.paths import Paths, get_paths
from yyama.core.schemas import (
    DASHBOARD_LAYOUTS,
    DEFAULT_DASHBOARD_LAYOUT,
    DEFAULT_PORT_RANGE_START,
    DEFAULT_THEME,
    THEMES,
    Config,
    DashboardLayout,
    ThemeName,
    check_name,
)
from yyama.core.store import open_stores, profile_exists, read_config, update_config


@dataclass(frozen=True)
class Setting:
    """The value of one setting now.

    Attributes:
        key: The setting.
        value: The value as text, or None when the setting is not set and has no default
            (`default_install`, `default_profile`).
        is_default: True when the file does not set it.
    """

    key: SettingKey
    value: str | None
    is_default: bool


@dataclass(frozen=True)
class SettingChange:
    """The result of `set_setting` or `unset_setting`.

    Attributes:
        setting: The setting after the change.
        missing: For a folder setting: records (installs or GGUF files) whose folder or file is
            not in the new folder. Files are not moved, so the user must copy them.
        total: For a folder setting: all records of that kind.
    """

    setting: Setting
    missing: int = 0
    total: int = 0


def is_setting_key(text: str) -> TypeGuard[SettingKey]:
    """Return True when the text is the name of a setting."""
    return text in SETTING_KEYS


def is_folder_key(key: SettingKey) -> TypeGuard[FolderKey]:
    """Return True for `installs_dir` and `models_dir`."""
    return key in FOLDER_KEYS


def check_key(text: str) -> SettingKey:
    """Check the name of a setting that the user typed.

    Raises:
        YyamaError: There is no such setting. The message lists the settings.
    """
    if not is_setting_key(text):
        raise YyamaError(f"Unknown setting '{text}'.", f"Use one of: {', '.join(SETTING_KEYS)}.")
    return text


def _default_folder(home: Path, key: FolderKey) -> Path:
    paths = get_paths(home)
    return paths.installs_dir if key == "installs_dir" else paths.models_dir


def _folder_of(home: Path, config: Config, key: FolderKey) -> tuple[Path, bool]:
    value = config.installs_dir if key == "installs_dir" else config.models_dir
    return (_default_folder(home, key), True) if value is None else (value, False)


def _setting_of(home: Path, config: Config, key: SettingKey) -> Setting:
    match key:
        case "installs_dir" | "models_dir":
            folder, is_default = _folder_of(home, config, key)
            return Setting(key, str(folder), is_default)
        case "theme":
            theme = config.theme
            return Setting(key, theme or DEFAULT_THEME, theme is None)
        case "dashboard_layout":
            layout = config.dashboard_layout
            return Setting(key, layout or DEFAULT_DASHBOARD_LAYOUT, layout is None)
        case "default_install":
            return Setting(key, config.default_install, config.default_install is None)
        case "default_profile":
            return Setting(key, config.default_profile, config.default_profile is None)
        case "port_range_start":
            port = config.port_range_start
            return Setting(key, str(port), port == DEFAULT_PORT_RANGE_START)


def read_settings(home: Path) -> list[Setting]:
    """Read all settings, in the order of `SETTING_KEYS`.

    Args:
        home: The data folder.

    Raises:
        YyamaError: `config.toml` is not valid.
    """
    config = read_config(get_paths(home))
    return [_setting_of(home, config, key) for key in SETTING_KEYS]


def read_setting(home: Path, key: SettingKey) -> Setting:
    """Read one setting.

    Args:
        home: The data folder.
        key: The setting.

    Raises:
        YyamaError: `config.toml` is not valid.
    """
    return _setting_of(home, read_config(get_paths(home)), key)


def _is_same_or_inside(parent: Path, child: Path) -> bool:
    # Path comparison ignores case on Windows, like the file system there.
    return child == parent or parent in child.parents


def _check_no_overlap(home: Path, config: Config, key: FolderKey, folder: Path) -> None:
    """Refuse a folder that overlaps the data folder or the other folder setting.

    The scan of the models folder reads every file under it, and the removal of an install
    deletes a folder under the installs folder, so an overlap can list or delete the wrong
    files.
    """
    data = home.resolve()
    if _is_same_or_inside(folder, data):
        raise YyamaError(
            f"Refused: {folder} is the data folder {data} or a folder above it.",
            "Use a folder of its own.",
        )
    other_key: FolderKey = "models_dir" if key == "installs_dir" else "installs_dir"
    other, _ = _folder_of(home, config, other_key)
    other = other.resolve()
    if _is_same_or_inside(folder, other) or _is_same_or_inside(other, folder):
        raise YyamaError(
            f"Refused: {folder} overlaps the {other_key} folder {other}.",
            "The installs folder and the models folder must be separate.",
        )


def _check_writable(folder: Path) -> None:
    """Create the folder and prove that this user can write a file there."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise YyamaError(
            f"Cannot create the folder {folder}: {error.strerror or error}."
        ) from error
    # os.access does not read Windows ACLs, so only a real write proves it.
    probe = folder / f".yyama-write-test-{uuid.uuid4().hex}"
    try:
        probe.write_bytes(b"")
    except OSError as error:
        raise YyamaError(
            f"Cannot write to the folder {folder}: {error.strerror or error}."
        ) from error
    probe.unlink(missing_ok=True)


def _count_missing(paths: Paths, key: FolderKey) -> tuple[int, int]:
    stores = open_stores(paths)
    if key == "models_dir":
        locations = [paths.model_path(model.file) for model in stores.models.read().models]
    else:
        locations = [paths.install_dir(item.id) for item in stores.installs.read().installs]
    missing = sum(1 for location in locations if not location.exists())
    return missing, len(locations)


def current_folder(home: Path, key: FolderKey) -> Path:
    """Return the folder that a folder setting has now (the default folder when not set).

    Args:
        home: The data folder.
        key: `installs_dir` or `models_dir`.

    Raises:
        YyamaError: `config.toml` is not valid.
    """
    return _folder_of(home, read_config(get_paths(home)), key)[0]


def resolve_folder(
    home: Path, key: FolderKey, value: str | None, cwd: Path, *, create: bool = True
) -> Path:
    """Make the absolute folder of a new folder setting, and check that it can be used.

    Args:
        home: The data folder.
        key: `installs_dir` or `models_dir`.
        value: The folder as typed. None is the default folder.
        cwd: The folder that a relative path is resolved from.
        create: Create the folder and prove that a file can be written there. False only
            checks the overlap rules, for a dry run that must change nothing.

    Raises:
        YyamaError: The folder overlaps the data folder or the other folder setting, or it
            cannot be created or written to.
    """
    folder = (
        _default_folder(home, key) if value is None else cwd / Path(value).expanduser()
    ).resolve()
    # Also for the default folder: the other setting can point into it.
    _check_no_overlap(home, read_config(get_paths(home)), key, folder)
    if create:
        _check_writable(folder)
    return folder


def store_folder(home: Path, key: FolderKey, folder: Path, *, is_default: bool) -> SettingChange:
    """Write a folder setting, and count the records whose files are not in the folder.

    Args:
        home: The data folder.
        key: `installs_dir` or `models_dir`.
        folder: The folder, from `resolve_folder`.
        is_default: True removes the setting from the file: `folder` is the default folder.

    Raises:
        YyamaError: Another command changed the other folder setting meanwhile and the two
            now overlap, or `config.toml` cannot be written.
    """

    def change(config: Config) -> Config:
        # Checked again under the lock: another command can change the other setting meanwhile.
        _check_no_overlap(home, config, key, folder)
        return config.model_copy(update={key: None if is_default else folder})

    config = update_config(get_paths(home), change)
    paths = get_paths(home, installs_dir=config.installs_dir, models_dir=config.models_dir)
    missing, total = _count_missing(paths, key)
    return SettingChange(_setting_of(home, config, key), missing, total)


def _set_folder(home: Path, key: FolderKey, value: str | None, cwd: Path) -> SettingChange:
    """Set a folder, or with `value` None go back to the default folder.

    Files are not moved here; `yyama.config.move` does that. Records are relative to the
    folder, so files that the user copies with the same subfolders are found again.
    """
    folder = resolve_folder(home, key, value, cwd)
    return store_folder(home, key, folder, is_default=value is None)


def _parse_theme(text: str) -> ThemeName:
    for theme in THEMES:
        if text == theme:
            return theme
    raise YyamaError(f"Unknown theme '{text}'.", f"Use one of: {', '.join(THEMES)}.")


def _parse_dashboard_layout(text: str) -> DashboardLayout:
    for layout in DASHBOARD_LAYOUTS:
        if text == layout:
            return layout
    raise YyamaError(
        f"Unknown Dashboard layout '{text}'.", f"Use one of: {', '.join(DASHBOARD_LAYOUTS)}."
    )


def _parse_port(text: str) -> int:
    stripped = text.strip()
    port = int(stripped) if stripped.isascii() and stripped.isdigit() else 0
    if not 1 <= port <= 65535:
        raise YyamaError(f"'{text}' is not a port number.", "Use a whole number from 1 to 65535.")
    return port


def _check_install_exists(paths: Paths, install_id: str) -> None:
    ids = {item.id for item in open_stores(paths).installs.read().installs}
    if install_id not in ids:
        raise YyamaError(
            f"There is no install '{install_id}'.", "Use `yyama llama list` to see the installs."
        )


def _check_profile_exists(paths: Paths, name: str) -> None:
    if not profile_exists(paths, name):
        raise YyamaError(f"There is no profile '{name}'.", "Use `yyama list` to see the profiles.")


def set_setting(home: Path, key: SettingKey, value: str, cwd: Path) -> SettingChange:
    """Set one setting.

    - `installs_dir`, `models_dir`: a folder. A relative path is resolved from `cwd`. The
      folder is created, and a test file is written. The data folder, a folder above it, and
      a folder that overlaps the other folder setting are refused. No file is moved.
    - `theme`: `dark` or `light`.
    - `dashboard_layout`: `classic`, `log` or `charts`.
    - `default_install`: the id of an install that exists.
    - `default_profile`: the name of a profile that exists.
    - `port_range_start`: a port number.

    Args:
        home: The data folder.
        key: The setting.
        value: The new value, as typed.
        cwd: The folder that a relative folder path is resolved from.

    Returns:
        The setting after the change.

    Raises:
        YyamaError: The value is not valid, or the folder cannot be used.
    """
    paths = get_paths(home)
    if is_folder_key(key):
        return _set_folder(home, key, value, cwd)
    stored: object
    match key:
        case "theme":
            stored = _parse_theme(value)
        case "dashboard_layout":
            stored = _parse_dashboard_layout(value)
        case "default_install":
            stored = check_name(value, "install id")
            _check_install_exists(paths, value)
        case "default_profile":
            stored = check_name(value, "profile name")
            _check_profile_exists(paths, value)
        case "port_range_start":
            stored = _parse_port(value)
        case _:
            raise AssertionError(key)
    config = update_config(paths, lambda current: current.model_copy(update={key: stored}))
    return SettingChange(_setting_of(home, config, key))


def unset_setting(home: Path, key: SettingKey) -> SettingChange:
    """Remove one setting from `config.toml`, so that its default applies.

    For a folder setting, the default folder is checked as `set_setting` checks a folder.

    Args:
        home: The data folder.
        key: The setting.

    Returns:
        The setting after the change.

    Raises:
        YyamaError: The default folder cannot be used.
    """
    if is_folder_key(key):
        # cwd is not used: the default folder is absolute.
        return _set_folder(home, key, None, home)
    default: object = DEFAULT_PORT_RANGE_START if key == "port_range_start" else None
    config = update_config(
        get_paths(home), lambda current: current.model_copy(update={key: default})
    )
    return SettingChange(_setting_of(home, config, key))
