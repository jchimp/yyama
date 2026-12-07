"""Move the files of the records to a new installs folder or models folder (PRD 4.7).

The order makes a failure safe:

1. Copy each file to the new folder, and check its size.
2. Write the folder setting to `config.toml`.
3. Delete the original files.

Until step 2 the setting names the old folder and the old files are complete, so a failure
or a cancel leaves a system that works. Files that step 1 has copied stay in the new folder:
the next run finds them there with the same size and does not copy them again.

When the two folders are on the same drive, step 1 is a rename (no copy, no second set of
bytes) and step 3 has nothing to do. A failure then renames the files back.

Records hold paths relative to the folder and profiles name an alias, so no record and no
profile changes.
"""

import os
import shutil
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Literal

from yyama.config.keys import FolderKey
from yyama.config.settings import SettingChange, current_folder, resolve_folder, store_folder
from yyama.core.errors import YyamaError
from yyama.core.paths import load_paths, to_record_path
from yyama.core.schemas import RunningServer
from yyama.core.store import open_stores
from yyama.files.display import format_size
from yyama.files.records import split_parts
from yyama.server.liveness import live_servers

type ItemState = Literal["move", "present", "conflict"]

COPY_CHUNK_BYTES = 4 * 1024 * 1024
TEMP_SUFFIX = ".yyama-move"
"""End of the name of a file while it is copied. It gets its real name when it is complete."""

_KEPT = (
    "The setting was not changed, and the original files are complete. Files that were copied "
    "already stay in the new folder; the same command continues from there."
)


class MoveCancelledError(YyamaError):
    """The user stopped the move before the setting changed."""

    def __init__(self) -> None:
        super().__init__("The move was cancelled.", _KEPT)


@dataclass(frozen=True)
class MoveItem:
    """One file (or one symbolic link) of a record.

    Attributes:
        relative: The path below the folder, with `/`.
        source: Where it is now.
        target: Where it goes.
        size_bytes: Its size. 0 for a link.
        state: `move`: the target does not exist. `present`: the target exists with the same
            size (or is the same link), so only the original is deleted. `conflict`: the
            target exists and is different.
    """

    relative: str
    source: Path
    target: Path
    size_bytes: int
    state: ItemState


@dataclass(frozen=True)
class MovePlan:
    """What a move does. Make it with `plan_move`; nothing has changed yet.

    Attributes:
        key: `installs_dir` or `models_dir`.
        source_dir: The folder now.
        target_dir: The new folder.
        to_default: True when the new folder is the default one (`config unset`).
        items: The files of the records that are in `source_dir`.
        missing_records: Records whose file or folder is not in `source_dir`. Nothing moves
            for them.
        other_files: Files (models) or entries (installs) in `source_dir` that no record
            names. They stay.
        same_drive: True when a rename can move the files.
        blocking_servers: Running servers of yyama that use a file of `items`.
    """

    key: FolderKey
    source_dir: Path
    target_dir: Path
    to_default: bool
    items: tuple[MoveItem, ...]
    missing_records: int
    other_files: int
    same_drive: bool
    blocking_servers: tuple[RunningServer, ...]

    def with_state(self, state: ItemState) -> list[MoveItem]:
        """Return the items that have one state."""
        return [item for item in self.items if item.state == state]

    @property
    def bytes_to_move(self) -> int:
        """Sum of the sizes of the files that go to the new folder."""
        return sum(item.size_bytes for item in self.with_state("move"))


@dataclass(frozen=True)
class MoveProgress:
    """A progress report of `execute_move`, in bytes of all files together."""

    file: str
    file_index: int
    file_count: int
    done_bytes: int
    total_bytes: int


type ProgressFn = Callable[[MoveProgress], None]


@dataclass(frozen=True)
class MoveResult:
    """The result of `execute_move`.

    Attributes:
        change: The setting after the move, with the records that still have no file.
        moved: Files that went to the new folder.
        moved_bytes: Their size.
        already_present: Files that were in the new folder already.
        not_deleted: Original files that could not be deleted. The move is complete; the
            user deletes them.
    """

    change: SettingChange
    moved: int
    moved_bytes: int
    already_present: int
    not_deleted: tuple[Path, ...]


