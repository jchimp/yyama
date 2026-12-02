"""Catalog of the `llama-server` flags that a profile has a typed field for.

Every other flag goes into the extra arguments of the profile.

The names, value ranges and choices were taken from `llama-server --help` of llama.cpp
b12774 (`LLAMA_CPP_RELEASE_CHECKED`). llama.cpp renames and removes flags between releases
(`--mlock` and `--no-mmap` became `--load-mode`), so check this list against a new release
before you add to it.
"""

import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Literal, TypeGuard

from yyama.core.errors import YyamaError

LLAMA_CPP_RELEASE_CHECKED = "b12774"
"""The llama.cpp release whose `llama-server --help` the catalog was checked against."""

type FlagGroup = Literal["Sampling", "Output", "Chat", "Performance", "Draft"]

FLAG_GROUPS: tuple[FlagGroup, ...] = ("Sampling", "Output", "Chat", "Performance", "Draft")
"""The groups in the order of the profile form."""

type FlagValue = int | float | str
"""A parsed flag value. A flag that is absent gets the default of `llama-server`."""

type ProfileFlags = dict[str, FlagValue]
"""The flag values of a profile, by flag name (without `--`)."""


@dataclass(frozen=True)
class IntType:
    """A whole number, `minimum` or more, except the numbers in `excluded`.

    `excluded` is for a number that `llama-server` refuses inside its range: `--parallel 0`.
    """

    minimum: int
    excluded: tuple[int, ...] = ()


@dataclass(frozen=True)
class FloatType:
    """A number, in the range when one is given.

    `minimum_exclusive` is for a flag that refuses the minimum itself: `--repeat-penalty 0`.
    """

    minimum: float | None = None
    maximum: float | None = None
    minimum_exclusive: bool = False


@dataclass(frozen=True)
class ChoiceType:
    """One of fixed words, passed as the value: `--flash-attn on`."""

    values: tuple[str, ...]


@dataclass(frozen=True)
class ToggleType:
    """`on` passes the flag, `off` passes its `--no-` form: `--jinja` or `--no-jinja`."""


@dataclass(frozen=True)
class LayersType:
    """A number of layers, `auto` or `all`, as `-ngl` takes it."""


@dataclass(frozen=True)
class TextType:
    """Any text that is not empty."""


type FlagType = IntType | FloatType | ChoiceType | ToggleType | LayersType | TextType


@dataclass(frozen=True)
class FlagSpec:
    """One common flag.

    Attributes:
        name: The long name without `--`. It is also the key in the profile file and in `--set`.
        label: Label of the field in the TUI form. At most 18 characters.
        group: The group of the field in the TUI form.
        type: How the text of a value is read and checked.
        help: One line for the form and the help. The default of `llama-server` is in it.
    """

    name: str
    label: str
    group: FlagGroup
    type: FlagType
    help: str


_CACHE_TYPES = ("f32", "f16", "bf16", "f8_e4m3", "q8_0", "q4_0", "q4_1", "iq4_nl", "q5_0", "q5_1")
_ON_OFF_AUTO = ("on", "off", "auto")

