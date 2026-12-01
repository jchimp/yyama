"""The records of the GGUF files (`models.json`): register, look up, list, rename, remove.

These are the plain functions that the commands, the Hugging Face feature, the profiles
feature and the TUI call. They take a `Paths` object (from `core.paths.load_paths()`) and
change `models.json` only through the locked store. Only `scan` (in `yyama.files.scan`) looks
for files that have no record; the functions here do not.

Errors that the user can fix raise `YyamaError`.
"""

import contextlib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Literal

from yyama.core.clock import SYSTEM_CLOCK, Clock
from yyama.core.errors import YyamaError
from yyama.core.model_files import is_projector_file
from yyama.core.paths import Paths
from yyama.core.schemas import ModelFile, ModelsFile, ModelSource, check_name
from yyama.core.store import open_stores
from yyama.files.aliases import GGUF_EXTENSION, PART_PATTERN, derive_alias, unique_alias
from yyama.files.gguf_meta import GgufMetadata, read_gguf_metadata_or_warn
from yyama.files.usage import FileUsage, ensure_not_in_use, find_users

type FileStatus = Literal["ok", "file missing"]

STATUS_OK: FileStatus = "ok"
STATUS_MISSING: FileStatus = "file missing"
"""The record exists, but its file was not found. It is kept: a drive can be away for a
moment, and the alias and the source cannot be made again from the file."""


@dataclass(frozen=True)
class ModelEntry:
    """A record, with where its file is and whether the file is there."""

    model: ModelFile
    path: Path
    """Absolute path of the file (the first part, for a model in parts)."""
    status: FileStatus

    @property
    def missing(self) -> bool:
        """True when the file was not found."""
        return self.status == STATUS_MISSING


@dataclass(frozen=True)
class RegisterResult:
    """The result of `register_file`."""

    model: ModelFile
    """The record as stored."""
    warnings: tuple[str, ...]
    """For the caller to show, for example a file whose metadata could not be read."""


@dataclass(frozen=True)
class RenameResult:
    """The result of `rename_model`."""

    model: ModelFile
    """The record with its new alias."""
    old_alias: str
    still_named_by: FileUsage
    """The profiles and running servers that still name the OLD alias. A rename does not
    change profiles (as in the reference application), so a profile in the list now points at
    nothing until the user edits it."""


@dataclass(frozen=True)
class RemovalFile:
    """One file that a removal deletes."""

    path: Path
    size_bytes: int


@dataclass(frozen=True)
class RemovalPlan:
    """What `remove_model` deletes for one record."""

    model: ModelFile
    files: tuple[RemovalFile, ...]
    """Every file: all parts of a model in parts. Empty for a record whose file is missing."""

    @property
    def total_bytes(self) -> int:
        """Sum of the sizes of the files."""
        return sum(file.size_bytes for file in self.files)


def list_models(paths: Paths) -> list[ModelEntry]:
    """List the records, sorted by alias, each with its status.

    A record whose file is not found is in the list with the status `file missing`. This
    reads `models.json` and checks each file; it does not look for new files (see `scan`).

    Args:
        paths: The locations.
    """
    models = open_stores(paths).models.read().models
    return [_entry(paths, model) for model in sorted(models, key=lambda m: m.alias.lower())]


def get_model(paths: Paths, ref: str) -> ModelEntry:
    """Find one record by alias.

    The match is exact first, then ignores case. As in the reference application, a file
    path (relative to the models folder, or absolute) and a bare file name also match.

    Args:
        paths: The locations.
        ref: An alias.

    Raises:
        YyamaError: No record matches. The hint lists the known aliases.
    """
    models = open_stores(paths).models.read().models
    return _entry(paths, _find(paths, models, ref))


