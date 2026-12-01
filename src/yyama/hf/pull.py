"""Pull a model: choose the files, download them, register the records.

`pull_model` is the plain function that the `pull` command and the TUI call. It blocks, so the
TUI runs it in a worker thread and gives it a progress function and a `threading.Event` to
cancel with.
"""

import re
import shutil
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from yyama.core.clock import SYSTEM_CLOCK, Clock
from yyama.core.errors import YyamaError
from yyama.core.model_ref import parse_model_ref
from yyama.core.paths import Paths
from yyama.core.schemas import ModelFile, ModelSource, check_name
from yyama.core.store import open_stores
from yyama.files.aliases import derive_alias, unique_alias
from yyama.files.display import format_size
from yyama.files.records import register_file
from yyama.hf.files import RepoEntry, choose_model, choose_projector, group_repo_files
from yyama.hf.model import HubClient, PullCancelledError, RepoFile
from yyama.hf.partial import find_partials

# Characters that are not valid in a Windows file name, plus control characters.
_UNSAFE_SEGMENT = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


@dataclass(frozen=True)
class PullProgress:
    """One progress report of a pull. The TUI and the command draw it."""

    file: str
    """Path of the file in the repository."""
    file_index: int
    """1 for the first file."""
    file_count: int
    """Number of files that this run downloads."""
    done_bytes: int
    """Bytes of this file on the disk, resumed bytes included."""
    total_bytes: int
    """Size of this file."""
    resumed_bytes: int
    """Bytes of this file that were on the disk before this run."""
    overall_done_bytes: int
    """Bytes on the disk of all files of this run."""
    overall_total_bytes: int
    """Size of all files that this run downloads."""
    finished: bool = False
    """True for the last report of a file."""


type ProgressFn = Callable[[PullProgress], None]


@dataclass(frozen=True)
class PullResult:
    """The result of `pull_model`."""

    status: Literal["downloaded", "exists"]
    """`exists`: every file was complete already and nothing was downloaded."""
    model: ModelFile
    entry: RepoEntry
    """What was chosen in the repository."""
    file_path: Path
    """Absolute path of the model file (the first part, for a model in parts)."""
    projector: ModelFile | None
    """The projector that was pulled with the model, and that the model record links to."""
    downloaded_bytes: int
    """Bytes received from the network in this run."""
    resumed_bytes: int
    """Bytes used from an earlier partial download."""
    warnings: tuple[str, ...]


def local_model_path(repo: str, repo_path: str) -> str:
    """Return the place of a repository file in the models folder.

    It is `<user>/<repo>/<path in repository>`. The repository is in the path because many
    repositories use the same file names, and one must not replace the other.

    Args:
        repo: `user/repo`.
        repo_path: Path of the file in the repository, with `/`.

    Returns:
        The path relative to the models folder, with `/`.

    Raises:
        YyamaError: A segment is not safe as a file name. The names come from the network, so a
            `..` segment must not be able to write outside the models folder.
    """
    segments = [*repo.split("/"), *repo_path.split("/")]
    for segment in segments:
        if (
            segment in ("", ".", "..")
            or _UNSAFE_SEGMENT.search(segment)
            # Windows drops a dot or space at the end of a name, so two names would be one file.
            or segment.endswith((".", " "))
        ):
            raise YyamaError(
                f"Refused the file '{repo_path}' of {repo}: its path is not a safe file name."
            )
    return "/".join(segments)


def default_pull_alias(repo: str, file: str, taken: list[str]) -> str:
    """Make the alias for a file that is pulled and has no record yet.

    Most repositories call their projector `mmproj-F16.gguf`, so the alias from that file name
    alone (`mmproj-f16`) says nothing about the model. The repository name, without `-GGUF`,
    is put in front of it.

    Args:
        repo: `user/repo`.
        file: Path of the file in the repository.
        taken: The aliases that exist.
    """
    name = file.rsplit("/", 1)[-1]
    repo_name = re.sub(r"[-_.]gguf$", "", repo.split("/", 1)[-1], flags=re.IGNORECASE)
    is_projector = re.match(r"mmproj", name, re.IGNORECASE) is not None
    base = f"{repo_name}-{name}" if is_projector and repo_name else name
    return unique_alias(derive_alias(base), taken)