FLAGS: tuple[FlagSpec, ...] = (
    FlagSpec(
        "temp",
        "Temperature",
        "Sampling",
        FloatType(minimum=0),
        "Sampling temperature. Default 0.80.",
    ),
    FlagSpec(
        "top-k",
        "Top K",
        "Sampling",
        IntType(0),
        "Top-k sampling. Default 40; 0 turns it off.",
    ),
    FlagSpec(
        "top-p",
        "Top P",
        "Sampling",
        FloatType(0, 1),
        "Top-p sampling, 0 to 1. Default 0.95; 1.0 turns it off.",
    ),
    FlagSpec(
        "min-p",
        "Min P",
        "Sampling",
        FloatType(0, 1),
        "Min-p sampling, 0 to 1. Default 0.05; 0.0 turns it off.",
    ),
    FlagSpec(
        "repeat-penalty",
        "Repeat penalty",
        "Sampling",
        FloatType(minimum=0, minimum_exclusive=True),
        "Penalty for a repeated sequence of tokens. Default 1.00, which turns it off.",
    ),
    FlagSpec(
        "presence-penalty",
        "Presence penalty",
        "Sampling",
        FloatType(),
        "Penalty for a token that is already in the text. Default 0.00, which turns it off.",
    ),
    FlagSpec(
        "seed",
        "Seed",
        "Sampling",
        IntType(-1),
        "Random seed. Default -1: a new random seed each time.",
    ),
    FlagSpec(
        "n-predict",
        "Max tokens",
        "Output",
        IntType(-1),
        "Most tokens in one answer (-n). Default -1: no limit.",
    ),
    FlagSpec(
        "reasoning",
        "Reasoning",
        "Output",
        ChoiceType(_ON_OFF_AUTO),
        "Thinking in the chat. Default auto: from the chat template.",
    ),
    FlagSpec(
        "reasoning-budget",
        "Reasoning budget",
        "Output",
        IntType(-1),
        "Tokens for thinking. Default -1: no limit; 0 ends thinking at once.",
    ),
    FlagSpec(
        "jinja",
        "Jinja template",
        "Chat",
        ToggleType(),
        "The Jinja engine for the chat template (--jinja, --no-jinja). Default on.",
    ),
    FlagSpec(
        "alias",
        "API model name",
        "Chat",
        TextType(),
        "The model name that the API shows (-a), comma-separated for more than one.",
    ),
    FlagSpec(
        "n-cpu-moe",
        "MoE layers on CPU",
        "Performance",
        IntType(0),
        "Keep the Mixture of Experts weights of the first N layers in RAM, not VRAM.",
    ),
    FlagSpec(
        "flash-attn",
        "Flash attention",
        "Performance",
        ChoiceType(_ON_OFF_AUTO),
        "Flash Attention (-fa). Default auto.",
    ),
    FlagSpec(
        "cache-type-k",
        "KV cache type K",
        "Performance",
        ChoiceType(_CACHE_TYPES),
        "Data type of the K cache (-ctk). Default f16. q8_0 uses about half the memory.",
    ),
    FlagSpec(
        "cache-type-v",
        "KV cache type V",
        "Performance",
        ChoiceType(_CACHE_TYPES),
        "Data type of the V cache (-ctv). Default f16. A quantized V needs flash attention.",
    ),
    FlagSpec(
        "batch-size",
        "Batch size",
        "Performance",
        IntType(1),
        "Logical maximum batch size (-b). Default 2048.",
    ),
    FlagSpec(
        "ubatch-size",
        "Micro batch size",
        "Performance",
        IntType(1),
        "Physical maximum batch size (-ub). Default 512.",
    ),
    FlagSpec(
        "parallel",
        "Parallel slots",
        "Performance",
        IntType(-1, excluded=(0,)),
        "Number of server slots (-np). The context is divided between them. Default -1: auto.",
    ),
    FlagSpec(
        "load-mode",
        "Load mode",
        "Performance",
        ChoiceType(("auto", "none", "mmap", "mlock", "mmap+mlock", "dio")),
        "How the model is loaded (-lm). mlock keeps it in RAM. Default auto.",
    ),
    FlagSpec(
        "spec-type",
        "Speculative type",
        "Draft",
        TextType(),
        "Types of speculative decoding, comma-separated, for example draft-dspark.",
    ),
    FlagSpec(
        "spec-draft-n-max",
        "Draft tokens max",
        "Draft",
        IntType(0),
        "Tokens to draft for speculative decoding. Default 3.",
    ),
    FlagSpec(
        "n-gpu-layers-draft",
        "Draft GPU layers",
        "Draft",
        LayersType(),
        "Draft model layers on the GPU (-ngld): a number, 'auto' or 'all'. Default auto.",
    ),
)

_BY_NAME: dict[str, FlagSpec] = {spec.name: spec for spec in FLAGS}

# Python's int() and float() also accept "1e3", "inf", "nan" and "1_000". The flag values
# must be plain decimal numbers, so the text is checked first.
_INT_TEXT = re.compile(r"-?\d+")
_NUMBER_TEXT = re.compile(r"-?(\d+\.?\d*|\.\d+)")


