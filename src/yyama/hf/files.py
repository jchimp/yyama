"""Choose files in a repository: quantization labels, split models, projectors.

The rules are those of the reference application `llamallama` (`src/hf/files.ts`).
"""

import re
from dataclasses import dataclass
from pathlib import PurePosixPath

from yyama.core.errors import YyamaError
from yyama.core.model_files import is_projector_file
from yyama.files.aliases import GGUF_EXTENSION, PART_PATTERN
from yyama.files.display import format_size
from yyama.hf.model import RepoFile

# A quantization label inside a file name. Real examples: `Q4_K_M`, `Q4_0`, `Q4_0_4_4`,
# `IQ4_XS`, `UD-Q4_K_XL`, `f16`, `BF16`, `F32`, `TQ1_0`.
#
# The label must start after `-`, `.` or `_` (or at the start) and stop before `-` or `.` (or
# at the end). `_` cannot end it, because `_` is inside the labels. These limits stop `Q4_K`
# from being read out of `IQ4_K...`, and `Q4_K_M` out of `Q4_K_M_L`.
_QUANT = re.compile(
    r"(?:(?<=[-._])|^)((?:UD-)?(?:I?Q\d+(?:_[A-Za-z0-9]+)*|TQ\d+_\d+|BF16|FP?16|FP?32|F64))"
    r"(?=[-.]|$)",
    re.IGNORECASE,
)

# Projector precisions in order of preference. F16 is what most repositories publish and what
# the llama.cpp examples use; BF16 and F32 give the same result with more memory.
_PROJECTOR_PREFERENCE = ("f16", "bf16", "f32")


@dataclass(frozen=True)
class RepoEntry:
    """One thing a user can ask for: a model (one file, or all parts of a split) or a projector."""

    file: str
    """Path in the repository of the file, or of the first part that exists."""
    quant: str | None
    """Quantization label from the file name, as written there."""
    size_bytes: int
    """Total size of all parts."""
    parts: tuple[RepoFile, ...]
    """All parts that the repository has, in part order. One for a normal file."""
    part_count: int
    """Number of parts that the file names promise. 1 for a normal file."""
    mmproj: bool
    """True for a multimodal projector, which is not a model."""

    @property
    def complete(self) -> bool:
        """True when the repository has every part."""
        return len(self.parts) == self.part_count


def _base_name(path: str) -> str:
    return PurePosixPath(path).name


def parse_quant(file_name: str) -> str | None:
    """Read the quantization label from a GGUF file name.

    The last label wins, because the model name comes first and can look like a label.

    Args:
        file_name: A file name or a path in the repository.

    Returns:
        The label as written (`Q4_K_M`, `f16`, `UD-Q4_K_XL`), or None.
    """
    name = _base_name(file_name)
    part = PART_PATTERN.match(name)
    stem = part.group("stem") if part else GGUF_EXTENSION.sub("", name)
    labels = _QUANT.findall(stem)
    return labels[-1] if labels else None


def group_repo_files(files: list[RepoFile]) -> list[RepoEntry]:
    """Turn a repository file list into entries.

    Files that are not GGUF are dropped. The parts of a split model become one entry with the
    total size.

    Args:
        files: Every file of the repository.

    Returns:
        The entries, sorted by path.
    """
    entries: list[RepoEntry] = []
    groups: dict[tuple[str, str, str], dict[int, RepoFile]] = {}
    for file in files:
        if not GGUF_EXTENSION.search(file.path):
            continue
        name = _base_name(file.path)
        match = PART_PATTERN.match(name)
        if match is None:
            entries.append(
                RepoEntry(
                    file=file.path,
                    quant=parse_quant(name),
                    size_bytes=file.size_bytes,
                    parts=(file,),
                    part_count=1,
                    mmproj=is_projector_file(name),
                )
            )
            continue
        # The folder and the total are in the key: two splits of one name must not mix.
        folder = file.path[: len(file.path) - len(name)]
        key = (folder, match.group("stem"), match.group("total"))
        groups.setdefault(key, {})[int(match.group("number"))] = file
    for (_, _, total), numbered in groups.items():
        parts = tuple(numbered[number] for number in sorted(numbered))
        first = parts[0]
        entries.append(
            RepoEntry(
                file=first.path,
                quant=parse_quant(first.path),
                size_bytes=sum(part.size_bytes for part in parts),
                parts=parts,
                part_count=int(total),
                mmproj=is_projector_file(first.path),
            )
        )
    return sorted(entries, key=lambda entry: (entry.file.casefold(), entry.file))


def _command_list(repo: str, entries: list[RepoEntry], *, by_file: bool) -> str:
    rows: list[tuple[str, str, str]] = []
    for entry in entries:
        if by_file or entry.quant is None:
            command = f"yyama pull {repo} --file {entry.file}"
        else:
            command = f"yyama pull {repo}:{entry.quant}"
        label = entry.file if by_file else (entry.quant or entry.file)
        rows.append((label, format_size(entry.size_bytes), command))
    label_width = max(len(row[0]) for row in rows)
    size_width = max(len(row[1]) for row in rows)
    return "\n".join(
        f"  {label.ljust(label_width)}  {size.rjust(size_width)}  {command}"
        for label, size, command in rows
    )


