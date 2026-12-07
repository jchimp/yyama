"""The names of the settings of `config.toml`.

They are here and not in `settings.py`, so that `config/commands.py` can show them in `--help`
without the import of the stores and Pydantic. `settings.py` imports them from here.
"""

from typing import Literal

type FolderKey = Literal["installs_dir", "models_dir"]
type SettingKey = Literal[
    "installs_dir",
    "models_dir",
    "theme",
    "dashboard_layout",
    "default_install",
    "default_profile",
    "port_range_start",
]

FOLDER_KEYS: tuple[FolderKey, ...] = ("installs_dir", "models_dir")
SETTING_KEYS: tuple[SettingKey, ...] = (
    "installs_dir",
    "models_dir",
    "theme",
    "dashboard_layout",
    "default_install",
    "default_profile",
    "port_range_start",
)
