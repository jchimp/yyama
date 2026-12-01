"""Fake of `SettingsService`: settings in memory."""

from pathlib import Path

from yyama.config.settings import Setting, SettingChange, SettingKey
from yyama.core.errors import YyamaError
from yyama.core.schemas import ThemeName
from yyama.tui.services.settings import SettingsSnapshot

DEFAULTS: dict[SettingKey, str | None] = {
    "installs_dir": "home/bin",
    "models_dir": "home/models",
    "theme": "dark",
    "default_install": None,
    "default_profile": None,
    "port_range_start": "8080",
}


class FakeSettings:
    """Settings in memory: `values` by key (a missing key is at its default), `stored_theme`.

    `refuse` maps a key to the error that `set` raises for it. `changes` maps a key to the
    count of records outside the folder (`missing`, `total`) that `set` and `unset` report.
    """

    def __init__(self) -> None:
        self.values: dict[SettingKey, str] = {}
        self.stored_theme: ThemeName = "dark"
        self.install_ids: list[str] = []
        self.profile_names: list[str] = []
        self.home = Path("home")
        self.home_env: str | None = None
        self.version = "9.9.9"
        self.refuse: dict[SettingKey, YyamaError] = {}
        self.changes: dict[SettingKey, tuple[int, int]] = {}
        self.calls: list[tuple[str, object]] = []
        self.error: YyamaError | None = None

    def _check(self, name: str, argument: object = None) -> None:
        self.calls.append((name, argument))
        if self.error is not None:
            raise self.error

    def _setting(self, key: SettingKey) -> Setting:
        if key in self.values:
            return Setting(key, self.values[key], False)
        return Setting(key, DEFAULTS[key], True)

    def snapshot(self) -> SettingsSnapshot:
        self._check("snapshot")
        return SettingsSnapshot(
            settings=[self._setting(key) for key in DEFAULTS],
            install_ids=list(self.install_ids),
            profile_names=list(self.profile_names),
            home=self.home,
            home_env=self.home_env,
            version=self.version,
        )

    def read_all(self) -> list[Setting]:
        self._check("read_all")
        return [self._setting(key) for key in DEFAULTS]

    def set(self, key: SettingKey, value: str) -> SettingChange:
        self._check("set", (key, value))
        if key in self.refuse:
            raise self.refuse[key]
        self.values[key] = value
        missing, total = self.changes.get(key, (0, 0))
        return SettingChange(Setting(key, value, False), missing, total)

    def unset(self, key: SettingKey) -> SettingChange:
        self._check("unset", key)
        self.values.pop(key, None)
        missing, total = self.changes.get(key, (0, 0))
        return SettingChange(self._setting(key), missing, total)

    def theme(self) -> ThemeName:
        self._check("theme")
        return self.stored_theme

    def set_theme(self, name: ThemeName) -> None:
        self._check("set_theme", name)
        self.stored_theme = name
        self.values["theme"] = name
