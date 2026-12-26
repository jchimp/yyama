"""Install, list, select and remove llama.cpp installs (PRD 4.1).

These are plain functions. The CLI commands and the TUI call them. `install_llama` is safe to
run in a worker thread: it keeps no global state, and it reports progress through a callback.
"""

import os
import shutil
import stat
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from yyama.core.clock import SYSTEM_CLOCK, Clock
from yyama.core.errors import YyamaError
from yyama.core.paths import Paths
from yyama.core.process import SpawnFn, spawn_piped
from yyama.core.schemas import Backend, Config, Install, InstallsFile, RunningServer, is_valid_name
from yyama.core.store import open_stores, read_config, update_config
from yyama.installer.assets import Target, available_backends, select_assets
from yyama.server.liveness import live_servers

if TYPE_CHECKING:
    import httpx

    from yyama.installer.github import ReleaseAsset

type Phase = Literal["resolving", "downloading", "extracting", "finishing"]

type ProgressFn = Callable[[Phase, int, int], None]
"""Gets the phase, the bytes done and the bytes total.

`downloading`: bytes of all archives together. `extracting`: the bytes of the archives that are
extracted, of the same total (an archive is one step). `resolving` and `finishing`: 0 and 0.
The callback runs in the thread that calls `install_llama`."""

type LogFn = Callable[[str], None]
"""Gets one line of information for the user (not the result)."""

STALE_WORK_DIR_SECONDS = 24 * 60 * 60
"""A work folder older than this is from an install that was killed, not one that runs now."""

_RENAME_ATTEMPTS = 10
_RENAME_DELAY = 0.1
_WORK_PREFIX = ".tmp-"


def _no_log(line: str) -> None:
    del line


def _no_progress(phase: Phase, done: int, total: int) -> None:
    del phase, done, total


def _remove_tree(path: Path) -> None:
    """Delete a folder. A read-only file (some archives make them) is made writable first."""

    def make_writable_and_retry(function: Callable[[str], object], name: str, _: object) -> None:
        Path(name).chmod(stat.S_IWRITE)
        function(name)

    shutil.rmtree(path, onexc=make_writable_and_retry)


def _rename(source: Path, target: Path, clock: Clock) -> None:
    """Rename a folder, with a few retries for Windows "in use" errors.

    A virus scanner holds new .exe and .dll files open for a moment after extraction, and a
    rename of their folder fails during that time.
    """
    for attempt in range(_RENAME_ATTEMPTS):
        try:
            source.rename(target)
            return
        except PermissionError:
            if attempt == _RENAME_ATTEMPTS - 1:
                raise
            clock.sleep(_RENAME_DELAY)


@dataclass(frozen=True)
class StaleCleanup:
    """The result of `remove_stale_work_dirs`.

    Attributes:
        removed: The folders that were removed.
        warnings: One line for each folder that could not be removed.
    """

    removed: list[Path]
    warnings: list[str]


def remove_stale_work_dirs(
    installs_dir: Path, now: datetime, max_age: float = STALE_WORK_DIR_SECONDS
) -> StaleCleanup:
    """Remove the `.tmp-*` work folders that an install or a removal left behind.

    Why: when a process is killed, the `finally` that removes its work folder does not run,
    and a folder can hold hundreds of megabytes. A folder younger than `max_age` can belong to
    an install that runs now in another window, so it is kept.

    A failure does not stop the caller: on Windows a folder cannot be removed while a program
    has a file in it open.

    Args:
        installs_dir: The folder of the installs.
        now: The current time.
        max_age: The age in seconds from which a folder counts as stale.
    """
    removed: list[Path] = []
    warnings: list[str] = []
    if not installs_dir.is_dir():
        return StaleCleanup(removed, warnings)
    for entry in installs_dir.iterdir():
        if not entry.name.startswith(_WORK_PREFIX) or not entry.is_dir():
            continue
        try:
            if now.timestamp() - entry.stat().st_mtime <= max_age:
                continue
            _remove_tree(entry)
            removed.append(entry)
        except OSError as error:
            warnings.append(f"Could not remove the old work folder {entry}: {error}")
    return StaleCleanup(removed, warnings)