def _names_file(entry: RepoEntry, wanted: str) -> bool:
    return any(part.path == wanted or _base_name(part.path) == wanted for part in entry.parts)


def choose_model(
    entries: list[RepoEntry], *, repo: str, quant: str | None = None, file: str | None = None
) -> RepoEntry:
    """Choose the model to pull. It never guesses.

    - `file`: the entry with that exact path or file name. A part of a split selects the split.
    - `quant`: the model whose label is equal, ignoring case. When none is equal, a label with
      the `UD-` prefix (`UD-Q4_K_XL` for `Q4_K_XL`) is accepted.
    - neither: the model, when the repository has exactly one.

    A projector is chosen only by `file`: it is pulled alone, to pair it with a model that is
    local already.

    Args:
        entries: From `group_repo_files`.
        repo: `user/repo`, for the messages.
        quant: From `user/repo:QUANT`.
        file: From `--file`.

    Raises:
        YyamaError: Nothing matches, more than one entry matches (the message lists the
            choices and the command for each), or a split model has missing parts.
    """
    if file is not None and quant is not None:
        raise YyamaError(
            "Use ':QUANT' or '--file', not both.", "The file name already fixes the model."
        )
    models = [entry for entry in entries if not entry.mmproj]
    if not models and file is None:
        raise YyamaError(f"{repo} has no GGUF model file.")

    chosen: RepoEntry
    if file is not None:
        matches = [entry for entry in entries if _names_file(entry, file)]
        if not matches:
            listing = f" The models are:\n{_command_list(repo, models, by_file=True)}"
            raise YyamaError(f"{repo} has no GGUF file '{file}'.{listing if models else ''}")
        if len(matches) > 1:
            raise YyamaError(
                f"{repo} has more than one file named '{file}'. Give the path:\n"
                + _command_list(repo, matches, by_file=True)
            )
        chosen = matches[0]
    elif quant is not None:
        wanted = quant.lower()
        found = [entry for entry in models if (entry.quant or "").lower() == wanted]
        if not found:
            found = [entry for entry in models if (entry.quant or "").lower() == f"ud-{wanted}"]
        if not found:
            available = _command_list(repo, models, by_file=False)
            raise YyamaError(
                f"{repo} has no model with the quantization '{quant}'. Available:\n{available}"
            )
        if len(found) > 1:
            raise YyamaError(
                f"{repo} has {len(found)} models with the quantization '{quant}'. "
                f"Choose one by file name:\n{_command_list(repo, found, by_file=True)}"
            )
        chosen = found[0]
    else:
        if len(models) > 1:
            raise YyamaError(
                f"{repo} has {len(models)} models. Choose one and run its command:\n"
                + _command_list(repo, models, by_file=False)
            )
        chosen = models[0]

    # A missing first part is also found here: then the count is too low.
    if not chosen.complete:
        raise YyamaError(
            f"{repo} has only {len(chosen.parts)} of the {chosen.part_count} parts of "
            f"{chosen.file}. The model cannot load, so it was not downloaded."
        )
    return chosen


def choose_projector(
    entries: list[RepoEntry], *, repo: str, file: str | None = None
) -> RepoEntry | None:
    """Choose the projector to pull with a model.

    - `file`: the projector with that exact path or file name.
    - otherwise: the projector whose label comes first in F16, BF16, F32; else the first by
      name.

    Args:
        entries: From `group_repo_files`.
        repo: `user/repo`, for the messages.
        file: From `--mmproj`.

    Returns:
        The projector, or None when the repository has none and no `file` was given.

    Raises:
        YyamaError: `file` names no projector, or the projector has missing parts.
    """
    projectors = [entry for entry in entries if entry.mmproj]
    chosen: RepoEntry | None
    if file is not None:
        chosen = next((entry for entry in projectors if _names_file(entry, file)), None)
        if chosen is None:
            known = (
                "It has no projector."
                if not projectors
                else f"Its projectors are: {', '.join(entry.file for entry in projectors)}."
            )
            raise YyamaError(f"{repo} has no projector '{file}'. {known}")
    else:

        def rank(entry: RepoEntry) -> int:
            label = (entry.quant or "").lower()
            return (
                _PROJECTOR_PREFERENCE.index(label)
                if label in _PROJECTOR_PREFERENCE
                else len(_PROJECTOR_PREFERENCE)
            )

        # `entries` is sorted by path, and `min` keeps the first of equal ranks.
        chosen = min(projectors, key=rank, default=None)
    if chosen is not None and not chosen.complete:
        raise YyamaError(
            f"{repo} has only {len(chosen.parts)} of the {chosen.part_count} parts of "
            f"{chosen.file}. The projector cannot load, so it was not downloaded."
        )
    return chosen