# --- Plan ------------------------------------------------------------------------------------


def _tree(folder: Path) -> list[Path]:
    """List the files and links below a folder. A link to a folder is an entry, not a folder."""
    found: list[Path] = []
    for root, _, names in folder.walk():
        found.extend(root / name for name in names)
    return sorted(found)


def _state(source: Path, target: Path) -> tuple[ItemState, int]:
    if source.is_symlink():
        if not target.is_symlink():
            return ("conflict" if target.exists() else "move"), 0
        return ("present" if target.readlink() == source.readlink() else "conflict"), 0
    size = source.stat().st_size
    if target.is_symlink() or target.is_dir():
        return "conflict", size
    if target.is_file():
        return ("present" if target.stat().st_size == size else "conflict"), size
    return "move", size


def _device(folder: Path) -> int:
    # A dry run does not create the new folder: the folder above it is on the same drive.
    for candidate in (folder, *folder.parents):
        if candidate.exists():
            return candidate.stat().st_dev
    raise YyamaError(f"The drive of {folder} was not found.")


def _is_inside(parent: Path, child: Path) -> bool:
    return parent in child.parents


def plan_move(
    home: Path,
    key: FolderKey,
    value: str | None,
    cwd: Path,
    *,
    create: bool = True,
    running_servers: Callable[[], Sequence[RunningServer]] | None = None,
) -> MovePlan:
    """Find what a move to a new folder does. It moves nothing.

    Only the files of the records move: for `models_dir` each GGUF file with all its parts,
    for `installs_dir` everything in the folder of each install.

    Args:
        home: The data folder.
        key: `installs_dir` or `models_dir`.
        value: The new folder as typed. None is the default folder.
        cwd: The folder that a relative path is resolved from.
        create: Create the new folder and prove that it can be written to. False for a dry
            run.
        running_servers: Gives the servers that run now. None: `live_servers`.

    Raises:
        YyamaError: The new folder cannot be used (see `resolve_folder`), it is the folder
            of now, or one of the two is inside the other.
    """
    source_dir = current_folder(home, key).resolve()
    target_dir = resolve_folder(home, key, value, cwd, create=create)
    if target_dir == source_dir:
        raise YyamaError(f"{target_dir} is the {key} folder already.", "There is nothing to move.")
    if _is_inside(source_dir, target_dir) or _is_inside(target_dir, source_dir):
        raise YyamaError(
            f"Refused: {target_dir} and {source_dir} are inside each other.",
            "Move to a folder that is not in the old one and not above it.",
        )
    paths = load_paths(home)
    stores = open_stores(paths)
    sources: dict[str, Path] = {}
    missing = 0
    # Aliases (models) or install ids of the records that have files in the old folder.
    used: set[str] = set()
    if key == "models_dir":
        for model in stores.models.read().models:
            first = source_dir / PurePosixPath(model.file)
            if not first.is_file():
                missing += 1
                continue
            used.add(model.alias)
            for part in split_parts(first):
                sources[to_record_path(source_dir, part)] = part
        known = set(sources.values())
        other = sum(1 for path in _tree(source_dir) if path not in known)
    else:
        ids = [item.id for item in stores.installs.read().installs]
        for install_id in ids:
            folder = source_dir / install_id
            if not folder.is_dir():
                missing += 1
                continue
            used.add(install_id)
            for path in _tree(folder):
                sources[to_record_path(source_dir, path)] = path
        entries = list(source_dir.iterdir()) if source_dir.is_dir() else []
        other = sum(1 for entry in entries if entry.name not in ids)
    items: list[MoveItem] = []
    for relative in sorted(sources):
        target = target_dir / PurePosixPath(relative)
        state, size = _state(sources[relative], target)
        items.append(MoveItem(relative, sources[relative], target, size, state))
    servers = live_servers(paths) if running_servers is None else running_servers()
    if key == "models_dir":
        blocking = [
            server for server in servers if used & {server.model, server.mmproj, server.draft_model}
        ]
    else:
        blocking = [server for server in servers if server.install in used]
    return MovePlan(
        key=key,
        source_dir=source_dir,
        target_dir=target_dir,
        to_default=value is None,
        items=tuple(items),
        missing_records=missing,
        other_files=other,
        same_drive=_device(source_dir) == _device(target_dir),
        blocking_servers=tuple(blocking),
    )