@dataclass(frozen=True)
class InstallResult:
    """The result of `install_llama`.

    Attributes:
        status: `installed`, or `exists` when an install with this id was there and nothing
            changed.
        install: The record.
        became_default: True when this install became `default_install`.
    """

    status: Literal["installed", "exists"]
    install: Install
    became_default: bool


def _upsert(file: InstallsFile, install: Install) -> InstallsFile:
    file.installs = [item for item in file.installs if item.id != install.id] + [install]
    return file


def install_llama(
    client: "httpx.Client",
    paths: Paths,
    *,
    tag: str | None = None,
    backend: Backend | None = None,
    force: bool = False,
    target: Target | None = None,
    env: Mapping[str, str] | None = None,
    spawn: SpawnFn = spawn_piped,
    clock: Clock = SYSTEM_CLOCK,
    on_progress: ProgressFn | None = None,
    log: LogFn | None = None,
) -> InstallResult:
    """Download one llama.cpp release build and record it.

    On any failure the data folder is as it was before: no record, no install folder, no
    downloaded file. With `force`, the old install stays in place until the new one is ready.
    The first install becomes the default install.

    Args:
        client: The HTTP client, made with `create_client()`. It sends no token itself;
            `GITHUB_TOKEN` goes only to `api.github.com`, per request.
        paths: The locations.
        tag: The release tag. None means the latest release.
        backend: The backend. None means detect: cuda, then vulkan, then cpu; metal on macOS.
        force: Replace an install that has the same id.
        target: The system. None means this system.
        env: The environment, for `GITHUB_TOKEN`. None means `os.environ`.
        spawn: Starts `nvidia-smi`. Tests give a fake.
        clock: The clock, for timestamps, waits and the age of work folders.
        on_progress: Receives `(phase, bytes done, bytes total)`. See `ProgressFn`.
        log: Receives one line of information for the user.

    Returns:
        The install, and whether it is new.

    Raises:
        YyamaError: The release or a matching build does not exist, the download or the
            extraction fails, a running server uses the install that `force` would replace,
            or the install folder cannot be replaced.
    """
    # The download, the archive code and `httpx` are imported here, not at the top: `llama
    # list`, `use`, `rm` and the TUI import this module, and only an install needs them.
    from yyama.installer.download import download_asset, has_sha256_digest
    from yyama.installer.extract import extract_archive, find_server
    from yyama.installer.github import resolve_release
    from yyama.installer.target import NvidiaInfo, choose_backend, detect_target, probe_nvidia

    say = log or _no_log
    progress = on_progress or _no_progress
    system = target or detect_target()
    stores = open_stores(paths)

    progress("resolving", 0, 0)
    resolved = resolve_release(client, tag, env=env)
    release = resolved.release
    release_tag = release.tag_name
    if resolved.pointed_from is not None:
        say(
            f"Release {resolved.pointed_from} has no binaries. "
            f"It points to build {release_tag}, which is used."
        )
    elif tag is None:
        say(f"Latest release: {release_tag}.")

    # The driver's CUDA version is needed to pick between CUDA builds, also when the user asked
    # for CUDA and nothing is detected.
    nvidia = NvidiaInfo(present=False)
    if system.os != "macos" and backend in (None, "cuda"):
        nvidia = probe_nvidia(spawn)
    chosen = backend
    if chosen is None:
        choice = choose_backend(system, nvidia, available_backends(release.assets, system))
        chosen = choice.backend
        say(f"Detected backend: {chosen}. {choice.reason}")

    selection = select_assets(release.assets, system, chosen, nvidia.driver_cuda)
    if selection.cuda is not None:
        driver = (
            "driver version not known"
            if nvidia.driver_cuda is None
            else f"driver supports up to {nvidia.driver_cuda}"
        )
        say(f"CUDA build: {selection.cuda} ({driver}).")
    if selection.note is not None:
        say(f"Warning: {selection.note}")

    install_id = f"{release_tag}-{chosen}"
    if not is_valid_name(install_id):
        raise YyamaError(f"Release tag '{release_tag}' cannot be used as an install name.")
    current = next((i for i in stores.installs.read().installs if i.id == install_id), None)
    if current is not None and not force:
        return InstallResult("exists", current, became_default=False)
    # Checked here, before the download, so the user does not wait for a refusal. Windows
    # refuses the rename of a folder with a running program anyway. Linux does not: the server
    # would run on from the deleted folder, and yyama would drop its record, because the path
    # of its program is no longer the path of the install.
    _refuse_install_in_use(install_id, servers_using_install(paths, install_id))

    paths.installs_dir.mkdir(parents=True, exist_ok=True)
    cleanup = remove_stale_work_dirs(paths.installs_dir, clock.now())
    for folder in cleanup.removed:
        say(f"Removed the old work folder {folder}.")
    for warning in cleanup.warnings:
        say(f"Warning: {warning}")

    install_dir = paths.install_dir(install_id)
    # Inside the installs folder, so the final move is a rename on the same volume. The name
    # starts with '.', which an install id cannot, so it never collides with an install. The
    # random part keeps two installs of the same id (two threads) apart.
    work_dir = (
        paths.installs_dir / f"{_WORK_PREFIX}{install_id}-{os.getpid()}-{uuid.uuid4().hex[:6]}"
    )
    stage_dir = work_dir / "files"
    old_dir = work_dir / "old"
    work_dir.mkdir(parents=True)

    try:
        assets: list[ReleaseAsset] = [selection.main]
        if selection.runtime is not None:
            assets.append(selection.runtime)
        total = sum(asset.size for asset in assets)
        finished = 0
        for number, asset in enumerate(assets, start=1):
            # With two archives the order is: download 1, extract 1, download 2, extract 2.
            # The step lines say which one runs; the byte counts of `progress` are of the
            # whole install. Free space matters: one archive at a time is on disk.
            step = f" {number} of {len(assets)}" if len(assets) > 1 else ""
            say(f"Downloading{step}: {asset.name} ({asset.size / (1024 * 1024):.1f} MB).")
            archive = work_dir / asset.name
            base = finished

            def report(received: int, base: int = base) -> None:
                progress("downloading", base + received, total)

            download_asset(client, asset, archive, clock=clock, on_bytes=report)
            if not has_sha256_digest(asset):
                # The user must not think that the content was verified.
                say(
                    f"Warning: the release gives no SHA-256 digest for {asset.name}. "
                    "Only its size was checked."
                )
            say(f"Extracting{step}: {asset.name}.")
            extract_archive(archive, stage_dir)
            # The archive can be hundreds of megabytes. Free the space before the next one.
            archive.unlink()
            finished += asset.size
            progress("extracting", finished, total)

        progress("finishing", 0, 0)
        server_path = find_server(stage_dir, system)
        if server_path is None:
            raise YyamaError(f"The build {selection.main.name} has no llama-server program.")
        install = Install(
            id=install_id,
            tag=release_tag,
            backend=chosen,
            server_path=server_path,
            installed_at=clock.now(),
        )

        # A folder can be there without a record (after a crash) or with one (--force). It is
        # moved away, not deleted, so it can be put back when a later step fails.
        had_old = install_dir.exists()
        if had_old:
            # Again: a download takes minutes, and a server can start in that time.
            _refuse_install_in_use(install_id, servers_using_install(paths, install_id))
            try:
                _rename(install_dir, old_dir, clock)
            except OSError as error:
                raise YyamaError(
                    f"Could not replace {install_dir}: {error}",
                    "Stop any server that runs from it, then try again.",
                ) from error
        try:
            _rename(stage_dir, install_dir, clock)
            stores.installs.update(lambda file: _upsert(file, install))
        except BaseException:
            if install_dir.exists():
                _remove_tree(install_dir)
            if had_old:
                _rename(old_dir, install_dir, clock)
            raise

        became_default = False

        def make_default(config: Config) -> Config:
            nonlocal became_default
            if config.default_install is None:
                config.default_install = install_id
                became_default = True
            return config

        update_config(paths, make_default)
        return InstallResult("installed", install, became_default)
    finally:
        # A failure here leaves a `.tmp-` folder. The next install removes it when it is old.
        shutil.rmtree(work_dir, ignore_errors=True)


