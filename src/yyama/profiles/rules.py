"""Business rules of profiles, on top of the file functions of `core.store` (PRD 4.4).

The command functions and the TUI call these. They print nothing and ask nothing.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from pydantic import ValidationError

from yyama.core.errors import YyamaError
from yyama.core.flags import FlagValue, ProfileFlags, merge_flags
from yyama.core.paths import Paths
from yyama.core.schemas import (
    DEFAULT_HOST,
    Config,
    GpuLayers,
    ModelFile,
    Profile,
    RunningServer,
    check_name,
)
from yyama.core.store import (
    delete_profile_file,
    describe_validation_error,
    list_profile_names,
    open_stores,
    profile_exists,
    read_config,
    read_profile,
    rename_profile_file,
    update_config,
    write_profile,
)
from yyama.server.liveness import live_servers


class Keep(Enum):
    """The type of `KEEP`."""

    KEEP = 0


KEEP = Keep.KEEP
"""The value of a `ProfileChanges` field that the edit leaves as it is. None clears the
field."""


@dataclass(frozen=True)
class ProfileChanges:
    """What `edit_profile` changes. A field that is `KEEP` stays as it is.

    A clearable field set to None is removed, so that `llama-server` uses its own default.
    The name changes only through `rename_profile`.
    """

    model: str | Keep = KEEP
    install: str | Keep | None = KEEP
    host: str | Keep = KEEP
    port: int | Keep | None = KEEP
    ctx_size: int | Keep | None = KEEP
    gpu_layers: GpuLayers | Keep | None = KEEP
    threads: int | Keep | None = KEEP
    mmproj: str | Keep | None = KEEP
    draft_model: str | Keep | None = KEEP
    set_flags: Mapping[str, FlagValue] = field(default_factory=dict[str, FlagValue])
    """Flag values to set. The other flags stay."""
    unset_flags: tuple[str, ...] = ()
    """Names of flags to remove."""
    extra_args: list[str] | Keep = KEEP
    """Replaces the extra arguments. An empty list removes them."""

    def changed_fields(self) -> list[str]:
        """Return the names of the fields that this edit changes."""
        names = [
            name
            for name in (
                "model",
                "install",
                "host",
                "port",
                "ctx_size",
                "gpu_layers",
                "threads",
                "mmproj",
                "draft_model",
                "extra_args",
            )
            if getattr(self, name) is not KEEP
        ]
        if self.set_flags or self.unset_flags:
            names.append("flags")
        return names


@dataclass(frozen=True)
class BrokenProfile:
    """A profile file that cannot be used."""

    name: str
    file: Path
    error: str


@dataclass(frozen=True)
class ProfileRow:
    """One profile for a list.

    Attributes:
        profile: The profile.
        is_default: True when `default_profile` of the config names it.
        running: True when a live server of this name is recorded. Records of servers
            that ended are removed on the way (`yyama.server.liveness.live_servers`).
    """

    profile: Profile
    is_default: bool
    running: bool


@dataclass(frozen=True)
class ProfileList:
    """The result of `list_profiles`."""

    default_profile: str | None
    rows: list[ProfileRow]
    broken: list[BrokenProfile]


@dataclass(frozen=True)
class RenameResult:
    """The result of `rename_profile`. `default_updated` is True when the default followed."""

    profile: Profile
    default_updated: bool


@dataclass(frozen=True)
class DeletePlan:
    """What a delete does. `was_default` is True when `default_profile` names the profile."""

    file: Path
    was_default: bool


def parse_gpu_layers(text: str) -> GpuLayers:
    """Read the text of `--gpu-layers`: `auto`, `all` or a whole number from 0.

    Args:
        text: The text typed by the user.

    Raises:
        YyamaError: The text is none of these.
    """
    word = text.strip().lower()
    if word == "auto" or word == "all":
        return word
    if word.isascii() and word.isdigit():
        return int(word)
    raise YyamaError(
        f"The number of GPU layers must be a whole number, 0 or more, or 'auto' or 'all', "
        f"but it is '{text}'."
    )


def _validated(data: Mapping[str, object], context: str) -> Profile:
    try:
        return Profile.model_validate(data)
    except ValidationError as error:
        raise YyamaError(f"{context} is not valid: {describe_validation_error(error)}") from error


def _running_servers(paths: Paths) -> list[RunningServer]:
    # Not a plain read of state.json: the record of a crashed server must not block a
    # rename or a delete, or show as running.
    return live_servers(paths)


def assert_profile_not_running(paths: Paths, name: str, action: str) -> None:
    """Refuse a change to a profile that a running server was started from.

    The record of the server holds the profile name. After a rename or a delete, `stop` and
    `logs` with that name would not find the server. A dry run calls this too, so that it shows
    what the real run does.

    Args:
        paths: The locations.
        name: The profile name.
        action: The verb for the message, for example "rename" or "delete".

    Raises:
        YyamaError: A live server has this name.
    """
    users = [server for server in _running_servers(paths) if server.name == name]
    if not users:
        return
    server = users[0]
    raise YyamaError(
        f"Cannot {action} the profile '{name}': it is used by the running server "
        f"'{server.name}' (PID {server.pid}).",
        f"Stop it first: yyama stop {server.name}",
    )


def _aliases(models: list[ModelFile], kind: str) -> str:
    return ", ".join(sorted((m.alias for m in models if m.kind == kind), key=str.lower))


def check_references(
    paths: Paths,
    *,
    model: str | None = None,
    mmproj: str | None = None,
    draft_model: str | None = None,
    install: str | None = None,
) -> None:
    """Check that what a profile points at exists. A value of None is not checked.

    The model and the draft model must be models, and the projector must be a projector.
    Without this check a wrong alias is accepted now and fails at `run`.

    Args:
        paths: The locations.
        model: A model alias.
        mmproj: A projector alias.
        draft_model: A draft model alias.
        install: An install id.

    Raises:
        YyamaError: A reference does not exist or has the wrong kind. The message lists what
            exists.
    """
    stores = open_stores(paths)
    roles = (
        (model, "model", "model"),
        (draft_model, "draft model", "model"),
        (mmproj, "projector", "mmproj"),
    )
    if any(alias is not None for alias, _, _ in roles):
        models = stores.models.read().models
        by_alias = {item.alias: item for item in models}
        for alias, label, kind in roles:
            if alias is None:
                continue
            found = by_alias.get(alias)
            if found is None:
                known = _aliases(models, kind)
                if known:
                    hint = f"Known aliases: {known}."
                elif kind == "mmproj":
                    hint = "There is no local projector. Use `yyama pull` to get one."
                else:
                    hint = "There are no local models. Use `yyama pull` first."
                raise YyamaError(f"No local {label} has the alias '{alias}'.", hint)
            if found.kind != kind:
                if kind == "mmproj":
                    raise YyamaError(f"'{alias}' is a model, not a multimodal projector.")
                raise YyamaError(
                    f"'{alias}' is a multimodal projector, not a model.",
                    "Use it as the projector of a profile (--mmproj).",
                )
    if install is not None:
        ids = [item.id for item in stores.installs.read().installs]
        if install not in ids:
            hint = (
                f"Installed: {', '.join(sorted(ids, key=str.lower))}."
                if ids
                else "Nothing is installed. Use `yyama llama install`."
            )
            raise YyamaError(f"No llama.cpp install has the id '{install}'.", hint)


def missing_file_warning(paths: Paths, alias: str) -> str | None:
    """Return a warning when the record of a model exists but its file is not on disk.

    A profile can point at such a model: the file can be back before the next `run`. The
    command accepts it and tells the user.

    Args:
        paths: The locations.
        alias: A model, projector or draft model alias.

    Returns:
        The warning text (without the `Warning:` prefix), or None.
    """
    for item in open_stores(paths).models.read().models:
        if item.alias == alias:
            path = paths.model_path(item.file)
            if path.is_file():
                return None
            return (
                f"the file of the model '{alias}' was not found ({path}). "
                "The profile cannot start until the file is back."
            )
    return None


def create_profile(
    paths: Paths,
    *,
    name: str,
    model: str,
    install: str | None = None,
    host: str = DEFAULT_HOST,
    port: int | None = None,
    ctx_size: int | None = None,
    gpu_layers: GpuLayers | None = None,
    threads: int | None = None,
    mmproj: str | None = None,
    draft_model: str | None = None,
    flags: ProfileFlags | None = None,
    extra_args: list[str] | None = None,
) -> Profile:
    """Create a profile file.

    Args:
        paths: The locations.
        name: The profile name. It becomes the file name.
        model: Alias of a model in `models.json`.
        install: Install id, or None for the default install.
        host: The address to listen on.
        port: A fixed port, or None for a free port at start.
        ctx_size: Context size, or None for the `llama-server` default.
        gpu_layers: Layers on the GPU, or None for the `llama-server` default.
        threads: CPU threads, or None for the `llama-server` default.
        mmproj: Alias of a projector.
        draft_model: Alias of a draft model.
        flags: Values of the common flags.
        extra_args: Arguments passed to `llama-server` unchanged.

    Returns:
        The profile as written.

    Raises:
        YyamaError: A field is not valid, a profile of this name exists, or a model alias or
            the install id does not exist.
    """
    check_name(name, "profile name")
    check_name(model, "model alias")
    profile = _validated(
        {
            "name": name,
            "model": model,
            "install": install,
            "host": host,
            "port": port,
            "ctx_size": ctx_size,
            "gpu_layers": gpu_layers,
            "threads": threads,
            "mmproj": mmproj,
            "draft_model": draft_model,
            "flags": dict(flags or {}),
            "extra_args": list(extra_args or []),
        },
        f"The profile '{name}'",
    )
    if profile_exists(paths, name):
        raise YyamaError(
            f"A profile '{name}' exists already.", "Use `yyama profile edit` to change it."
        )
    check_references(
        paths,
        model=profile.model,
        mmproj=profile.mmproj,
        draft_model=profile.draft_model,
        install=profile.install,
    )
    write_profile(paths, profile)
    return profile


def edit_profile(paths: Paths, name: str, changes: ProfileChanges) -> Profile:
    """Change fields of a profile.

    Only what changes is checked against the records. A profile whose model was removed later
    can still be edited, for example to give it another port or to point it at a model that
    exists.

    There is no lock around the read and the write, as for every profile file: two edits at
    the same moment keep the last one. The file is never half written.

    Args:
        paths: The locations.
        name: The profile name.
        changes: The changes. See `ProfileChanges`.

    Returns:
        The profile as written.

    Raises:
        YyamaError: The profile does not exist or is not valid, the result is not valid, or a
            changed reference does not exist.
    """
    current = read_profile(paths, name)
    data: dict[str, object] = dict(current.model_dump())
    scalars = (
        "model",
        "install",
        "host",
        "port",
        "ctx_size",
        "gpu_layers",
        "threads",
        "mmproj",
        "draft_model",
    )
    for key in scalars:
        value = getattr(changes, key)
        if value is not KEEP:
            data[key] = value
    if changes.set_flags or changes.unset_flags:
        data["flags"] = merge_flags(current.flags, changes.set_flags.items(), changes.unset_flags)
    if changes.extra_args is not KEEP:
        data["extra_args"] = list(changes.extra_args)
    if changes.model is not KEEP:
        check_name(changes.model, "model alias")
    profile = _validated(data, f"The profile '{name}'")
    check_references(
        paths,
        model=None if profile.model == current.model else profile.model,
        mmproj=None if profile.mmproj in (None, current.mmproj) else profile.mmproj,
        draft_model=(
            None if profile.draft_model in (None, current.draft_model) else profile.draft_model
        ),
        install=None if profile.install in (None, current.install) else profile.install,
    )
    write_profile(paths, profile)
    return profile


def rename_profile(paths: Paths, old: str, new: str) -> RenameResult:
    """Rename a profile and move `default_profile` with it.

    The file is renamed first; a crash before the config change leaves a default that names a
    profile that does not exist, which `profile default` shows and the user can fix.

    Args:
        paths: The locations.
        old: The current name.
        new: The new name.

    Raises:
        YyamaError: A name is not valid, the profile does not exist, the new name is taken, or
            a running server was started from the profile.
    """
    check_name(new, "profile name")
    if new == old:
        raise YyamaError(f"The new name is the same as the old name ('{old}').")
    assert_profile_not_running(paths, old, "rename")
    rename_profile_file(paths, old, new)
    moved = False

    def follow(config: Config) -> Config:
        nonlocal moved
        if config.default_profile == old:
            config.default_profile = new
            moved = True
        return config

    update_config(paths, follow)
    return RenameResult(read_profile(paths, new), moved)


def plan_delete(paths: Paths, name: str) -> DeletePlan:
    """Check that a profile can be deleted and say what the delete does.

    Call it before the confirmation, also for a dry run.

    Args:
        paths: The locations.
        name: The profile name.

    Raises:
        YyamaError: The profile does not exist, or a running server was started from it.
    """
    file = paths.profile_file(name)
    if not file.is_file():
        raise YyamaError(f"There is no profile '{name}'.", "Use `yyama list` to see the profiles.")
    assert_profile_not_running(paths, name, "delete")
    return DeletePlan(file, read_config(paths).default_profile == name)


def delete_profile(paths: Paths, name: str) -> DeletePlan:
    """Delete a profile file and clear `default_profile` when it names the profile.

    The file is not parsed, so a profile that is not valid can be deleted too.

    Args:
        paths: The locations.
        name: The profile name.

    Returns:
        What was done.

    Raises:
        YyamaError: The profile does not exist, or a running server was started from it.
    """
    plan = plan_delete(paths, name)
    delete_profile_file(paths, name)

    def clear(config: Config) -> Config:
        if config.default_profile == name:
            config.default_profile = None
        return config

    update_config(paths, clear)
    return plan


def get_default_profile(paths: Paths) -> str | None:
    """Return the name in `default_profile`, or None. The profile may not exist."""
    return read_config(paths).default_profile


def set_default_profile(paths: Paths, name: str) -> Profile:
    """Set `default_profile`.

    Args:
        paths: The locations.
        name: The profile name.

    Returns:
        The profile.

    Raises:
        YyamaError: The profile does not exist or is not valid: a default that cannot start
            is of no use.
    """
    profile = read_profile(paths, name)

    def set_name(config: Config) -> Config:
        config.default_profile = name
        return config

    update_config(paths, set_name)
    return profile


def list_profiles(paths: Paths) -> ProfileList:
    """List the profiles with default and running marks.

    A file that cannot be read does not stop the list: it goes to `broken`, so that one bad
    file cannot hide the good ones.

    Args:
        paths: The locations.
    """
    default = get_default_profile(paths)
    running = {server.name for server in _running_servers(paths)}
    rows: list[ProfileRow] = []
    broken: list[BrokenProfile] = []
    for name in list_profile_names(paths):
        try:
            profile = read_profile(paths, name)
        except YyamaError as error:
            broken.append(BrokenProfile(name, paths.profile_file(name), error.message))
            continue
        rows.append(ProfileRow(profile, name == default, name in running))
    return ProfileList(default, rows, broken)


def ensure_model_profile(paths: Paths, alias: str) -> Profile:
    """Return the profile for `run <model-alias>` (PRD 4.5).

    A profile of that name is returned unchanged, also when the user edited it. Else a profile
    with the alias as its name and default settings is created. The projector that was pulled
    with the model goes into it, when its record still exists.

    Args:
        paths: The locations.
        alias: A model alias.

    Raises:
        YyamaError: The alias is not valid, there is no such model, or the existing profile
            file is not valid.
    """
    check_name(alias, "model alias")
    if profile_exists(paths, alias):
        return read_profile(paths, alias)
    models = open_stores(paths).models.read().models
    link = next((item.mmproj for item in models if item.alias == alias), None)
    mmproj = link if link is not None and any(item.alias == link for item in models) else None
    return create_profile(paths, name=alias, model=alias, mmproj=mmproj)