def free_disk_bytes(folder: Path) -> int:
    """Free bytes on the drive of a folder that exists."""
    return shutil.disk_usage(folder).free


@dataclass(frozen=True)
class _Planned:
    file: RepoFile
    destination: Path
    complete: bool
    partial_bytes: int


def _plan(paths: Paths, repo: str, entry: RepoEntry) -> list[_Planned]:
    """List the parts of an entry, last part first (see `pull_model`)."""
    planned: list[_Planned] = []
    for file in reversed(entry.parts):
        destination = paths.model_path(local_model_path(repo, file.path))
        if destination.exists():
            size = destination.stat().st_size
            if size != file.size_bytes:
                # Not replaced silently: it can be a newer upload of the model, or a damaged file.
                raise YyamaError(
                    f"{destination} has {size} bytes, but {repo} now has this file with "
                    f"{file.size_bytes} bytes.",
                    "Remove the local model (`yyama files rm`) or delete the file, then pull "
                    "again.",
                )
            planned.append(_Planned(file, destination, True, 0))
            continue
        usable = [p.stat().st_size for p in find_partials(destination)]
        # A partial file that is too long is discarded by the download, so it saves nothing.
        partial = max((size for size in usable if size <= file.size_bytes), default=0)
        planned.append(_Planned(file, destination, False, partial))
    return planned


