"""Find the GGUF files in the models folder. Reads no file contents."""

from dataclasses import dataclass
from pathlib import Path

from yyama.core.paths import to_record_path
from yyama.files.aliases import GGUF_EXTENSION, PART_PATTERN


@dataclass(frozen=True)
class FoundFile:
    """One model found in the models folder. A model in parts is one entry."""

    file: str
    """Record path (relative to the models folder, with `/`). For a model in parts, the first
    part."""
    size_bytes: int
    """Size on disk. For a model in parts, the sum of the parts that exist."""
    parts: tuple[str, ...]
    """Record paths of all parts that exist, in part order. One entry for a normal file."""


@dataclass(frozen=True)
class Discovery:
    """What `discover_files` found."""

    files: tuple[FoundFile, ...]
    warnings: tuple[str, ...]
    """Problems that the user must know about, for example a model with a missing part."""


def discover_files(models_dir: Path) -> Discovery:
    """List the GGUF models in a folder and its subfolders.

    A symbolic link to a file is accepted, so that a user can link a model from another
    folder. A link to a folder is not followed. A file in parts becomes one entry with the
    first part as the file: llama.cpp loads a split model from its first part.

    Args:
        models_dir: The models folder. It does not need to exist: that gives no files.

    Returns:
        The entries sorted by path, and the warnings.
    """
    sizes = _file_sizes(models_dir)
    singles: list[FoundFile] = []
    groups: dict[str, dict[int, str]] = {}
    totals: dict[str, int] = {}
    for file in sizes:
        folder, _, name = file.rpartition("/")
        part = PART_PATTERN.match(name)
        if part is None:
            singles.append(FoundFile(file, sizes[file], (file,)))
            continue
        # The folder and the total are in the key, so that two splits of one name do not mix.
        key = f"{folder}/{part.group('stem')}|{part.group('total')}".lower()
        groups.setdefault(key, {})[int(part.group("number"))] = file
        totals[key] = int(part.group("total"))

    warnings: list[str] = []
    found = singles
    for key, numbered in groups.items():
        parts = tuple(numbered[number] for number in sorted(numbered))
        first = numbered.get(1)
        if first is None:
            warnings.append(
                f"Ignored {', '.join(parts)}: the first part (-00001-of-...) is missing."
            )
            continue
        if len(parts) != totals[key]:
            warnings.append(f"{first} has {len(parts)} of {totals[key]} parts. It will not load.")
        found.append(FoundFile(first, sum(sizes[part] for part in parts), parts))
    return Discovery(tuple(sorted(found, key=lambda entry: entry.file.lower())), tuple(warnings))


def _file_sizes(models_dir: Path) -> dict[str, int]:
    sizes: dict[str, int] = {}
    if not models_dir.is_dir():
        # No folder yet means no models. A scan must not need a set-up step first.
        return sizes
    for folder, _, names in models_dir.walk():
        for name in sorted(names):
            if not GGUF_EXTENSION.search(name):
                continue
            path = folder / name
            try:
                if path.is_file():
                    sizes[to_record_path(models_dir, path)] = path.stat().st_size
            except OSError:
                # A link whose target is gone, or a file that disappeared during the walk.
                continue
    return sizes
