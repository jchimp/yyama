"""The data of the Profiles screen as plain functions.

They are the texts of the form, the check of each text, and the change of the texts into a
`Profile` or into `ProfileChanges`. Nothing here touches Textual, the disk or a process, so a
test needs no screen. The form keeps its state as `FormValues`: one text per field. An empty
text means "not passed": `llama-server` uses its own default.
"""

import re
from dataclasses import dataclass

from yyama.core.errors import YyamaError
from yyama.core.flags import (
    FLAGS,
    ChoiceType,
    FlagSpec,
    FlagValue,
    ProfileFlags,
    ToggleType,
    parse_flag_value,
)
from yyama.core.schemas import DEFAULT_HOST, NAME_RULE, Profile, is_valid_name
from yyama.tui.screens.profiles_args import format_arg_line, parse_arg_line
from yyama.tui.services.profiles import (
    KEEP,
    BrokenProfile,
    Keep,
    ProfileChanges,
    ProfileRow,
    parse_gpu_layers,
)

type FormValues = dict[str, str]
"""The text of each field, by field id."""

NAME = "name"
MODEL = "model"
MMPROJ = "mmproj"
DRAFT_MODEL = "draft_model"
INSTALL = "install"
HOST = "host"
PORT = "port"
CTX_SIZE = "ctx_size"
GPU_LAYERS = "gpu_layers"
THREADS = "threads"
EXTRA_ARGS = "extra_args"

NONE_VALUE = ""
"""The value of a `Select` entry that means "none", "default install" or "default"."""

PLACEHOLDER_NAME = "preview"
"""The name that the argument preview uses while the name field has no valid name."""


def flag_field_id(spec: FlagSpec) -> str:
    """Return the id of the form field of a flag. The prefix keeps it apart from the others.

    Args:
        spec: The flag.
    """
    return f"flag-{spec.name}"


def flag_words(spec: FlagSpec) -> tuple[str, ...] | None:
    """Return the words of a flag that has fixed words (a `Select`), or None (a text field).

    Args:
        spec: The flag.
    """
    match spec.type:
        case ChoiceType(values=values):
            return values
        case ToggleType():
            return ("on", "off")
        case _:
            return None


@dataclass(frozen=True)
class FormContext:
    """What the checks need to know besides the texts.

    Attributes:
        current: The profile that is edited, or None for a new profile.
        taken_names: Names of all profile files, also the broken ones.
        model_aliases: The aliases of the local models. A model that is not in the list is
            valid while it is the model that the edited profile already has.
    """

    current: Profile | None
    taken_names: tuple[str, ...]
    model_aliases: tuple[str, ...]


def free_name(base: str, taken: tuple[str, ...]) -> str:
    """Return a profile name that starts with `base` and is not taken: `base`, `base-2`, ...

    Args:
        base: The wanted name.
        taken: The names in use. The case is ignored: on Windows `Fast.toml` and `fast.toml`
            are one file.
    """
    used = {name.lower() for name in taken}
    if base.lower() not in used:
        return base
    counter = 2
    while f"{base[:60]}-{counter}".lower() in used:
        counter += 1
    return f"{base[:60]}-{counter}"


def initial_values(
    current: Profile | None,
    *,
    model: str,
    projector: str,
    taken_names: tuple[str, ...],
    preset: bool,
) -> FormValues:
    """Return the texts that the form starts with.

    Args:
        current: The profile that is edited, or None for a new one.
        model: For a new profile, the alias of the model that is chosen at the start.
        projector: For a new profile, the projector that was pulled with the model, or "".
        taken_names: Names in use, to make a free name from the model.
        preset: True when the model came from another screen: the name is then made from it.
    """
    if current is not None:
        values: FormValues = {
            NAME: current.name,
            MODEL: current.model,
            MMPROJ: current.mmproj or NONE_VALUE,
            DRAFT_MODEL: current.draft_model or NONE_VALUE,
            INSTALL: current.install or NONE_VALUE,
            HOST: current.host,
            PORT: "" if current.port is None else str(current.port),
            CTX_SIZE: "" if current.ctx_size is None else str(current.ctx_size),
            GPU_LAYERS: "" if current.gpu_layers is None else str(current.gpu_layers),
            THREADS: "" if current.threads is None else str(current.threads),
            EXTRA_ARGS: format_arg_line(current.extra_args),
        }
        for spec in FLAGS:
            value = current.flags.get(spec.name)
            values[flag_field_id(spec)] = "" if value is None else str(value)
        return values
    values = {
        NAME: free_name(model, taken_names) if preset and model else "",
        MODEL: model,
        MMPROJ: projector,
        DRAFT_MODEL: NONE_VALUE,
        INSTALL: NONE_VALUE,
        HOST: DEFAULT_HOST,
        PORT: "",
        CTX_SIZE: "",
        GPU_LAYERS: "",
        THREADS: "",
        EXTRA_ARGS: "",
    }
    for spec in FLAGS:
        values[flag_field_id(spec)] = ""
    return values