def pull_model(
    client: HubClient,
    paths: Paths,
    ref: str,
    *,
    alias: str | None = None,
    file: str | None = None,
    mmproj: str | None = None,
    no_mmproj: bool = False,
    on_progress: ProgressFn | None = None,
    cancel: threading.Event | None = None,
    clock: Clock = SYSTEM_CLOCK,
    free_bytes: Callable[[Path], int] = free_disk_bytes,
) -> PullResult:
    """Download a model from Hugging Face into the models folder and register it.

    The file choice is in `choose_model`. When the chosen file is a model and the repository
    has a multimodal projector, the projector is pulled too (`choose_projector`), and the model
    record is linked to it.

    Files go to `<models>/<user>/<repo>/<path>`. A file has its final name only when it is
    complete, and the records are written last. The projector is downloaded first, then the
    parts of a model from the last to the first, so the first part (the one that a scan looks
    for) appears last: an interrupted pull leaves no model in the list. A partial file stays
    on the disk, and the next call continues it.

    The function blocks. It is safe in a worker thread: `on_progress` is called in that thread,
    and setting `cancel` stops the download within a moment.

    Args:
        client: The Hugging Face client.
        paths: The locations.
        ref: `user/repo` or `user/repo:QUANT`.
        alias: The alias of the model. None derives it from the file name.
        file: Exact file name or path in the repository, in place of `:QUANT`.
        mmproj: A projector (file name or path in the repository) to pull with the model.
        no_mmproj: Pull no projector.
        on_progress: Called for each report. Not called when nothing is downloaded.
        cancel: Set it to stop the download.
        clock: Gives the time of adding.
        free_bytes: Gives the free bytes of a folder's drive. A test replaces it.

    Returns:
        What was pulled.

    Raises:
        YyamaError: The reference or alias is not valid, the repository cannot be read, no
            single model fits the request, the drive has too little free space, or a download
            fails.
        PullCancelledError: `cancel` was set. The partial files are kept.
    """
    cancel = cancel if cancel is not None else threading.Event()
    parsed = parse_model_ref(ref)
    repo = parsed.repo
    if mmproj is not None and no_mmproj:
        raise YyamaError("Use '--mmproj' or '--no-mmproj', not both.")
    if alias is not None:
        check_name(alias, "alias")

    entries = group_repo_files(client.list_files(repo))
    entry = choose_model(entries, repo=repo, quant=parsed.quant, file=file)
    if entry.mmproj and mmproj is not None:
        raise YyamaError(
            "'--mmproj' chooses the projector of a model, but the chosen file is a projector."
        )
    projector_entry = (
        None if entry.mmproj or no_mmproj else choose_projector(entries, repo=repo, file=mmproj)
    )
    record_file = local_model_path(repo, entry.file)

    records = open_stores(paths).models.read().models
    if alias is not None:
        # Checked before the download: a clash found after it wastes the whole download.
        clash = next(
            (m for m in records if m.alias.lower() == alias.lower() and m.file != record_file),
            None,
        )
        if clash is not None:
            raise YyamaError(
                f"The alias '{clash.alias}' is used by {clash.file} already.",
                "Choose another alias.",
            )

    plan = [
        *(_plan(paths, repo, projector_entry) if projector_entry is not None else []),
        *_plan(paths, repo, entry),
    ]
    pending = [item for item in plan if not item.complete]

    if pending:
        paths.models_dir.mkdir(parents=True, exist_ok=True)
        needed = sum(item.file.size_bytes - item.partial_bytes for item in pending)
        free = free_bytes(paths.models_dir)
        if needed > free:
            raise YyamaError(
                f"Not enough free disk space in {paths.models_dir}: the download needs "
                f"{format_size(needed)} and {format_size(free)} are free."
            )

    downloaded = 0
    resumed = 0
    overall_total = sum(item.file.size_bytes for item in pending)
    finished_bytes = 0
    for index, item in enumerate(pending, start=1):
        if cancel.is_set():
            raise PullCancelledError

        def report(
            done: int,
            total: int,
            *,
            item: _Planned = item,
            index: int = index,
            before: int = finished_bytes,
        ) -> None:
            if on_progress is None:
                return
            on_progress(
                PullProgress(
                    file=item.file.path,
                    file_index=index,
                    file_count=len(pending),
                    done_bytes=done,
                    total_bytes=total,
                    resumed_bytes=item.partial_bytes,
                    overall_done_bytes=before + done,
                    overall_total_bytes=overall_total,
                    finished=done >= total,
                )
            )

        result = client.download_file(
            repo, item.file, item.destination, on_progress=report, cancel=cancel
        )
        downloaded += result.downloaded_bytes
        resumed += result.resumed_bytes
        finished_bytes += item.file.size_bytes

    def source_of(item: RepoEntry) -> ModelSource:
        return ModelSource(repo=repo, quant=item.quant, filename=item.file)

    # The records are written last, the projector first, so the link of the model points at a
    # record.
    warnings: list[str] = []
    projector: ModelFile | None = None
    if projector_entry is not None:
        projector_file = local_model_path(repo, projector_entry.file)
        known = any(m.file == projector_file for m in records)
        projector_result = register_file(
            paths,
            projector_file,
            # A record that exists keeps its alias: the user can have renamed it.
            alias=None
            if known
            else default_pull_alias(
                repo, projector_entry.file, [m.alias for m in records if m.file != record_file]
            ),
            source=source_of(projector_entry),
            clock=clock,
        )
        projector = projector_result.model
        warnings.extend(projector_result.warnings)
    model_alias = alias
    if model_alias is None and entry.mmproj and not any(m.file == record_file for m in records):
        model_alias = default_pull_alias(repo, entry.file, [m.alias for m in records])
    model_result = register_file(
        paths,
        record_file,
        alias=model_alias,
        source=source_of(entry),
        mmproj=projector.alias if projector is not None else None,
        clock=clock,
    )
    warnings.extend(model_result.warnings)
    return PullResult(
        status="downloaded" if pending else "exists",
        model=model_result.model,
        entry=entry,
        file_path=paths.model_path(record_file),
        projector=projector,
        downloaded_bytes=downloaded,
        resumed_bytes=resumed,
        warnings=tuple(warnings),
    )