@dataclass(frozen=True)
class InstallList:
    """The recorded installs and the default.

    Attributes:
        installs: The installs, oldest first.
        default_install: The id of the default install, or None.
    """

    installs: list[Install]
    default_install: str | None


def list_installs(paths: Paths) -> InstallList:
    """List the recorded installs, oldest first, and the id of the default.

    Args:
        paths: The locations.
    """
    installs = open_stores(paths).installs.read().installs
    ordered = sorted(installs, key=lambda item: item.installed_at)
    return InstallList(ordered, read_config(paths).default_install)


def _require_install(paths: Paths, install_id: str) -> Install:
    installs = open_stores(paths).installs.read().installs
    for install in installs:
        if install.id == install_id:
            return install
    known = ", ".join(item.id for item in installs)
    raise YyamaError(
        f"No llama.cpp install has the id '{install_id}'.",
        f"Installed: {known}." if known else "Nothing is installed. Use `yyama llama install`.",
    )


def set_default_install(paths: Paths, install_id: str) -> Install:
    """Make an install the default for profiles that name none.

    Args:
        paths: The locations.
        install_id: The install id.

    Raises:
        YyamaError: No install has the id.
    """
    install = _require_install(paths, install_id)

    def change(config: Config) -> Config:
        config.default_install = install_id
        return config

    update_config(paths, change)
    return install


