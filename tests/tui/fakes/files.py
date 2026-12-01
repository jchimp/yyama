"""Fake of `FilesService`: file records in memory, with a scan that can find new files."""

from dataclasses import replace
from pathlib import Path

from yyama.core.errors import YyamaError
from yyama.core.schemas import check_name
from yyama.files.records import ModelEntry, RemovalFile, RemovalPlan, RenameResult
from yyama.files.scan import ScanResult
from yyama.files.usage import FileUsage


class FakeFiles:
    """File records in memory. Set `entries`; `error` makes every call raise.

    `found_by_scan` is appended to `entries` by the next `scan()`, as a file that the user
    copied in. `usage_of` gives the users of an alias.
    """

    def __init__(self) -> None:
        self.entries: list[ModelEntry] = []
        self.folder = Path("models")
        self.calls: list[tuple[str, object]] = []
        self.error: YyamaError | None = None
        self.rename_result: RenameResult | None = None
        self.found_by_scan: list[ModelEntry] = []
        self.scan_warnings: tuple[str, ...] = ()
        self.usage_of: dict[str, FileUsage] = {}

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
        added = tuple(entry.model for entry in self.found_by_scan)
        self.entries.extend(self.found_by_scan)
        self.found_by_scan = []
        return ScanResult(added, (), self.scan_warnings)

    def list_files(self) -> list[ModelEntry]:
        self._check("list_files")
        return sorted(self.entries, key=lambda entry: entry.model.alias.lower())

    def get(self, alias: str) -> ModelEntry:
        self._check("get", alias)
        return self._find(alias)

    def rename(self, alias: str, new_alias: str) -> RenameResult:
        self._check("rename", (alias, new_alias))
        entry = self._find(alias)
        check_name(new_alias, "alias")
        for other in self.entries:
            if other is not entry and other.model.alias.lower() == new_alias.lower():
                raise YyamaError(f"The alias '{other.model.alias}' is used already.")
        renamed = replace(entry, model=entry.model.model_copy(update={"alias": new_alias}))
        self.entries[self.entries.index(entry)] = renamed
        if self.rename_result is not None:
            return self.rename_result
        return RenameResult(renamed.model, alias, self.usage(alias))

    def usage(self, alias: str) -> FileUsage:
        self.calls.append(("usage", alias))
        return self.usage_of.get(alias, FileUsage((), ()))

    def plan_removal(self, alias: str) -> RemovalPlan:
        self._check("plan_removal", alias)
        entry = self._find(alias)
        if entry.missing:
            return RemovalPlan(entry.model, ())
        return RemovalPlan(entry.model, (RemovalFile(entry.path, entry.model.size_bytes),))

    def plan_removable(self, alias: str) -> RemovalPlan:
        plan = self.plan_removal(alias)
        self.calls.append(("plan_removable", alias))
        usage = self.usage(alias)
        if usage.in_use:
            names = ", ".join(user.describe() for user in usage.users)
            raise YyamaError(f"Cannot remove '{alias}': it is used by {names}.", "Stop it first.")
        return plan

    def remove(self, alias: str) -> RemovalPlan:
        self._check("remove", alias)
        entry = self._find(alias)
        plan = self.plan_removal(alias)
        self.entries.remove(entry)
        return plan
