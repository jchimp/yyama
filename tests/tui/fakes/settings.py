"""Fake of `SettingsService`: settings in memory."""

from pathlib import Path

from yyama.config.settings import Setting, SettingChange, SettingKey
from yyama.core.errors import YyamaError
from yyama.core.schemas import DASHBOARD_LAYOUTS, DashboardLayout, ThemeName
from yyama.tui.services.settings import MoveOffer, MoveResult, SettingsSnapshot
from yyama.tui.transfers import TransferContext

DEFAULTS: dict[SettingKey, str | None] = {
    "installs_dir": "home/bin",
    "models_dir": "home/models",
    "theme": "dark",
    "dashboard_layout": "classic",
    "default_install": None,
    "default_profile": None,
    "port_range_start": "8080",
}


class FakeSettings:
    """Settings in memory: `values` by key (a missing key is at its default), `stored_theme`,
    `stored_layout`.

    `refuse` maps a key to the error that `set` raises for it. `changes` maps a key to the
    count of records outside the folder (`missing`, `total`) that `set` and `unset` report.
    """

    def __init__(self) -> None:
        self.values: dict[SettingKey, str] = {}
        self.stored_theme: ThemeName = "dark"
        self.stored_layout: DashboardLayout = "classic"
        self.install_ids: list[str] = []
        self.profile_names: list[str] = []
        self.home = Path("home")
        self.home_env: str | None = None
        self.version = "9.9.9"
        self.refuse: dict[SettingKey, YyamaError] = {}
        self.changes: dict[SettingKey, tuple[int, int]] = {}
        self.calls: list[tuple[str, object]] = []
        self.error: YyamaError | None = None
        self.move_offer: MoveOffer | None = None
        """What `plan_move` returns for a folder setting. None: nothing to move."""
        self.move_error: YyamaError | None = None
        """What `move` raises."""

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
        if key == "dashboard_layout":
            self.stored_layout = next(name for name in DASHBOARD_LAYOUTS if name == value)
        missing, total = self.changes.get(key, (0, 0))
        return SettingChange(Setting(key, value, False), missing, total)

    def unset(self, key: SettingKey) -> SettingChange:
        self._check("unset", key)
        self.values.pop(key, None)
        if key == "dashboard_layout":
            self.stored_layout = "classic"
        missing, total = self.changes.get(key, (0, 0))
        return SettingChange(self._setting(key), missing, total)

    def theme(self) -> ThemeName:
        self._check("theme")
        return self.stored_theme

    def set_theme(self, name: ThemeName) -> None:
        self._check("set_theme", name)
        self.stored_theme = name
        self.values["theme"] = name

    def dashboard_layout(self) -> DashboardLayout:
        self._check("dashboard_layout")
        return self.stored_layout

    def set_dashboard_layout(self, name: DashboardLayout) -> None:
        self._check("set_dashboard_layout", name)
        self.stored_layout = name
        self.values["dashboard_layout"] = name

    def plan_move(self, key: SettingKey, value: str | None) -> MoveOffer | None:
        self._check("plan_move", (key, value))
        return self.move_offer if key in ("installs_dir", "models_dir") else None

    def move(self, key: SettingKey, value: str | None, context: TransferContext) -> MoveResult:
        self._check("move", (key, value))
        context.check_cancel()
        if self.move_error is not None:
            raise self.move_error
        if value is None:
            self.values.pop(key, None)
        else:
            self.values[key] = value
        return MoveResult(SettingChange(self._setting(key)), 3, 9, 0, ())
