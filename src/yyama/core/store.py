"""Locked JSON record stores, and the TOML files for the config and the profiles.

Read and change `installs.json`, `models.json` and `state.json` only through `open_stores()`.
Change them only with `JsonStore.update()`: two commands can run at the same time (for
example two `run` commands), and a plain read then write loses one of the changes.

A file that is not valid is an error. It is never replaced silently, because that would
destroy the user's data.

Each file can have the key `schema_version` (see `SCHEMA_VERSION`). It is handled here and is
not a field of the models, so that it does not show in `--json` output or as a setting.
"""

import json
import os
import threading
import time
import tomllib
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import cast

import tomli_w
from pydantic import BaseModel, ValidationError

from yyama.core.errors import YyamaError
from yyama.core.paths import Paths
from yyama.core.schemas import Config, InstallsFile, ModelsFile, Profile, StateFile, is_valid_name

DEFAULT_LOCK_TIMEOUT = 10.0
"""Seconds that `update()` waits for another command to release the lock."""

SCHEMA_VERSION = 1
"""Version of the format of the record files, `config.toml` and the profile files.

Raise it by 1 with a change that an older yyama cannot read (a new or renamed key, a new
meaning of a value). A file with a higher number than this is refused with the advice to
upgrade. A file without the key has version 1.

The key is written only from version 2 on. yyama 0.1.x refuses a file with a key that it
does not know, so files of version 1 stay readable by it. There is no downgrade support: an
older yyama cannot read a file of a newer version.
"""

_SCHEMA_VERSION_KEY = "schema_version"

_REPLACE_ATTEMPTS = 20
_REPLACE_DELAY = 0.025

# Files that this thread has locked now. A nested update() of the same file would deadlock
# (another lock object) or, worse, lose the inner change (the same lock object).
_held = threading.local()


def _held_files() -> set[Path]:
    files: set[Path] | None = getattr(_held, "files", None)
    if files is None:
        files = set()
        _held.files = files
    return files


def describe_validation_error(error: ValidationError) -> str:
    """Write the problems of a Pydantic error as one line for the user.

    Args:
        error: The error.

    Returns:
        For example `servers.0.port: Input should be less than or equal to 65535.`
    """
    parts: list[str] = []
    for item in error.errors(include_url=False):
        location = ".".join(str(part) for part in item["loc"])
        message = item["msg"].removeprefix("Value error, ")
        parts.append(f"{location}: {message}" if location else message)
    return "; ".join(parts) + "."


def _take_schema_version(path: Path, data: dict[str, object]) -> dict[str, object]:
    """Check the `schema_version` key of the data of a file, and return the data without it.

    Raises:
        YyamaError: The version is not a number of 1 or more, or it is higher than
            `SCHEMA_VERSION`.
    """
    if _SCHEMA_VERSION_KEY not in data:
        return data
    version = data[_SCHEMA_VERSION_KEY]
    # A bool is an int in Python; `true` is not a version.
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise YyamaError(
            f"{path} is not valid: {_SCHEMA_VERSION_KEY}: must be a whole number of 1 or more.",
            "Fix the file. yyama does not change it.",
        )
    if version > SCHEMA_VERSION:
        # Checked before the model sees the data: the keys of a newer format would give
        # "is not valid" and the advice to fix or remove the file, which is wrong here.
        raise YyamaError(
            f"{path} was written by a newer yyama: it has file format {version}, and this "
            f"yyama reads up to {SCHEMA_VERSION}.",
            "Upgrade yyama, for example with `uv tool upgrade yyama`. Do not remove the "
            "file; yyama does not change it.",
        )
    return {key: value for key, value in data.items() if key != _SCHEMA_VERSION_KEY}


def _with_schema_version(data: dict[str, object]) -> dict[str, object]:
    """Return the data of a file with the `schema_version` key first, from version 2 on."""
    if SCHEMA_VERSION < 2:
        return data
    return {_SCHEMA_VERSION_KEY: SCHEMA_VERSION, **data}


