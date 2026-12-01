"""Fake of `ProfilesService`. The Profiles screen (ROADMAP row 14) adds to it."""

from pathlib import Path

from yyama.core.errors import YyamaError
from yyama.core.flags import merge_flags
from yyama.core.schemas import Install, ModelFile, Profile
from yyama.files.records import ModelEntry
from yyama.profiles.args import preview_args
from yyama.profiles.rules import (
    KEEP,
    BrokenProfile,
    DeletePlan,
    ProfileChanges,
    ProfileList,
    ProfileRow,
    RenameResult,
)
from yyama.profiles.suggest import Suggestion, suggest_settings
from yyama.tui.services.profiles import FormChoices


class FakeProfiles:
    """Profiles in memory.

    Set `profiles`, `broken`, `default_profile` and `running`. For the form, set `models` (files
    of any kind: they are split by `kind`), `installs`, `default_install` and `free_vram`.
    """

    def __init__(self) -> None:
        self.profiles: list[Profile] = []
        self.default_profile: str | None = None
        self.running: set[str] = set()
        self.broken: list[BrokenProfile] = []
        self.models: list[ModelFile] = []
        self.installs: list[Install] = []
        self.default_install: str | None = None
        self.free_vram: int | None = None
        self.calls: list[tuple[str, object]] = []
        self.error: YyamaError | None = None

    def _check(self, name: str, argument: object = None) -> None:
        self.calls.append((name, argument))
        if self.error is not None:
            raise self.error

    def _find(self, name: str) -> Profile:
        for profile in self.profiles:
            if profile.name == name:
                return profile
        raise YyamaError(f"There is no profile '{name}'.")

    def list_profiles(self) -> ProfileList:
        self._check("list_profiles")
        rows = [
            ProfileRow(item, item.name == self.default_profile, item.name in self.running)
            for item in sorted(self.profiles, key=lambda item: item.name)
        ]
        return ProfileList(self.default_profile, rows, list(self.broken))

    def get(self, name: str) -> Profile:
        self._check("get", name)
        return self._find(name)

    def create(self, profile: Profile) -> Profile:
        self._check("create", profile)
        if any(item.name == profile.name for item in self.profiles):
            raise YyamaError(f"A profile '{profile.name}' exists already.")
        self.profiles.append(profile)
        return profile

    def edit(self, name: str, changes: ProfileChanges) -> Profile:
        self._check("edit", (name, changes))
        current = self._find(name)
        data = current.model_dump()
        for key in (
            "model",
            "install",
            "host",
            "port",
            "ctx_size",
            "gpu_layers",
            "threads",
            "mmproj",
            "draft_model",
        ):
            value = getattr(changes, key)
            if value is not KEEP:
                data[key] = value
        data["flags"] = merge_flags(current.flags, changes.set_flags.items(), changes.unset_flags)
        if changes.extra_args is not KEEP:
            data["extra_args"] = list(changes.extra_args)
        profile = Profile.model_validate(data)
        self.profiles = [profile if item.name == name else item for item in self.profiles]
        return profile

    def _refuse_running(self, name: str, action: str) -> None:
        # The real rule: a profile that a live server was started from cannot change.
        if name in self.running:
            raise YyamaError(
                f"Cannot {action} the profile '{name}': it is used by the running server "
                f"'{name}' (PID 1).",
                f"Stop it first: yyama stop {name}",
            )

    def rename(self, old: str, new: str) -> RenameResult:
        self._check("rename", (old, new))
        self._refuse_running(old, "rename")
        profile = self._find(old).model_copy(update={"name": new})
        self.profiles = [profile if item.name == old else item for item in self.profiles]
        moved = self.default_profile == old
        if moved:
            self.default_profile = new
        return RenameResult(profile, moved)

    def plan_delete(self, name: str) -> DeletePlan:
        self._check("plan_delete", name)
        self._find(name)
        self._refuse_running(name, "delete")
        return DeletePlan(Path(f"{name}.toml"), self.default_profile == name)

    def delete(self, name: str) -> DeletePlan:
        plan = self.plan_delete(name)
        self.profiles = [item for item in self.profiles if item.name != name]
        return plan

    def set_default(self, name: str) -> Profile:
        self._check("set_default", name)
        profile = self._find(name)
        self.default_profile = name
        return profile

    def suggest(self, model: ModelFile, free_vram_bytes: int | None) -> Suggestion:
        self._check("suggest", (model.alias, free_vram_bytes))
        # The real rule is a pure function with no outside world, so the fake uses it.
        return suggest_settings(model, free_vram_bytes)

    def form_choices(self) -> FormChoices:
        self._check("form_choices")
        entries = [ModelEntry(model, Path(model.file), "ok") for model in self.models]
        return FormChoices(
            models=[entry for entry in entries if entry.model.kind == "model"],
            projectors=[entry for entry in entries if entry.model.kind == "mmproj"],
            installs=list(self.installs),
            default_install=self.default_install,
        )

    def free_vram_bytes(self) -> int | None:
        self._check("free_vram_bytes")
        return self.free_vram

    def preview(self, profile: Profile) -> list[str]:
        # Pure in the real service too, so the fake uses the real function.
        return preview_args(profile)