def find_flag(name: str) -> FlagSpec | None:
    """Return the spec of a flag.

    Args:
        name: The flag name without `--`.

    Returns:
        The spec, or None when the catalog has no such flag.
    """
    return _BY_NAME.get(name)


def _accepted(flag_type: FlagType) -> str:
    """Describe the values that a flag of this type accepts, for a message."""
    match flag_type:
        case IntType(minimum=minimum, excluded=excluded):
            text = f"a whole number, {minimum} or more"
            if excluded:
                text += f", but not {', '.join(str(number) for number in excluded)}"
            return text
        case FloatType(minimum=minimum, minimum_exclusive=True) if minimum is not None:
            return f"a number greater than {_number(minimum)}"
        case FloatType(minimum=minimum, maximum=maximum):
            if minimum is not None and maximum is not None:
                return f"a number from {_number(minimum)} to {_number(maximum)}"
            if minimum is not None:
                return f"a number, {_number(minimum)} or more"
            if maximum is not None:
                return f"a number, {_number(maximum)} or less"
            return "a number"
        case ChoiceType(values=values):
            return f"one of {', '.join(values)}"
        case ToggleType():
            return "on or off"
        case LayersType():
            return "a whole number, 0 or more, or 'auto' or 'all'"
        case TextType():
            return "a text"


def _number(value: float) -> str:
    """Write a range limit without a needless `.0`: 0, not 0.0."""
    return str(int(value)) if float(value).is_integer() else str(value)


def _is_int(value: object) -> TypeGuard[int]:
    # bool is a subclass of int, but `temp = true` in a profile file is an error, not 1.
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> TypeGuard[int | float]:
    if isinstance(value, float):
        return math.isfinite(value)
    return _is_int(value)


def flag_value_error(spec: FlagSpec, value: object) -> str | None:
    """Check a stored or parsed value against its flag.

    It is used for the profile file, which a user can edit by hand, and for the parsed text of
    a form field.

    Args:
        spec: The flag.
        value: The value to check.

    Returns:
        Why the value is not valid, or None when it is valid.
    """
    ok: bool
    match spec.type:
        case IntType(minimum=minimum, excluded=excluded):
            ok = _is_int(value) and value >= minimum and value not in excluded
        case FloatType(minimum=minimum, maximum=maximum, minimum_exclusive=exclusive):
            ok = (
                _is_number(value)
                and (minimum is None or value > minimum or (value == minimum and not exclusive))
                and (maximum is None or value <= maximum)
            )
        case ChoiceType(values=values):
            ok = isinstance(value, str) and value in values
        case ToggleType():
            ok = value in ("on", "off")
        case LayersType():
            ok = value in ("auto", "all") or (_is_int(value) and value >= 0)
        case TextType():
            # An empty text is no value: the flag is then left out.
            ok = isinstance(value, str) and value.strip() != ""
    return None if ok else f"The value of --{spec.name} must be {_accepted(spec.type)}."


def parse_flag_value(spec: FlagSpec, text: str) -> FlagValue:
    """Read the text of a flag value, as typed in `--set` or in a form field.

    Args:
        spec: The flag.
        text: The text. Space at the start and the end is ignored.

    Returns:
        An int for a whole-number flag (and a number of layers), a float for a number flag,
        a lower-case word for a choice or a toggle, else the text.

    Raises:
        YyamaError: The value is not valid. The message names the flag and what it accepts.
    """
    trimmed = text.strip()
    value: FlagValue = trimmed
    match spec.type:
        case IntType():
            value = int(trimmed) if _INT_TEXT.fullmatch(trimmed) else trimmed
        case FloatType():
            value = float(trimmed) if _NUMBER_TEXT.fullmatch(trimmed) else trimmed
        case LayersType() if _INT_TEXT.fullmatch(trimmed):
            value = int(trimmed)
        case ChoiceType() | ToggleType() | LayersType():
            value = trimmed.lower()
        case TextType():
            pass
    error = flag_value_error(spec, value)
    if error is not None:
        raise YyamaError(error)
    return value


