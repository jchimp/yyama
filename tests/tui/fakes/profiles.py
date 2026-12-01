"""Fake of `ProfilesService`. The Profiles screen (ROADMAP row 14) adds to it."""

from pathlib import Path

from yyama.core.errors import YyamaError
from yyama.core.schemas import ModelFile, Profile
from yyama.profiles.rules import DeletePlan, ProfileChanges, ProfileList, ProfileRow, RenameResult
from yyama.profiles.suggest import Suggestion, suggest_settings


class FakeProfiles:
    """Profiles in memory. Set `profiles`, `default_profile` and `running`."""

    def __init__(self) -> None:
        self.profiles: list[Profile] = []
        self.default_profile: str | None = None
        self.running: set[str] = set()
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
        return ProfileList(self.default_profile, rows, [])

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
        return self._find(name)

    def rename(self, old: str, new: str) -> RenameResult:
        self._check("rename", (old, new))
        profile = self._find(old).model_copy(update={"name": new})
        self.profiles = [profile if item.name == old else item for item in self.profiles]
        moved = self.default_profile == old
        if moved:
            self.default_profile = new
        return RenameResult(profile, moved)

    def plan_delete(self, name: str) -> DeletePlan:
        self._check("plan_delete", name)
        self._find(name)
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
