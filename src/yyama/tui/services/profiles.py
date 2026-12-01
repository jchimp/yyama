"""Profiles for the TUI (PRD 4.4): the protocol and the real adapter.

The Profiles screen (ROADMAP row 14) owns this module. Add a function here, in the protocol and
in the adapter, and in `tests/tui/fakes/profiles.py`.
"""

from typing import Protocol

from yyama.core.schemas import ModelFile, Profile
from yyama.core.store import read_profile
from yyama.profiles.rules import (
    DeletePlan,
    ProfileChanges,
    ProfileList,
    RenameResult,
    create_profile,
    delete_profile,
    edit_profile,
    list_profiles,
    plan_delete,
    rename_profile,
    set_default_profile,
)
from yyama.profiles.suggest import Suggestion, suggest_settings
from yyama.tui.services.common import PathsSource


class ProfilesService(Protocol):
    """Profiles: list, show, create, edit, rename, delete, default, suggestions."""

    def list_profiles(self) -> ProfileList:
        """List the profiles with default and running marks, and the files that are broken."""
        ...

    def get(self, name: str) -> Profile:
        """Read one profile.

        Raises:
            YyamaError: The profile does not exist or is not valid.
        """
        ...

    def create(self, profile: Profile) -> Profile:
        """Create a profile file from a complete profile object.

        Raises:
            YyamaError: A field is not valid, the name is taken, or a reference does not exist.
        """
        ...

    def edit(self, name: str, changes: ProfileChanges) -> Profile:
        """Change fields of a profile.

        Raises:
            YyamaError: The profile does not exist, or a changed value is not valid.
        """
        ...

    def rename(self, old: str, new: str) -> RenameResult:
        """Rename a profile; the default follows.

        Raises:
            YyamaError: A name is not valid, the new name is taken, or a server runs from it.
        """
        ...

    def plan_delete(self, name: str) -> DeletePlan:
        """Check that a profile can be deleted. Call it before the question.

        Raises:
            YyamaError: The profile does not exist, or a server runs from it.
        """
        ...

    def delete(self, name: str) -> DeletePlan:
        """Delete a profile file; clear the default when it names the profile.

        Raises:
            YyamaError: The profile does not exist, or a server runs from it.
        """
        ...

    def set_default(self, name: str) -> Profile:
        """Make a profile the default.

        Raises:
            YyamaError: The profile does not exist or is not valid.
        """
        ...

    def suggest(self, model: ModelFile, free_vram_bytes: int | None) -> Suggestion:
        """Suggest a context size and GPU layers. Show it; apply it only when the user agrees.

        Args:
            model: The record of the model file.
            free_vram_bytes: Free VRAM from the hardware service, or None with no GPU.
        """
        ...


class RealProfiles:
    """`ProfilesService` over `yyama.profiles`."""

    def __init__(self, paths: PathsSource) -> None:
        """Make the adapter.

        Args:
            paths: Gives the locations now.
        """
        self._paths = paths

    def list_profiles(self) -> ProfileList:
        """See `ProfilesService.list_profiles`."""
        return list_profiles(self._paths())

    def get(self, name: str) -> Profile:
        """See `ProfilesService.get`."""
        return read_profile(self._paths(), name)

    def create(self, profile: Profile) -> Profile:
        """See `ProfilesService.create`."""
        return create_profile(
            self._paths(),
            name=profile.name,
            model=profile.model,
            install=profile.install,
            host=profile.host,
            port=profile.port,
            ctx_size=profile.ctx_size,
            gpu_layers=profile.gpu_layers,
            threads=profile.threads,
            mmproj=profile.mmproj,
            draft_model=profile.draft_model,
            flags=profile.flags,
            extra_args=profile.extra_args,
        )

    def edit(self, name: str, changes: ProfileChanges) -> Profile:
        """See `ProfilesService.edit`."""
        return edit_profile(self._paths(), name, changes)

    def rename(self, old: str, new: str) -> RenameResult:
        """See `ProfilesService.rename`."""
        return rename_profile(self._paths(), old, new)

    def plan_delete(self, name: str) -> DeletePlan:
        """See `ProfilesService.plan_delete`."""
        return plan_delete(self._paths(), name)

    def delete(self, name: str) -> DeletePlan:
        """See `ProfilesService.delete`."""
        return delete_profile(self._paths(), name)

    def set_default(self, name: str) -> Profile:
        """See `ProfilesService.set_default`."""
        return set_default_profile(self._paths(), name)

    def suggest(self, model: ModelFile, free_vram_bytes: int | None) -> Suggestion:
        """See `ProfilesService.suggest`."""
        return suggest_settings(model, free_vram_bytes)