def describe_plan(plan: MovePlan) -> list[str]:
    """Return the plan as lines of text, for the question before the move.

    Args:
        plan: The plan.
    """
    to_move = plan.with_state("move")
    present = plan.with_state("present")
    kind = "GGUF files" if plan.key == "models_dir" else "files of the installs"
    lines = [
        f"Move {len(to_move)} {kind} ({format_size(plan.bytes_to_move)}) "
        f"from {plan.source_dir} to {plan.target_dir}."
    ]
    if present:
        lines.append(
            f"{len(present)} files are in the new folder already, with the same size: they "
            "are not copied, and the originals are deleted."
        )
    if plan.missing_records:
        lines.append(
            f"{plan.missing_records} records have no file in the old folder: nothing moves "
            "for them."
        )
    if plan.other_files:
        what = "files" if plan.key == "models_dir" else "entries"
        lines.append(
            f"{plan.other_files} other {what} in the old folder are not in the records and "
            "stay there."
        )
    return lines


def check_move(plan: MovePlan, *, free_bytes: Callable[[Path], int] | None = None) -> None:
    """Refuse a move that cannot be done safely. `execute_move` calls it too.

    Args:
        plan: The plan.
        free_bytes: Gives the free bytes of the drive of a folder. None for the real drive.

    Raises:
        YyamaError: A file exists in the new folder with another size, a running server
            uses a file, or the drive of the new folder has too little free space.
    """
    conflicts = plan.with_state("conflict")
    if conflicts:
        names = ", ".join(item.relative for item in conflicts[:5])
        more = f" and {len(conflicts) - 5} more" if len(conflicts) > 5 else ""
        raise YyamaError(
            f"{len(conflicts)} files exist in {plan.target_dir} already and are different: "
            f"{names}{more}.",
            "Nothing was moved. Delete or rename one of the two files of each pair, then "
            "try again.",
        )
    if plan.blocking_servers:
        names = ", ".join(f"'{server.name}' (PID {server.pid})" for server in plan.blocking_servers)
        raise YyamaError(
            f"Running servers use files of the old folder: {names}.",
            "Nothing was moved. Stop them with `yyama stop <name>`, then try again.",
        )
    if plan.same_drive or plan.bytes_to_move == 0:
        return
    if free_bytes is None:
        free = shutil.disk_usage(_existing(plan.target_dir)).free
    else:
        free = free_bytes(plan.target_dir)
    if free < plan.bytes_to_move:
        raise YyamaError(
            f"The drive of {plan.target_dir} has {format_size(free)} free, and the files "
            f"need {format_size(plan.bytes_to_move)}.",
            "Nothing was moved. Free some space, or use another folder.",
        )


def _existing(folder: Path) -> Path:
    for candidate in (folder, *folder.parents):
        if candidate.exists():
            return candidate
    return folder


# --- Move ------------------------------------------------------------------------------------


def _copy_file(item: MoveItem, on_bytes: Callable[[int], None], cancel: threading.Event) -> None:
    """Copy one file under a temporary name, check its size, then give it its name."""
    temp = item.target.with_name(item.target.name + TEMP_SUFFIX)
    try:
        if item.source.is_symlink():
            temp.unlink(missing_ok=True)
            temp.symlink_to(item.source.readlink())
        else:
            with item.source.open("rb") as source, temp.open("wb") as target:
                while chunk := source.read(COPY_CHUNK_BYTES):
                    if cancel.is_set():
                        raise MoveCancelledError
                    target.write(chunk)
                    on_bytes(len(chunk))
                # On the disk before the original is deleted, not only in the system cache.
                target.flush()
                os.fsync(target.fileno())
            # The original is deleted later: its copy must be the whole file.
            copied = temp.stat().st_size
            if copied != item.size_bytes:
                raise YyamaError(
                    f"The copy of {item.source} has {copied} bytes, and the file had "
                    f"{item.size_bytes}.",
                    f"The file changed during the move, or the drive has a problem. {_KEPT}",
                )
            # The program of an install must stay executable on Linux.
            shutil.copystat(item.source, temp)
        temp.replace(item.target)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