def register_file(
    paths: Paths,
    file: Path | str,
    *,
    clock: Clock = SYSTEM_CLOCK,
    alias: str | None = None,
    source: ModelSource | None = None,
    mmproj: str | None = None,
) -> RegisterResult:
    """Add a record for a GGUF file that is in the models folder.

    The Hugging Face feature calls this after a download. When the file has a record already
    (a scan saw it first), that record is updated: it keeps its alias, its time of adding,
    and (when the argument is None) its source and projector link. The metadata is read
    again.

    The metadata is read from the file with `gguf`. A file that cannot be parsed still gets
    a record, without metadata, and a warning in the result.

    Args:
        paths: The locations.
        file: The GGUF file: a path relative to the models folder, or an absolute path inside
            it. For a model in parts, the first part (`-00001-of-...`).
        clock: Gives the time of adding.
        alias: The alias. None derives it from the file name (`derive_alias`) and makes it
            unique (`unique_alias`).
        source: Where the file came from. None keeps the source that the record has.
        mmproj: Alias of the projector that was pulled with this model. None keeps the link
            that the record has.

    Returns:
        The record and the warnings.

    Raises:
        YyamaError: The file is outside the models folder, does not exist, is not `.gguf`, or
            is a later part of a model in parts; or the alias is not valid or is used by
            another record.
    """
    record_path, absolute = _locate(paths, file)
    parts = split_parts(absolute)
    size = sum(part.stat().st_size for part in parts)
    warnings: list[str] = []
    expected = _expected_parts(absolute)
    if expected is not None and len(parts) != expected:
        warnings.append(f"{record_path} has {len(parts)} of {expected} parts. It will not load.")
    if alias is not None:
        check_name(alias, "alias")
    if mmproj is not None:
        check_name(mmproj, "projector alias")
    # Read before the lock: this is the slow part, and it needs no record.
    metadata, warning = read_gguf_metadata_or_warn(absolute)
    if warning is not None:
        warnings.append(warning)
    stored: list[ModelFile] = []

    def change(current: ModelsFile) -> ModelsFile:
        existing = next((m for m in current.models if m.file == record_path), None)
        others = [m for m in current.models if m is not existing]
        if alias is not None:
            _check_free(alias, others)
            chosen = alias
        elif existing is not None:
            chosen = existing.alias
        else:
            chosen = unique_alias(derive_alias(record_path), (m.alias for m in others))
        record = build_record(
            alias=chosen,
            file=record_path,
            size_bytes=size,
            added_at=existing.added_at if existing is not None else clock.now(),
            metadata=metadata,
            source=source if source is not None else (existing.source if existing else None),
            mmproj=mmproj if mmproj is not None else (existing.mmproj if existing else None),
        )
        stored.append(record)
        # In place, so that a record that is registered again keeps its position.
        if existing is None:
            current.models.append(record)
        else:
            current.models[current.models.index(existing)] = record
        return current

    open_stores(paths).models.update(change)
    return RegisterResult(stored[-1], tuple(warnings))


def rename_model(paths: Paths, ref: str, new_alias: str) -> RenameResult:
    """Change the alias of a record. The file on the disk is not renamed.

    As in the reference application, profiles that name the old alias are NOT changed, and a
    running server is not stopped. The result lists them (`still_named_by`), so that the
    caller can tell the user. The links of other records to this one as their projector
    (`ModelFile.mmproj`) are in the same file, so they follow the rename.

    Changing only the case of the alias is allowed.

    Args:
        paths: The locations.
        ref: The current alias.
        new_alias: The new alias. It must follow the name rule and not be used by another
            record (case is ignored).

    Raises:
        YyamaError: No record matches, or the new alias is not valid or is in use.
    """
    check_name(new_alias, "alias")
    renamed: list[tuple[ModelFile, str]] = []

    def change(current: ModelsFile) -> ModelsFile:
        model = _find(paths, current.models, ref)
        _check_free(new_alias, [m for m in current.models if m is not model])
        old = model.alias
        for other in current.models:
            if other.mmproj == old:
                other.mmproj = new_alias
        model.alias = new_alias
        renamed.append((model, old))
        return current

    open_stores(paths).models.update(change)
    model, old = renamed[-1]
    return RenameResult(model, old, find_users(paths, old))


def plan_removal(paths: Paths, ref: str) -> RemovalPlan:
    """List what `remove_model` deletes, and delete nothing.

    Args:
        paths: The locations.
        ref: An alias.

    Raises:
        YyamaError: No record matches, or a file is in a folder that is outside the models
            folder (a link that leaves it).
    """
    entry = get_model(paths, ref)
    if entry.missing:
        # No file to delete, and its folder can be away too, so no path is checked.
        return RemovalPlan(entry.model, ())
    files: list[RemovalFile] = []
    real_root = paths.models_dir.resolve()
    for part in split_parts(entry.path):
        # resolve(): a subfolder can be a link to a folder outside the models folder, and a
        # delete must never leave the models folder.
        if not part.parent.resolve().is_relative_to(real_root):
            raise YyamaError(
                f"Refused: {part} is in a folder outside {paths.models_dir}.",
                "yyama deletes only files inside the models folder.",
            )
        files.append(RemovalFile(part, part.stat().st_size))
    return RemovalPlan(entry.model, tuple(files))


def remove_model(paths: Paths, ref: str) -> RemovalPlan:
    """Delete the file (all parts of a model in parts) and the record.

    A record whose file is missing is removed without error. A file that is a link is
    unlinked; its target is not touched. The record goes last: when a delete fails, the record
    stays and `rm` can run again. The links of other records to this one as their projector
    are removed.

    The caller asks the user first (`core.console.confirm`).

    Args:
        paths: The locations.
        ref: An alias.

    Returns:
        What was deleted.

    Raises:
        YyamaError: No record matches; a profile or a running server names the alias (the
            message names each one, see `yyama.files.usage`); or a file cannot be deleted.
    """
    plan = plan_removal(paths, ref)
    ensure_not_in_use(paths, plan.model.alias, "delete")
    for file in plan.files:
        try:
            file.path.unlink(missing_ok=True)
        except OSError as error:
            raise YyamaError(
                f"Cannot delete {file.path}: {error.strerror or error}.",
                "Close the program that uses the file. The record was kept.",
            ) from error

    def change(current: ModelsFile) -> ModelsFile:
        current.models = [m for m in current.models if m.file != plan.model.file]
        for other in current.models:
            # A link to a removed projector would make every new profile of the model fail.
            if other.mmproj == plan.model.alias:
                other.mmproj = None
        return current

    open_stores(paths).models.update(change)
    return plan


