"""Settings for the TUI (PRD 4.7): the protocol and the real adapter.

The Settings screen (ROADMAP row 15) owns this module. Add a function here, in the protocol and
in the adapter, and in `tests/tui/fakes/settings.py`.

A change of `installs_dir` or `models_dir` applies at once: every other adapter reads the
locations again for each operation. The Settings screen must refuse a folder change while a
transfer runs (`TransferManager.busy`), because a download has its target path from its start.
"""

from pathlib import Path
from typing import Protocol

from yyama.config.settings import (
    Setting,
    SettingChange,
    SettingKey,
    read_setting,
    read_settings,
    set_setting,
    unset_setting,
)
from yyama.core.schemas import DEFAULT_THEME, THEMES, ThemeName


class SettingsService(Protocol):
    """The settings of `config.toml`."""

    def read_all(self) -> list[Setting]:
        """Read all settings.

        Raises:
            YyamaError: `config.toml` is not valid.
        """
        ...

    def set(self, key: SettingKey, value: str) -> SettingChange:
        """Set one setting. A relative folder is resolved from the current folder.

        Raises:
            YyamaError: The value is not valid, or the folder cannot be used.
        """
        ...

    def unset(self, key: SettingKey) -> SettingChange:
        """Remove one setting, so that its default applies.

        Raises:
            YyamaError: The default folder cannot be used.
        """
        ...

    def theme(self) -> ThemeName:
        """Return the theme of `config.toml`, or the default theme.

        Raises:
            YyamaError: `config.toml` is not valid.
        """
        ...

    def set_theme(self, name: ThemeName) -> None:
        """Store the theme. The caller applies it to the app (`YyamaApp.apply_theme`).

        Raises:
            YyamaError: `config.toml` cannot be written.
        """
        ...


class RealSettings:
    """`SettingsService` over `yyama.config.settings`."""

    def __init__(self, home: Path) -> None:
        """Make the adapter.

        Args:
            home: The data folder.
        """
        self._home = home

    def read_all(self) -> list[Setting]:
        """See `SettingsService.read_all`."""
        return read_settings(self._home)

    def set(self, key: SettingKey, value: str) -> SettingChange:
        """See `SettingsService.set`."""
        return set_setting(self._home, key, value, Path.cwd())

    def unset(self, key: SettingKey) -> SettingChange:
        """See `SettingsService.unset`."""
        return unset_setting(self._home, key)

    def theme(self) -> ThemeName:
        """See `SettingsService.theme`."""
        value = read_setting(self._home, "theme").value
        # The config schema allows only the theme names, so another value cannot come back.
        for name in THEMES:
            if name == value:
                return name
        return DEFAULT_THEME

    def set_theme(self, name: ThemeName) -> None:
        """See `SettingsService.set_theme`."""
        set_setting(self._home, "theme", name, Path.cwd())
