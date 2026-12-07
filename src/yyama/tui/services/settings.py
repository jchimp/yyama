"""Settings for the TUI (PRD 4.7): the protocol and the real adapter.

The Settings screen owns this module.

A change of `installs_dir` or `models_dir` applies at once: every other adapter reads the
locations again for each operation. The Settings screen must refuse a folder change while a
transfer runs (`TransferManager.busy`), because a download has its target path from its start.
"""

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from yyama import __version__
from yyama.config.move import (
    MovePlan,
    MoveProgress,
    MoveResult,
    check_move,
    describe_plan,
    execute_move,
    plan_move,
)
from yyama.config.settings import (
    Setting,
    SettingChange,
    SettingKey,
    is_folder_key,
    read_setting,
    read_settings,
    set_setting,
    unset_setting,
)
from yyama.core.errors import YyamaError
from yyama.core.paths import HOME_ENV_VAR, get_paths
from yyama.core.schemas import (
    DASHBOARD_LAYOUTS,
    DEFAULT_DASHBOARD_LAYOUT,
    DEFAULT_THEME,
    THEMES,
    DashboardLayout,
    ThemeName,
)
from yyama.core.store import list_profile_names, open_stores
from yyama.tui.transfers import TransferContext, TransferProgress

# A screen imports no feature module. These are the types and names it needs from the feature.
__all__ = [
    "MoveOffer",
    "MovePlan",
    "MoveResult",
    "RealSettings",
    "Setting",
    "SettingChange",
    "SettingKey",
    "SettingsService",
    "SettingsSnapshot",
]


@dataclass(frozen=True)
class SettingsSnapshot:
    """Everything the Settings screen shows, read in one call.

    Attributes:
        settings: The settings, in the order of `SETTING_KEYS`.
        install_ids: The ids of the installs, for the `default_install` choice.
        profile_names: The names of the profiles, for the `default_profile` choice.
        home: The data folder.
        home_env: The value of `YYAMA_HOME`, or None when it is not set.
        version: The version of yyama.
    """

    settings: list[Setting]
    install_ids: list[str]
    profile_names: list[str]
    home: Path
    home_env: str | None
    version: str


@dataclass(frozen=True)
class MoveOffer:
    """What a move of the files to a new folder does, for the question of the Settings tab.

    Attributes:
        plan: The plan. Nothing has changed, and the new folder is not created yet.
        lines: The plan as text.
        problem: Why the move cannot be done now (a conflict, a running server, too little
            space), or None.
    """

    plan: MovePlan
    lines: tuple[str, ...]
    problem: YyamaError | None


class SettingsService(Protocol):
    """The settings of `config.toml`."""

    def snapshot(self) -> SettingsSnapshot:
        """Read the settings, the choices for the two defaults, and the read-only facts.

        Raises:
            YyamaError: `config.toml` or a record file is not valid.
        """
        ...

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

    def plan_move(self, key: SettingKey, value: str | None) -> MoveOffer | None:
        """Find what a move of the files to a new folder does. It changes nothing.

        Args:
            key: The setting.
            value: The new folder as typed, or None for the default folder.

        Returns:
            None when there is nothing to offer: the setting is not a folder, the old folder
            has no file of a record, or the new folder cannot be used for a move. `set` or
            `unset` then says what is wrong with the folder, if anything.

        Raises:
            YyamaError: A record file or `state.json` is not valid.
        """
        ...

    def move(self, key: SettingKey, value: str | None, context: TransferContext) -> MoveResult:
        """Move the files of the records to a new folder, then set the folder. It blocks.

        Args:
            key: `installs_dir` or `models_dir`.
            value: The new folder as typed, or None for the default folder.
            context: The cancel flag and the progress report of the transfer.

        Raises:
            YyamaError: The move was refused, failed or was cancelled. The setting did not
                change.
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

    def dashboard_layout(self) -> DashboardLayout:
        """Return the Dashboard layout of `config.toml`, or the default layout.

        Raises:
            YyamaError: `config.toml` is not valid.
        """
        ...

    def set_dashboard_layout(self, name: DashboardLayout) -> None:
        """Store the Dashboard layout. The Dashboard screen applies it.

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

    def snapshot(self) -> SettingsSnapshot:
        """See `SettingsService.snapshot`."""
        paths = get_paths(self._home)
        installs = open_stores(paths).installs.read().installs
        env = os.environ.get(HOME_ENV_VAR, "").strip()
        return SettingsSnapshot(
            settings=read_settings(self._home),
            install_ids=[item.id for item in installs],
            profile_names=list_profile_names(paths),
            home=self._home,
            home_env=env or None,
            version=__version__,
        )

    def read_all(self) -> list[Setting]:
        """See `SettingsService.read_all`."""
        return read_settings(self._home)

    def set(self, key: SettingKey, value: str) -> SettingChange:
        """See `SettingsService.set`."""
        return set_setting(self._home, key, value, Path.cwd())

    def unset(self, key: SettingKey) -> SettingChange:
        """See `SettingsService.unset`."""
        return unset_setting(self._home, key)

    def plan_move(self, key: SettingKey, value: str | None) -> MoveOffer | None:
        """See `SettingsService.plan_move`."""
        if not is_folder_key(key):
            return None
        try:
            # Not created yet: the user can still answer "Cancel".
            plan = plan_move(self._home, key, value, Path.cwd(), create=False)
        except YyamaError:
            # The folder itself is the problem. `set` checks it again and gives the reason.
            return None
        if not plan.items:
            return None
        problem: YyamaError | None = None
        try:
            check_move(plan)
        except YyamaError as error:
            problem = error
        return MoveOffer(plan, tuple(describe_plan(plan)), problem)

    def move(self, key: SettingKey, value: str | None, context: TransferContext) -> MoveResult:
        """See `SettingsService.move`."""
        if not is_folder_key(key):
            raise YyamaError(f"'{key}' is not a folder setting.")

        def report(progress: MoveProgress) -> None:
            context.report(
                TransferProgress(
                    progress.done_bytes,
                    progress.total_bytes,
                    progress.file,
                    progress.file_index,
                    progress.file_count,
                )
            )

        # A new plan: the files can have changed since the question.
        plan = plan_move(self._home, key, value, Path.cwd())
        return execute_move(self._home, plan, on_progress=report, cancel=context.cancel)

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

    def dashboard_layout(self) -> DashboardLayout:
        """See `SettingsService.dashboard_layout`."""
        value = read_setting(self._home, "dashboard_layout").value
        # The config schema allows only the layout names, so another value cannot come back.
        for name in DASHBOARD_LAYOUTS:
            if name == value:
                return name
        return DEFAULT_DASHBOARD_LAYOUT

    def set_dashboard_layout(self, name: DashboardLayout) -> None:
        """See `SettingsService.set_dashboard_layout`."""
        set_setting(self._home, "dashboard_layout", name, Path.cwd())