def replace_file(source: Path, target: Path) -> None:
    """Move a finished temp file over the target, which replaces the target in one step.

    On Windows a replace fails for a moment while another process (a second command, a virus
    scanner, a sync client) has the target open, so a short failure is tried again.

    Args:
        source: The temp file. It must be in the same folder as the target.
        target: The file to replace.

    Raises:
        OSError: The replace still fails after the retries. The temp file is removed.
    """
    for attempt in range(_REPLACE_ATTEMPTS):
        try:
            source.replace(target)
            return
        except PermissionError:
            if attempt == _REPLACE_ATTEMPTS - 1:
                source.unlink(missing_ok=True)
                raise
            time.sleep(_REPLACE_DELAY)
        except OSError:
            source.unlink(missing_ok=True)
            raise


def write_text_atomic(path: Path, text: str) -> None:
    """Write a text file so that a crash never leaves it half-written.

    The text goes to a temp file in the same folder, which then replaces the file.

    Args:
        path: The file. Its folder is created when it does not exist.
        text: The new contents, written as UTF-8.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(
        "w",
        encoding="utf-8",
        newline="\n",
        dir=path.parent,
        prefix=f"{path.name}.",
        suffix=".tmp",
        delete=False,
    ) as handle:
        temp = Path(handle.name)
        try:
            handle.write(text)
            handle.flush()
            # Without fsync, a power loss after the replace can leave an empty file.
            os.fsync(handle.fileno())
        except BaseException:
            handle.close()
            temp.unlink(missing_ok=True)
            raise
    replace_file(temp, path)


@contextmanager
def _locked(path: Path, timeout: float) -> Generator[None]:
    key = path.resolve()
    held = _held_files()
    if key in held:
        raise RuntimeError(f"update() of {path} was called inside an update() of the same file.")
    path.parent.mkdir(parents=True, exist_ok=True)
    # Imported here, not at the top: `filelock` takes about 20 ms to load, and a command that
    # only reads (`list`, `ps`, `config get`) takes no lock.
    from filelock import FileLock, Timeout

    # The OS releases this lock when the process ends, so a crashed command leaves no stale
    # lock behind. The lock file itself stays; that is normal for filelock.
    lock = FileLock(f"{path}.lock", timeout=timeout)
    try:
        lock.acquire()
    except Timeout as error:
        raise YyamaError(
            f"Could not lock {path} in {timeout:g} seconds. Another yyama command is using it.",
            "Wait for it to end, then try again.",
        ) from error
    held.add(key)
    try:
        yield
    finally:
        held.discard(key)
        lock.release()


class JsonStore[T: BaseModel]:
    """A JSON record file, validated on every read and write.

    Attributes:
        path: The JSON file.
        model: The Pydantic model of the whole file.
    """

    def __init__(
        self, path: Path, model: type[T], *, lock_timeout: float = DEFAULT_LOCK_TIMEOUT
    ) -> None:
        self.path = path
        self.model = model
        self._lock_timeout = lock_timeout

    def read(self) -> T:
        """Read the file without a lock.

        A write replaces the file in one step, so a read sees the old or the new contents,
        never a mix.

        Returns:
            The contents, or the defaults of the model when the file does not exist.

        Raises:
            YyamaError: The file is not valid JSON or does not match the model.
        """
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return self.model()
        try:
            data: object = json.loads(text)
        except json.JSONDecodeError as error:
            raise YyamaError(
                f"{self.path} is not valid JSON: {error}.",
                "Fix or remove the file. yyama does not change it.",
            ) from error
        if isinstance(data, dict):
            data = _take_schema_version(self.path, cast("dict[str, object]", data))
        try:
            return self.model.model_validate(data)
        except ValidationError as error:
            raise YyamaError(
                f"{self.path} is not valid: {describe_validation_error(error)}",
                "Fix or remove the file. yyama does not change it.",
            ) from error

    def update(self, change: Callable[[T], T]) -> T:
        """Read, change and write the file under a lock.

        Args:
            change: Gets the current contents and returns the new contents. It can change the
                object that it gets and return it. When it raises, nothing is written. It must
                not call `update()` of the same file.

        Returns:
            The new contents, as written.

        Raises:
            YyamaError: The lock is not free in time, the file is not valid, or the new
                contents do not match the model.
        """
        with _locked(self.path, self._lock_timeout):
            new = change(self.read())
            try:
                # Validate again: `change` can assign values that the model refuses.
                checked = self.model.model_validate(new.model_dump(warnings=False))
            except ValidationError as error:
                raise YyamaError(
                    f"The change to {self.path} is not valid: {describe_validation_error(error)}"
                ) from error
            data = _with_schema_version(checked.model_dump(mode="json"))
            # The same text as `model_dump_json(indent=2)`, which cannot add a key.
            text = json.dumps(data, indent=2, ensure_ascii=False)
            write_text_atomic(self.path, text + "\n")
            return checked


@dataclass(frozen=True)
class Stores:
    """The three JSON record files. Profiles and the config are TOML files; see below."""

    installs: JsonStore[InstallsFile]
    models: JsonStore[ModelsFile]
    state: JsonStore[StateFile]


def open_stores(paths: Paths, *, lock_timeout: float = DEFAULT_LOCK_TIMEOUT) -> Stores:
    """Make the stores of the JSON record files.

    Args:
        paths: The locations.
        lock_timeout: Seconds that `update()` waits for a lock.
    """
    return Stores(
        installs=JsonStore(paths.installs_file, InstallsFile, lock_timeout=lock_timeout),
        models=JsonStore(paths.models_file, ModelsFile, lock_timeout=lock_timeout),
        state=JsonStore(paths.state_file, StateFile, lock_timeout=lock_timeout),
    )


# --- TOML ------------------------------------------------------------------------------------


def read_toml(path: Path) -> dict[str, object] | None:
    """Read a TOML file.

    Args:
        path: The file.

    Returns:
        The tables and values, or None when the file does not exist.

    Raises:
        YyamaError: The file is not valid TOML.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise YyamaError(f"{path} is not valid TOML: {error}.", "Fix the file.") from error