def missing_file_error(entry: ModelEntry) -> YyamaError:
    """Make the error for a use of a record whose file is missing.

    It names the path, so that the user sees which drive or link is away, and the command
    that removes the record.

    Args:
        entry: An entry with the status `file missing`.
    """
    return YyamaError(
        f"The file of '{entry.model.alias}' was not found: {entry.path}.",
        "Put the file back (or connect its drive), download it again with `yyama pull`, "
        f"or remove the record with `yyama files rm {entry.model.alias}`.",
    )


def split_parts(first: Path) -> list[Path]:
    """List the files of one model on the disk: all parts of a model in parts.

    Args:
        first: The file of the record (the first part, for a model in parts).

    Returns:
        The parts that exist, in part order. `[first]` for a file that is not in parts.
    """
    match = PART_PATTERN.match(first.name)
    if match is None:
        return [first]
    stem = match.group("stem").lower()
    total = match.group("total")
    numbered: dict[int, Path] = {}
    for sibling in first.parent.iterdir():
        other = PART_PATTERN.match(sibling.name)
        if (
            other is not None
            and other.group("stem").lower() == stem
            and other.group("total") == total
            and sibling.is_file()
        ):
            numbered[int(other.group("number"))] = sibling
    return [numbered[number] for number in sorted(numbered)] or [first]


def build_record(
    *,
    alias: str,
    file: str,
    size_bytes: int,
    added_at: datetime,
    metadata: GgufMetadata,
    source: ModelSource | None = None,
    mmproj: str | None = None,
) -> ModelFile:
    """Make a record from a file and its metadata. The kind comes from the file name."""
    return ModelFile(
        alias=alias,
        file=file,
        size_bytes=size_bytes,
        added_at=added_at,
        kind="mmproj" if is_projector_file(file) else "model",
        source=source,
        mmproj=mmproj,
        display_name=metadata.display_name,
        architecture=metadata.architecture,
        context_length=metadata.context_length,
        block_count=metadata.block_count,
        quantization=metadata.quantization,
    )


def _expected_parts(first: Path) -> int | None:
    match = PART_PATTERN.match(first.name)
    return None if match is None else int(match.group("total"))


def _entry(paths: Paths, model: ModelFile) -> ModelEntry:
    path = paths.model_path(model.file)
    return ModelEntry(model, path, STATUS_OK if path.is_file() else STATUS_MISSING)


def _check_free(alias: str, others: list[ModelFile]) -> None:
    clash = next((m for m in others if m.alias.lower() == alias.lower()), None)
    if clash is not None:
        raise YyamaError(
            f"The alias '{clash.alias}' is used by {clash.file} already.", "Choose another alias."
        )


def _locate(paths: Paths, file: Path | str) -> tuple[str, Path]:
    """Return the record path and the absolute path of a file inside the models folder."""
    given = Path(file)
    relative = given
    if given.is_absolute():
        try:
            relative = given.relative_to(paths.models_dir)
        except ValueError:
            raise YyamaError(
                f"{given} is outside the models folder {paths.models_dir}.",
                "Move the file into the models folder first.",
            ) from None
    # Lexical check, not resolve(): a model that the user linked into the folder is inside.
    if ".." in relative.parts or relative.is_absolute() or relative.drive:
        raise YyamaError(f"{file} is outside the models folder {paths.models_dir}.")
    record_path = relative.as_posix()
    absolute = paths.model_path(record_path)
    if not GGUF_EXTENSION.search(absolute.name):
        raise YyamaError(f"{absolute} is not a .gguf file.")
    part = PART_PATTERN.match(absolute.name)
    if part is not None and int(part.group("number")) != 1:
        raise YyamaError(f"{absolute} is not the first part.", "Register the -00001-of-... file.")
    if not absolute.is_file():
        raise YyamaError(f"{absolute} does not exist.")
    return record_path, absolute


def _find(paths: Paths, models: list[ModelFile], ref: str) -> ModelFile:
    lower = ref.lower()
    as_file = ref.replace("\\", "/")
    as_relative = as_file
    if Path(ref).is_absolute():
        with contextlib.suppress(ValueError):
            as_relative = Path(ref).relative_to(paths.models_dir).as_posix()
    found = (
        next((m for m in models if m.alias == ref), None)
        or next((m for m in models if m.alias.lower() == lower), None)
        or next((m for m in models if m.file == as_relative), None)
        or next((m for m in models if PurePosixPath(m.file).name == as_file), None)
    )
    if found is not None:
        return found
    known = (
        "Known aliases: " + ", ".join(sorted((m.alias for m in models), key=str.lower)) + "."
        if models
        else "There are no local files."
    )
    raise YyamaError(f"There is no local file '{ref}'.", known)
