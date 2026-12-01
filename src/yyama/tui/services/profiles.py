"""Profiles for the TUI (PRD 4.4): the protocol and the real adapter.

The Profiles screen (ROADMAP row 14) owns this module. Add a function here, in the protocol and
in the adapter, and in `tests/tui/fakes/profiles.py`.
"""

from dataclasses import dataclass
from typing import Protocol

from yyama.core.schemas import Install, ModelFile, Profile
from yyama.core.store import read_profile
from yyama.files.records import ModelEntry, list_models
from yyama.installer.install import list_installs
from yyama.metrics.hardware import sample_hardware
from yyama.metrics.types import HardwareSample
from yyama.profiles.args import preview_args
from yyama.profiles.rules import (
    KEEP,
    BrokenProfile,
    DeletePlan,
    Keep,
    ProfileChanges,
    ProfileList,
    ProfileRow,
    RenameResult,
    create_profile,
    delete_profile,
    edit_profile,
    list_profiles,
    parse_gpu_layers,
    plan_delete,
    rename_profile,
    set_default_profile,
)
from yyama.profiles.suggest import Suggestion, suggest_settings
from yyama.tui.services.common import PathsSource

# The Profiles screen reads these through this module, so that it imports no feature module.
__all__ = [
    "KEEP",
    "BrokenProfile",
    "DeletePlan",
    "FormChoices",
    "Keep",
    "ProfileChanges",
    "ProfileList",
    "ProfileRow",
    "ProfilesService",
    "RealProfiles",
    "RenameResult",
    "Suggestion",
    "most_free_vram",
    "parse_gpu_layers",
]


@dataclass(frozen=True)
class FormChoices:
    """What the profile form can choose from.

    Attributes:
        models: The local files of kind `model`, by alias. Also the choices of the draft model.
        projectors: The local files of kind `mmproj`, by alias.
        installs: The recorded llama.cpp installs.
        default_install: The id of the default install, or None.
    """

    models: list[ModelEntry]
    projectors: list[ModelEntry]
    installs: list[Install]
    default_install: str | None


def most_free_vram(sample: HardwareSample) -> int | None:
    """Return the free VRAM of the GPU with the most free memory.

    Args:
        sample: One hardware sample.

    Returns:
        Bytes, or None when no GPU gave both its total and its used memory.
    """
    free = [
        gpu.vram_total_bytes - gpu.vram_used_bytes
        for gpu in sample.gpus
        if gpu.vram_total_bytes is not None and gpu.vram_used_bytes is not None
    ]
    return max(free) if free else None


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
            free_vram_bytes: Free VRAM from `free_vram_bytes()`, or None with no GPU.
        """
        ...

    def form_choices(self) -> FormChoices:
        """List the local files and the installs that the form offers.

        Raises:
            YyamaError: A record file is not valid.
        """
        ...

    def free_vram_bytes(self) -> int | None:
        """Read the free VRAM of the GPU with the most free memory, or None with no GPU.

        Slow (it samples the hardware): call it from a worker.
        """
        ...

    def preview(self, profile: Profile) -> list[str]:
        """Build the `llama-server` arguments of a profile, with placeholders for the paths.

        Pure and fast: no disk, no process.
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

    def form_choices(self) -> FormChoices:
        """See `ProfilesService.form_choices`."""
        paths = self._paths()
        entries = list_models(paths)
        installs = list_installs(paths)
        return FormChoices(
            models=[entry for entry in entries if entry.model.kind == "model"],
            projectors=[entry for entry in entries if entry.model.kind == "mmproj"],
            installs=installs.installs,
            default_install=installs.default_install,
        )

    def free_vram_bytes(self) -> int | None:
        """See `ProfilesService.free_vram_bytes`."""
        return most_free_vram(sample_hardware())

    def preview(self, profile: Profile) -> list[str]:
        """See `ProfilesService.preview`."""
        return preview_args(profile)
