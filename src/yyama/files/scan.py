"""Scan of the models folder: give a record to each GGUF file that has none."""

from dataclasses import dataclass

from yyama.core.clock import SYSTEM_CLOCK, Clock
from yyama.core.paths import Paths
from yyama.core.schemas import ModelFile, ModelsFile
from yyama.core.store import open_stores
from yyama.files.aliases import derive_alias, unique_alias
from yyama.files.discovery import discover_files
from yyama.files.gguf_meta import GgufMetadata, read_gguf_metadata_or_warn
from yyama.files.records import build_record


@dataclass(frozen=True)
class ScanResult:
    """The result of `scan`."""

    added: tuple[ModelFile, ...]
    """The records that the scan made, for files that had none."""
    missing: tuple[ModelFile, ...]
    """The records whose file was not found. They are kept (see `STATUS_MISSING`)."""
    warnings: tuple[str, ...]
    """For the caller to show: a model with a missing part, a file with no readable
    metadata."""


def scan(paths: Paths, *, clock: Clock = SYSTEM_CLOCK) -> ScanResult:
    """Make `models.json` match the models folder.

    - A `.gguf` file with no record gets one. Its alias comes from the file name
      (`derive_alias`) and is made unique. Its metadata is read with `gguf`; a file that
      cannot be parsed still gets a record, without metadata, and a warning.
    - The parts of a model in parts (`-00001-of-00003.gguf`) are one model; the first part
      is the file of the record, and the size is the sum of the parts.
    - The size of an existing record is refreshed, because a user can replace a file.
    - A record whose file is not found is kept and returned in `missing`. Only `remove_model`
      removes a record.

    The folder is searched with subfolders. A folder that does not exist gives an empty
    result. `models.json` is not locked or written when nothing changed, so a scan before
    each `list` is cheap. The metadata of a new file is read before the lock.

    Args:
        paths: The locations.
        clock: Gives the time of adding.

    Raises:
        YyamaError: `models.json` is not valid.
    """
    discovery = discover_files(paths.models_dir)
    store = open_stores(paths).models
    current = store.read().models
    known = {model.file: model for model in current}
    found = {entry.file: entry for entry in discovery.files}
    new = [entry for entry in discovery.files if entry.file not in known]
    resized = any(
        model.file in found and found[model.file].size_bytes != model.size_bytes
        for model in current
    )
    missing = tuple(m for m in current if m.file not in found)
    if not new and not resized:
        return ScanResult((), missing, discovery.warnings)

    warnings = list(discovery.warnings)
    metadata: dict[str, GgufMetadata] = {}
    for entry in new:
        # Slow, so before the lock. The first part holds the metadata of a model in parts.
        metadata[entry.file], warning = read_gguf_metadata_or_warn(paths.model_path(entry.file))
        if warning is not None:
            warnings.append(warning)
    added: list[ModelFile] = []

    def change(latest: ModelsFile) -> ModelsFile:
        # Planned again under the lock: another command can have changed the file since the
        # read, and must not get a second record for the same file.
        added.clear()
        for model in latest.models:
            if model.file in found and found[model.file].size_bytes != model.size_bytes:
                model.size_bytes = found[model.file].size_bytes
        registered = {model.file for model in latest.models}
        for entry in new:
            if entry.file in registered:
                continue
            record = build_record(
                alias=unique_alias(derive_alias(entry.file), (m.alias for m in latest.models)),
                file=entry.file,
                size_bytes=entry.size_bytes,
                added_at=clock.now(),
                metadata=metadata[entry.file],
            )
            latest.models.append(record)
            added.append(record)
        return latest

    after = store.update(change)
    still_missing = tuple(m for m in after.models if m.file not in found)
    return ScanResult(tuple(added), still_missing, tuple(warnings))