def _whole_number_error(text: str, minimum: int, maximum: int | None, what: str) -> str | None:
    """Return why a text is not a whole number in the range, or None. Empty is valid."""
    trimmed = text.strip()
    if trimmed == "":
        return None
    valid = re.fullmatch(r"\d+", trimmed) is not None and int(trimmed) >= minimum
    if valid and maximum is not None:
        valid = int(trimmed) <= maximum
    if valid:
        return None
    if maximum is None:
        return f"The {what} must be a whole number, {minimum} or more."
    return f"The {what} must be a whole number from {minimum} to {maximum}."


def name_error(name: str, taken_names: tuple[str, ...]) -> str | None:
    """Return why a text cannot be the name of a new profile, or None.

    Args:
        name: The text.
        taken_names: The names in use. The case is ignored.
    """
    if name == "":
        return "Type a name for the profile."
    if not is_valid_name(name):
        return f"'{name}' is not a valid profile name. {NAME_RULE}"
    for other in taken_names:
        if other.lower() == name.lower():
            return f"A profile named '{other}' exists already."
    return None


def field_errors(values: FormValues, context: FormContext) -> dict[str, str]:
    """Check every field. The messages are those of the command line where there is one.

    Args:
        values: The texts of the form.
        context: The profile that is edited, the names in use and the local models.

    Returns:
        A message per field that is not valid, in the order of the form (so the first item is
        the field to focus). Empty when the form can be saved.
    """
    errors: dict[str, str] = {}

    def text(field_id: str) -> str:
        return values.get(field_id, "").strip()

    if context.current is None:
        problem = name_error(text(NAME), context.taken_names)
        if problem is not None:
            errors[NAME] = problem
    if text(MODEL) == "":
        errors[MODEL] = (
            "Choose a model. There is none: get a model file on the Hugging Face tab first."
        )
    elif text(MODEL) not in context.model_aliases and (
        context.current is None or context.current.model != text(MODEL)
    ):
        errors[MODEL] = f"No local model has the alias '{text(MODEL)}'."
    if text(HOST) == "":
        errors[HOST] = "Type the address to listen on, for example 127.0.0.1."
    for field_id, maximum, what in ((PORT, 65535, "port"), (CTX_SIZE, None, "context size")):
        problem = _whole_number_error(text(field_id), 1, maximum, what)
        if problem is not None:
            errors[field_id] = problem
    if text(GPU_LAYERS) != "":
        try:
            parse_gpu_layers(text(GPU_LAYERS))
        except YyamaError as error:
            errors[GPU_LAYERS] = error.message
    problem = _whole_number_error(text(THREADS), 1, None, "number of threads")
    if problem is not None:
        errors[THREADS] = problem
    for spec in FLAGS:
        field_id = flag_field_id(spec)
        if text(field_id) == "":
            continue
        try:
            parse_flag_value(spec, text(field_id))
        except YyamaError as error:
            errors[field_id] = error.message
    line = parse_arg_line(values.get(EXTRA_ARGS, ""))
    if line.error is not None:
        errors[EXTRA_ARGS] = line.error
    return errors


