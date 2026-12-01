"""Fake of `FilesService`. The Files screen (ROADMAP row 13) adds to it."""

from pathlib import Path

from yyama.core.errors import YyamaError
from yyama.files.records import ModelEntry, RemovalPlan, RenameResult
from yyama.files.scan import ScanResult


class FakeFiles:
    """File records in memory. Set `entries`; `error` makes every call raise."""

    def __init__(self) -> None:
        self.entries: list[ModelEntry] = []
        self.folder = Path("models")
        self.calls: list[tuple[str, object]] = []
        self.error: YyamaError | None = None
        self.rename_result: RenameResult | None = None

    def _check(self, name: str, argument: object = None) -> None:
        self.calls.append((name, argument))
        if self.error is not None:
            raise self.error

    def _find(self, alias: str) -> ModelEntry:
        for entry in self.entries:
            if entry.model.alias == alias:
                return entry
        raise YyamaError(f"No model has the alias '{alias}'.")

    def models_dir(self) -> Path:
        self._check("models_dir")
        return self.folder

    def scan(self) -> ScanResult:
        self._check("scan")
        return ScanResult((), (), ())

    def list_files(self) -> list[ModelEntry]:
        self._check("list_files")
        return list(self.entries)

    def get(self, alias: str) -> ModelEntry:
        self._check("get", alias)
        return self._find(alias)

    def rename(self, alias: str, new_alias: str) -> RenameResult:
        self._check("rename", (alias, new_alias))
        if self.rename_result is None:
            raise YyamaError("FakeFiles has no rename_result.")
        return self.rename_result

    def plan_removal(self, alias: str) -> RemovalPlan:
        self._check("plan_removal", alias)
        return RemovalPlan(self._find(alias).model, ())

    def remove(self, alias: str) -> RemovalPlan:
        self._check("remove", alias)
        entry = self._find(alias)
        self.entries.remove(entry)
        return RemovalPlan(entry.model, ())