def _require_flag(name: str) -> FlagSpec:
    spec = find_flag(name)
    if spec is None:
        known = ", ".join(item.name for item in FLAGS)
        raise YyamaError(
            f"'{name}' is not a flag with a profile field. Known flags: {known}.",
            "Put any other llama-server flag after '--' as an extra argument.",
        )
    return spec


def flag_name(text: str) -> str:
    """Check a flag name, for example from `--unset`.

    Args:
        text: The name, with or without the leading `--`.

    Returns:
        The name without `--`.

    Raises:
        YyamaError: The catalog has no such flag. The message lists the known names.
    """
    name = text.strip().removeprefix("--")
    _require_flag(name)
    return name


def parse_flag_assignment(text: str) -> tuple[str, FlagValue]:
    """Read `name=value`, from `profile create` or `profile edit --set`.

    Args:
        text: For example `temp=0.7` or `--top-p=0.9`. The value can contain `=`.

    Returns:
        The flag name (without `--`) and the parsed value.

    Raises:
        YyamaError: The text has no `=`, the name is not in the catalog, or the value is not
            valid.
    """
    name_text, equals, value_text = text.partition("=")
    if not equals or not name_text.strip():
        raise YyamaError(f"Expected <flag>=<value>, for example temp=0.7, but got '{text}'.")
    name = flag_name(name_text)
    return name, parse_flag_value(_require_flag(name), value_text)


def validate_profile_flags(flags: Mapping[str, object]) -> ProfileFlags:
    """Check the `flags` table of a profile file.

    Args:
        flags: Flag name to value, as read from the file.

    Returns:
        The same values, typed.

    Raises:
        ValueError: A name is not in the catalog, or a value is not valid. All problems are in
            the message. (ValueError, not YyamaError, so that Pydantic reports it as a field
            error.)
    """
    problems: list[str] = []
    checked: ProfileFlags = {}
    for name, value in flags.items():
        spec = find_flag(name)
        if spec is None:
            problems.append(
                f"'{name}' is not a flag with a profile field. Move it to the extra arguments."
            )
            continue
        error = flag_value_error(spec, value)
        if error is not None:
            problems.append(error)
            continue
        # flag_value_error accepted it, so it is one of the FlagValue types.
        if isinstance(value, int | float | str):
            checked[name] = value
    if problems:
        raise ValueError(" ".join(problems))
    return checked


def flag_args(flags: Mapping[str, FlagValue] | None) -> list[str]:
    """Convert flag values to `llama-server` arguments.

    Args:
        flags: The flag values of a profile. None or empty gives no arguments.

    Returns:
        The arguments in catalog order: `--temp 0.7`, and for a toggle `--jinja` or
        `--no-jinja`. A flag that is absent is not passed, so `llama-server` uses its default.
    """
    if not flags:
        return []
    args: list[str] = []
    for spec in FLAGS:
        value = flags.get(spec.name)
        if value is None:
            continue
        if isinstance(spec.type, ToggleType):
            args.append(f"--{spec.name}" if value == "on" else f"--no-{spec.name}")
        else:
            args.extend((f"--{spec.name}", str(value)))
    return args


def merge_flags(
    current: Mapping[str, FlagValue] | None,
    set_values: Iterable[tuple[str, FlagValue]],
    unset_names: Iterable[str],
) -> ProfileFlags:
    """Apply `--set` and `--unset` of `profile edit` to the flags of a profile.

    Args:
        current: The flags now.
        set_values: Pairs from `parse_flag_assignment`.
        unset_names: Names from `flag_name`.

    Returns:
        The new flags (a new dict; `current` is not changed). Empty when none is left.

    Raises:
        YyamaError: A name is both set and unset. The order of the two options on the command
            line is lost, so the intent is not clear.
    """
    to_set = list(set_values)
    to_unset = set(unset_names)
    for name, _ in to_set:
        if name in to_unset:
            raise YyamaError(f"--set and --unset both name '{name}'. Use one of them.")
    merged: ProfileFlags = dict(current or {})
    for name, value in to_set:
        merged[name] = value
    for name in to_unset:
        merged.pop(name, None)
    return merged