def profile_from(values: FormValues, *, name: str | None = None) -> Profile:
    """Make a `Profile` from the texts of a form that `field_errors` accepted.

    Args:
        values: The texts.
        name: The profile name. None takes it from the form.

    Raises:
        YyamaError: A text is not valid. Call `field_errors` first.
        pydantic.ValidationError: The profile is not valid in a way `field_errors` does not
            check.
    """

    def text(field_id: str) -> str:
        return values.get(field_id, "").strip()

    flags: ProfileFlags = {}
    for spec in FLAGS:
        if text(flag_field_id(spec)) != "":
            flags[spec.name] = parse_flag_value(spec, text(flag_field_id(spec)))
    return Profile.model_validate(
        {
            "name": text(NAME) if name is None else name,
            "model": text(MODEL),
            "install": text(INSTALL) or None,
            "host": text(HOST),
            "port": int(text(PORT)) if text(PORT) else None,
            "ctx_size": int(text(CTX_SIZE)) if text(CTX_SIZE) else None,
            "gpu_layers": parse_gpu_layers(text(GPU_LAYERS)) if text(GPU_LAYERS) else None,
            "threads": int(text(THREADS)) if text(THREADS) else None,
            "mmproj": text(MMPROJ) or None,
            "draft_model": text(DRAFT_MODEL) or None,
            "flags": flags,
            "extra_args": parse_arg_line(values.get(EXTRA_ARGS, "")).args,
        }
    )


def preview_profile(values: FormValues, context: FormContext) -> Profile | None:
    """Return the profile that the form would save, for the argument preview.

    A name that is not typed yet does not stop the preview: it is not part of the arguments.

    Args:
        values: The texts.
        context: The context of the checks.

    Returns:
        The profile, or None while a field other than the name is not valid.
    """
    errors = field_errors(values, context)
    errors.pop(NAME, None)
    if errors:
        return None
    name = values.get(NAME, "").strip()
    return profile_from(values, name=name if is_valid_name(name) else PLACEHOLDER_NAME)


def _pick[T](new: T, old: T) -> T | Keep:
    """Return `new` when it differs from `old`, else `KEEP`."""
    return KEEP if new == old else new


def changes_between(current: Profile, new: Profile) -> ProfileChanges:
    """Return the changes that make `current` into `new`. A field that is equal stays `KEEP`.

    Args:
        current: The profile on disk.
        new: The profile that the form describes.
    """
    set_flags: dict[str, FlagValue] = {
        name: value for name, value in new.flags.items() if current.flags.get(name) != value
    }
    unset_flags = tuple(name for name in current.flags if name not in new.flags)
    return ProfileChanges(
        model=_pick(new.model, current.model),
        install=_pick(new.install, current.install),
        host=_pick(new.host, current.host),
        port=_pick(new.port, current.port),
        ctx_size=_pick(new.ctx_size, current.ctx_size),
        gpu_layers=_pick(new.gpu_layers, current.gpu_layers),
        threads=_pick(new.threads, current.threads),
        mmproj=_pick(new.mmproj, current.mmproj),
        draft_model=_pick(new.draft_model, current.draft_model),
        set_flags=set_flags,
        unset_flags=unset_flags,
        extra_args=_pick(new.extra_args, current.extra_args),
    )


def settings_text(profile: Profile) -> str:
    """Describe what a profile sets in a few words: `ctx 8192, ngl all, 2 flags, +1 arg`.

    Args:
        profile: The profile.
    """
    parts: list[str] = []
    if profile.ctx_size is not None:
        parts.append(f"ctx {profile.ctx_size}")
    if profile.gpu_layers is not None:
        parts.append(f"ngl {profile.gpu_layers}")
    if profile.threads is not None:
        parts.append(f"threads {profile.threads}")
    if profile.flags:
        parts.append(f"{len(profile.flags)} flag{'' if len(profile.flags) == 1 else 's'}")
    if profile.extra_args:
        parts.append(f"+{len(profile.extra_args)} arg{'' if len(profile.extra_args) == 1 else 's'}")
    return ", ".join(parts) if parts else "defaults"


@dataclass(frozen=True)
class ListItem:
    """One entry of the list: a profile, or a file that cannot be read.

    Attributes:
        name: The profile name (the file name).
        row: The profile row, or None for a broken file.
        broken: The broken file, or None for a profile.
    """

    name: str
    row: ProfileRow | None = None
    broken: BrokenProfile | None = None


def list_items(rows: list[ProfileRow], broken: list[BrokenProfile]) -> list[ListItem]:
    """Put the profiles and the broken files in one list, sorted by name.

    Args:
        rows: The profiles.
        broken: The files that cannot be read.
    """
    items = [ListItem(row.profile.name, row=row) for row in rows]
    items += [ListItem(item.name, broken=item) for item in broken]
    return sorted(items, key=lambda item: item.name.lower())
