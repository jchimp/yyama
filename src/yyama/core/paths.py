"""The data folder and every path in it.

Build a path under the data folder only with this module. Use `load_paths()` in commands:
it applies the `installs_dir` and `models_dir` settings of `config.toml`. `get_paths()` reads
no file.
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from yyama.core.constants import check_name

HOME_ENV_VAR = "YYAMA_HOME"
DATA_FOLDER_NAME = ".yyama"


def resolve_home(env: Mapping[str, str] | None = None) -> Path:
    """Find the data folder.

    The environment variable wins, so tests and portable setups never touch the real home.

    Args:
        env: The environment. None means `os.environ`.

    Returns:
        `YYAMA_HOME` as an absolute path when it is set and not empty, else `~/.yyama`.
    """
    environment = os.environ if env is None else env
    override = environment.get(HOME_ENV_VAR, "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return Path.home() / DATA_FOLDER_NAME


@dataclass(frozen=True)
class Paths:
    """Absolute locations of everything that yyama stores on disk.

    Attributes:
        home: The data folder.
        installs_dir: Folder of the llama.cpp installs (`bin/`, or the `installs_dir` setting).
        models_dir: Folder of the GGUF files (`models/`, or the `models_dir` setting).
    """

    home: Path
    installs_dir: Path
    models_dir: Path

    @property
    def profiles_dir(self) -> Path:
        """Folder of the profile files."""
        return self.home / "profiles"

    @property
    def logs_dir(self) -> Path:
        """Folder of the server logs."""
        return self.home / "logs"

    @property
    def config_file(self) -> Path:
        """`config.toml`: the user settings."""
        return self.home / "config.toml"

    @property
    def installs_file(self) -> Path:
        """`installs.json`: the install records."""
        return self.home / "installs.json"

    @property
    def models_file(self) -> Path:
        """`models.json`: the GGUF file records."""
        return self.home / "models.json"

    @property
    def state_file(self) -> Path:
        """`state.json`: the running servers."""
        return self.home / "state.json"

    def install_dir(self, install_id: str) -> Path:
        """Folder of one llama.cpp install.

        Raises:
            YyamaError: The id does not follow the name rule.
        """
        return self.installs_dir / check_name(install_id, "install id")

    def profile_file(self, name: str) -> Path:
        """TOML file of one profile.

        Raises:
            YyamaError: The name does not follow the name rule.
        """
        return self.profiles_dir / f"{check_name(name, 'profile name')}.toml"

    def log_file(self, name: str) -> Path:
        """Log file of one server.

        Raises:
            YyamaError: The name does not follow the name rule.
        """
        return self.logs_dir / f"{check_name(name, 'server name')}.log"

    def old_log_file(self, name: str) -> Path:
        """The previous log of one server: `<name>.log.1`, made at a server start.

        Raises:
            YyamaError: The name does not follow the name rule.
        """
        return self.logs_dir / f"{check_name(name, 'server name')}.log.1"

    def model_path(self, record_path: str) -> Path:
        """Absolute path of a GGUF file from the `file` field of its record."""
        return self.models_dir / PurePosixPath(record_path)

    def install_path(self, install_id: str, record_path: str) -> Path:
        """Absolute path of a file of an install, from a record path such as `server_path`.

        Raises:
            YyamaError: The id does not follow the name rule.
        """
        return self.install_dir(install_id) / PurePosixPath(record_path)


def to_record_path(base: Path, path: Path) -> str:
    """Make the path that a record stores: relative to `base`, with `/` as separator.

    `/` on all systems, so that a record that was written on Windows works on Linux.

    Args:
        base: The installs folder, the models folder, or the folder of one install.
        path: A path inside `base`.

    Returns:
        For example `bartowski/SmolLM2-GGUF/model.gguf`.

    Raises:
        ValueError: `path` is not inside `base`. This is a programming error.
    """
    return path.relative_to(base).as_posix()


def get_paths(
    home: Path | None = None,
    *,
    installs_dir: Path | None = None,
    models_dir: Path | None = None,
) -> Paths:
    """Build the locations without reading any file.

    Args:
        home: The data folder. None means `resolve_home()`.
        installs_dir: The `installs_dir` setting. None means `bin/` in the data folder.
        models_dir: The `models_dir` setting. None means `models/` in the data folder.
    """
    data = resolve_home() if home is None else home
    return Paths(
        home=data,
        installs_dir=data / "bin" if installs_dir is None else installs_dir,
        models_dir=data / "models" if models_dir is None else models_dir,
    )


def load_paths(home: Path | None = None) -> Paths:
    """Build the locations with the folder settings of `config.toml`.

    `config.toml` is always in the data folder, so it can be read before the other folders are
    known. Call it again after a change of the settings; a `Paths` object does not change.

    Args:
        home: The data folder. None means `resolve_home()`.

    Raises:
        YyamaError: `config.toml` is not valid.
    """
    # Imported here: store.py needs the Paths type, and a top-level import would be circular.
    from yyama.core.store import read_config

    base = get_paths(home)
    config = read_config(base)
    return get_paths(base.home, installs_dir=config.installs_dir, models_dir=config.models_dir)


def ensure_dirs(paths: Paths) -> None:
    """Create the data folder tree. Safe to call on every start.

    Args:
        paths: The locations to create.
    """
    for folder in (paths.installs_dir, paths.models_dir, paths.profiles_dir, paths.logs_dir):
        folder.mkdir(parents=True, exist_ok=True)