def _rename_back(renamed: list[MoveItem]) -> None:
    failed: list[str] = []
    for item in reversed(renamed):
        try:
            item.target.replace(item.source)
        except OSError:
            failed.append(item.relative)
    if failed:
        raise YyamaError(
            f"The move failed, and {len(failed)} files could not be put back: "
            f"{', '.join(failed[:5])}.",
            "They are in the new folder. Move them back by hand, or run the same command again.",
        )


def _delete_originals(plan: MovePlan, items: Sequence[MoveItem]) -> tuple[Path, ...]:
    not_deleted: list[Path] = []
    for item in items:
        try:
            item.source.unlink(missing_ok=True)
        except OSError:
            not_deleted.append(item.source)
    # The folders that the files were in, deepest first; a folder with other files stays.
    folders = {
        parent
        for item in plan.items
        for parent in item.source.parents
        if plan.source_dir in parent.parents
    }
    for folder in sorted(folders, key=lambda path: len(path.parts), reverse=True):
        try:
            folder.rmdir()
        except OSError:
            continue
    return tuple(not_deleted)


def execute_move(
    home: Path,
    plan: MovePlan,
    *,
    on_progress: ProgressFn | None = None,
    cancel: threading.Event | None = None,
    free_bytes: Callable[[Path], int] | None = None,
) -> MoveResult:
    """Move the files of a plan, then write the folder setting.

    The function blocks. It is safe in a worker thread: `on_progress` is called in that
    thread. Make the plan with `create=True` shortly before the call; a plan is not checked
    against the disk again, except that each file is opened.

    Args:
        home: The data folder.
        plan: The plan, from `plan_move`.
        on_progress: Gets a report at the start of each file and after each block of bytes.
        cancel: Set it to stop. A stop is possible until the setting is written.
        free_bytes: See `check_move`.

    Raises:
        MoveCancelledError: `cancel` was set. The setting did not change.
        YyamaError: `check_move` refused, a file could not be copied or renamed, or
            `config.toml` could not be written. The setting did not change.
    """
    check_move(plan, free_bytes=free_bytes)
    cancel = cancel if cancel is not None else threading.Event()
    to_move = plan.with_state("move")
    total = plan.bytes_to_move
    done = 0
    renamed: list[MoveItem] = []

    def report(item: MoveItem, index: int) -> None:
        if on_progress is not None:
            on_progress(MoveProgress(item.relative, index, len(to_move), done, total))

    try:
        for index, item in enumerate(to_move, start=1):
            if cancel.is_set():
                raise MoveCancelledError
            report(item, index)
            try:
                item.target.parent.mkdir(parents=True, exist_ok=True)
                if plan.same_drive:
                    item.source.replace(item.target)
                    renamed.append(item)
                    done += item.size_bytes
                else:

                    def add(count: int, item: MoveItem = item, index: int = index) -> None:
                        nonlocal done
                        done += count
                        report(item, index)

                    _copy_file(item, add, cancel)
            except OSError as error:
                raise YyamaError(
                    f"Cannot move {item.source} to {item.target}: {error.strerror or error}.",
                    _KEPT if not plan.same_drive else "The setting was not changed.",
                ) from error
            report(item, index)
        change = store_folder(home, plan.key, plan.target_dir, is_default=plan.to_default)
    except BaseException:
        # A rename took the files out of the folder that the setting still names.
        _rename_back(renamed)
        raise
    originals = (
        plan.with_state("present") if plan.same_drive else [*to_move, *plan.with_state("present")]
    )
    not_deleted = _delete_originals(plan, originals)
    return MoveResult(
        change=change,
        moved=len(to_move),
        moved_bytes=total,
        already_present=len(plan.with_state("present")),
        not_deleted=not_deleted,
    )