def write_toml(path: Path, data: dict[str, object]) -> None:
    """Write a TOML file atomically.

    Comments that a user wrote into the file are not kept: `tomli-w` writes only the data.

    Args:
        path: The file. Its folder is created when it does not exist.
        data: The tables and values. None is not allowed in TOML; leave such keys out.
    """
    write_text_atomic(path, tomli_w.dumps(data))


def _toml_data(model: BaseModel, exclude: set[str] | None = None) -> dict[str, object]:
    # None is "not set" and TOML has no null; a default value is left out too, so that the
    # file shows only what the user chose.
    return model.model_dump(mode="json", exclude_none=True, exclude_defaults=True, exclude=exclude)


def read_config(paths: Paths) -> Config:
    """Read `config.toml`.

    Args:
        paths: The locations.

    Returns:
        The settings, or the defaults when the file does not exist.

    Raises:
        YyamaError: The file is not valid.
    """
    data = read_toml(paths.config_file)
    if data is None:
        return Config()
    data = _take_schema_version(paths.config_file, data)
    try:
        return Config.model_validate(data)
    except ValidationError as error:
        raise YyamaError(
            f"{paths.config_file} is not valid: {describe_validation_error(error)}",
            "Fix the file, or use `yyama config unset <key>`.",
        ) from error


def update_config(
    paths: Paths,
    change: Callable[[Config], Config],
    *,
    lock_timeout: float = DEFAULT_LOCK_TIMEOUT,
) -> Config:
    """Read, change and write `config.toml` under a lock.

    Args:
        paths: The locations.
        change: Gets the current settings and returns the new settings. When it raises,
            nothing is written.
        lock_timeout: Seconds to wait for the lock.

    Returns:
        The new settings, as written.

    Raises:
        YyamaError: The lock is not free in time, or the file or the new settings are not
            valid.
    """
    with _locked(paths.config_file, lock_timeout):
        new = change(read_config(paths))
        try:
            checked = Config.model_validate(new.model_dump(warnings=False))
        except ValidationError as error:
            raise YyamaError(
                f"The new settings are not valid: {describe_validation_error(error)}"
            ) from error
        write_toml(paths.config_file, _with_schema_version(_toml_data(checked)))
        return checked


