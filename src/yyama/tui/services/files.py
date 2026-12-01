"""Local GGUF files for the TUI (PRD 4.3): the protocol and the real adapter.

The Files screen (ROADMAP row 13) owns this module. Add a function here, in the protocol and in
the adapter, and in `tests/tui/fakes/files.py`.
"""

from pathlib import Path
from typing import Protocol

from yyama.files.records import (
    ModelEntry,
    RemovalPlan,
    RenameResult,
    get_model,
    list_models,
    plan_removal,
    remove_model,
    rename_model,
)
from yyama.files.scan import ScanResult, scan
from yyama.files.usage import FileUsage, ensure_not_in_use, find_users
from yyama.tui.services.common import PathsSource

# The screen imports these types from here: a screen does not import a feature module.
__all__ = [
    "FileUsage",
    "FilesService",
    "ModelEntry",
    "RealFiles",
    "RemovalPlan",
    "RenameResult",
    "ScanResult",
]


class FilesService(Protocol):
    """GGUF file records: scan, list, show, rename, remove."""

    def models_dir(self) -> Path:
        """Return the models folder now, for the text of an empty list.

        Raises:
            YyamaError: `config.toml` is not valid.
        """
        ...

    def scan(self) -> ScanResult:
        """Give a record to each GGUF file in the models folder that has none. Slow.

        Raises:
            YyamaError: `models.json` is not valid.
        """
        ...

    def list_files(self) -> list[ModelEntry]:
        """List the records with their status, sorted by alias. Does not scan.

        Raises:
            YyamaError: `models.json` is not valid.
        """
        ...

    def get(self, alias: str) -> ModelEntry:
        """Find one record.

        Raises:
            YyamaError: No record matches.
        """
        ...

    def rename(self, alias: str, new_alias: str) -> RenameResult:
        """Change the alias of a record. Profiles that name the old alias are not changed.

        Raises:
            YyamaError: No record matches, or the new alias is not valid or is taken.
        """
        ...

    def plan_removal(self, alias: str) -> RemovalPlan:
        """List what a removal deletes, and delete nothing. Call it before the question.

        Raises:
            YyamaError: No record matches.
        """
        ...

    def usage(self, alias: str) -> FileUsage:
        """List the profiles and running servers that name an alias.

        Raises:
            YyamaError: `state.json` is not valid.
        """
        ...

    def plan_removable(self, alias: str) -> RemovalPlan:
        """Like `plan_removal`, but raise when a profile or a running server uses the file.

        Call it before the question, so that a file in use is refused with its users named.

        Raises:
            YyamaError: No record matches, or the alias is in use (the message names each
                user, the hint says what to do first).
        """
        ...

    def remove(self, alias: str) -> RemovalPlan:
        """Delete the files and the record.

        Raises:
            YyamaError: No record matches, a profile or running server uses it, or a file
                cannot be deleted.
        """
        ...


class RealFiles:
    """`FilesService` over `yyama.files`."""

    def __init__(self, paths: PathsSource) -> None:
        """Make the adapter.

        Args:
            paths: Gives the locations now.
        """
        self._paths = paths

    def models_dir(self) -> Path:
        """See `FilesService.models_dir`."""
        return self._paths().models_dir

    def scan(self) -> ScanResult:
        """See `FilesService.scan`."""
        return scan(self._paths())

    def list_files(self) -> list[ModelEntry]:
        """See `FilesService.list_files`."""
        return list_models(self._paths())

    def get(self, alias: str) -> ModelEntry:
        """See `FilesService.get`."""
        return get_model(self._paths(), alias)

    def rename(self, alias: str, new_alias: str) -> RenameResult:
        """See `FilesService.rename`."""
        return rename_model(self._paths(), alias, new_alias)

    def plan_removal(self, alias: str) -> RemovalPlan:
        """See `FilesService.plan_removal`."""
        return plan_removal(self._paths(), alias)

    def usage(self, alias: str) -> FileUsage:
        """See `FilesService.usage`."""
        return find_users(self._paths(), alias)

    def plan_removable(self, alias: str) -> RemovalPlan:
        """See `FilesService.plan_removable`."""
        paths = self._paths()
        plan = plan_removal(paths, alias)
        ensure_not_in_use(paths, plan.model.alias, "remove")
        return plan

    def remove(self, alias: str) -> RemovalPlan:
        """See `FilesService.remove`."""
        return remove_model(self._paths(), alias)