@dataclass(frozen=True)
class RemoveResult:
    """The result of `remove_install`.

    Attributes:
        install: The record that was (or would be) removed.
        dir: The folder of the install.
        dir_exists: False when the folder was already gone and only the record is removed.
        was_default: True when the install is the default, so the default is cleared.
        dry_run: True when nothing was changed.
    """

    install: Install
    dir: Path
    dir_exists: bool
    was_default: bool
    dry_run: bool


def _refuse_install_in_use(install_id: str, users: Sequence[RunningServer]) -> None:
    if users:
        names = ", ".join(server.name for server in users)
        raise YyamaError(
            f"Install '{install_id}' is used by a running server: {names}.",
            "Stop it with `yyama stop <name>`, then try again.",
        )


def servers_using_install(paths: Paths, install_id: str) -> list[RunningServer]:
    """List the live servers that run from an install.

    The records of servers whose process ended are removed on the way.

    Args:
        paths: The locations.
        install_id: The install id.
    """
    servers = live_servers(paths)
    return [server for server in servers if server.install == install_id]


def remove_install(
    paths: Paths,
    install_id: str,
    *,
    dry_run: bool = False,
    running_servers: Callable[[], Sequence[RunningServer]] | None = None,
    clock: Clock = SYSTEM_CLOCK,
) -> RemoveResult:
    """Remove an install: its folder, its record and, when it is the default, the default.

    Args:
        paths: The locations.
        install_id: The install id.
        dry_run: Report the effect and change nothing. The "in use" check still runs.
        running_servers: Gives the servers that run now. None: `live_servers`, which drops
            the records of servers whose process ended.
        clock: Used for the waits of a rename.

    Raises:
        YyamaError: No install has the id, a server uses it, or the folder cannot be removed.
    """
    install = _require_install(paths, install_id)
    if running_servers is None:
        users = servers_using_install(paths, install_id)
    else:
        users = [server for server in running_servers() if server.install == install_id]
    _refuse_install_in_use(install_id, users)
    folder = paths.install_dir(install_id)
    dir_exists = folder.exists()
    was_default = read_config(paths).default_install == install_id
    if dry_run:
        return RemoveResult(install, folder, dir_exists, was_default, dry_run=True)

    # Rename first: it is one step that fails as a whole when Windows has a file of the
    # install open (a running server). A recursive delete could stop half way and leave a
    # broken install that still has a record.
    trash = (
        paths.installs_dir / f"{_WORK_PREFIX}rm-{install_id}-{os.getpid()}-{uuid.uuid4().hex[:6]}"
    )
    if dir_exists:
        try:
            _rename(folder, trash, clock)
        except OSError as error:
            raise YyamaError(
                f"Could not remove {folder}: {error}",
                "Stop any program that runs from it, then try again.",
            ) from error

    def drop(file: InstallsFile) -> InstallsFile:
        file.installs = [item for item in file.installs if item.id != install_id]
        return file

    open_stores(paths).installs.update(drop)

    def clear_default(config: Config) -> Config:
        if config.default_install == install_id:
            config.default_install = None
        return config

    update_config(paths, clear_default)
    # The record is gone; a leftover trash folder is only wasted space, and the next install
    # removes it when it is old.
    shutil.rmtree(trash, ignore_errors=True)
    return RemoveResult(install, folder, dir_exists, was_default, dry_run=False)