# Profile files. Only the file operations are here; the rules of profiles (in use, default
# profile) are in the profiles feature.


def list_profile_names(paths: Paths) -> list[str]:
    """List the names of the profile files, sorted.

    A `.toml` file whose name does not follow the name rule is not a profile and is skipped.

    Args:
        paths: The locations.
    """
    if not paths.profiles_dir.is_dir():
        return []
    names = [
        file.stem
        for file in paths.profiles_dir.glob("*.toml")
        if file.is_file() and is_valid_name(file.stem)
    ]
    return sorted(names, key=str.lower)


def profile_exists(paths: Paths, name: str) -> bool:
    """Return True when the profile file exists.

    Raises:
        YyamaError: The name does not follow the name rule.
    """
    return paths.profile_file(name).is_file()


def read_profile(paths: Paths, name: str) -> Profile:
    """Read one profile file.

    Args:
        paths: The locations.
        name: The profile name. It is the file name; the file does not contain it.

    Raises:
        YyamaError: The name is not valid, the file does not exist, or it is not valid.
    """
    file = paths.profile_file(name)
    data = read_toml(file)
    if data is None:
        raise YyamaError(f"There is no profile '{name}'.", "Use `yyama list` to see the profiles.")
    if "name" in data:
        raise YyamaError(
            f"{file} is not valid: name: the file name is the profile name; remove the key."
        )
    data = _take_schema_version(file, data)
    try:
        return Profile.model_validate({**data, "name": name})
    except ValidationError as error:
        raise YyamaError(
            f"{file} is not valid: {describe_validation_error(error)}", "Fix the file."
        ) from error


def write_profile(paths: Paths, profile: Profile) -> Path:
    """Write one profile file, atomically. An existing file of that name is replaced.

    Args:
        paths: The locations.
        profile: The profile. Its name is the file name.

    Returns:
        The file.
    """
    file = paths.profile_file(profile.name)
    data = profile.model_dump(mode="json", exclude_none=True, exclude={"name"})
    # Empty tables and lists add only noise to a file that people read.
    for key in ("flags", "extra_args"):
        if not data.get(key):
            data.pop(key, None)
    write_toml(file, _with_schema_version(data))
    return file


def delete_profile_file(paths: Paths, name: str) -> Path:
    """Delete one profile file.

    Args:
        paths: The locations.
        name: The profile name.

    Returns:
        The file that was deleted.

    Raises:
        YyamaError: The name is not valid, or the file does not exist.
    """
    file = paths.profile_file(name)
    try:
        file.unlink()
    except FileNotFoundError as error:
        raise YyamaError(
            f"There is no profile '{name}'.", "Use `yyama list` to see the profiles."
        ) from error
    return file


def rename_profile_file(paths: Paths, old: str, new: str) -> Path:
    """Rename one profile file. The contents do not change, because they hold no name.

    Args:
        paths: The locations.
        old: The current name.
        new: The new name.

    Returns:
        The new file.

    Raises:
        YyamaError: A name is not valid, the old file does not exist, or a file with the new
            name exists.
    """
    source = paths.profile_file(old)
    target = paths.profile_file(new)
    if not source.is_file():
        raise YyamaError(f"There is no profile '{old}'.", "Use `yyama list` to see the profiles.")
    # A rename that changes only the case is allowed: on Windows the two names are one file.
    same_file = target.exists() and source.samefile(target)
    if target.exists() and not same_file:
        raise YyamaError(f"A profile '{new}' exists already.", "Choose another name.")
    source.rename(target)
    return target
