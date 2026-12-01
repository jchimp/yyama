"""Fake of `SettingsService`. The Settings screen (ROADMAP row 15) adds to it."""

from yyama.config.settings import Setting, SettingChange, SettingKey
from yyama.core.errors import YyamaError
from yyama.core.schemas import ThemeName


class FakeSettings:
    """Settings in memory: `values` by key, and `stored_theme`."""

    def __init__(self) -> None:
        self.values: dict[SettingKey, str] = {}
        self.stored_theme: ThemeName = "dark"
        self.calls: list[tuple[str, object]] = []
        self.error: YyamaError | None = None

    def _check(self, name: str, argument: object = None) -> None:
        self.calls.append((name, argument))
        if self.error is not None:
            raise self.error

    def read_all(self) -> list[Setting]:
        self._check("read_all")
        return [Setting(key, value, False) for key, value in self.values.items()]

    def set(self, key: SettingKey, value: str) -> SettingChange:
        self._check("set", (key, value))
        self.values[key] = value
        return SettingChange(Setting(key, value, False))

    def unset(self, key: SettingKey) -> SettingChange:
        self._check("unset", key)
        self.values.pop(key, None)
        return SettingChange(Setting(key, None, True))

    def theme(self) -> ThemeName:
        self._check("theme")
        return self.stored_theme

    def set_theme(self, name: ThemeName) -> None:
        self._check("set_theme", name)
        self.stored_theme = name
