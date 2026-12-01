"""Aliases of GGUF files: how one is derived from a file name, and how it is made unique.

The rules are those of the reference application `llamallama`.
"""

import re
from collections.abc import Iterable
from pathlib import PurePosixPath, PureWindowsPath

GGUF_EXTENSION = re.compile(r"\.gguf$", re.IGNORECASE)

PART_PATTERN = re.compile(
    r"^(?P<stem>.*)-(?P<number>\d{5})-of-(?P<total>\d{5})\.gguf$", re.IGNORECASE
)
"""llama.cpp split naming: `<name>-00001-of-00003.gguf`."""

MAX_ALIAS_LENGTH = 64
"""The length limit of a `Name` (see `core.schemas.NAME_PATTERN`)."""

_FALLBACK_ALIAS = "model"


def derive_alias(file: str) -> str:
    r"""Make a valid alias from a file name.

    The alias is lower case, because people type it on the command line. The `.gguf`
    extension and the part suffix of a split file (`-00001-of-00003`) are removed. Every run
    of characters that the name rule does not allow becomes one `-`.

    Args:
        file: A file name or a path, with `/` or `\` as separator.

    Returns:
        An alias that follows the name rule. `model` when nothing is left of the name.
        The result may be in use already: see `unique_alias`.
    """
    # PureWindowsPath splits at both separators.
    name = PureWindowsPath(PurePosixPath(file).name).name
    part = PART_PATTERN.match(name)
    stem = part.group("stem") if part else GGUF_EXTENSION.sub("", name)
    cleaned = re.sub(r"[^a-z0-9._-]+", "-", stem.lower())
    cleaned = re.sub(r"^[^a-z0-9]+", "", cleaned)[:MAX_ALIAS_LENGTH]
    cleaned = re.sub(r"[-._]+$", "", cleaned)
    return cleaned or _FALLBACK_ALIAS


def unique_alias(base: str, taken: Iterable[str]) -> str:
    """Make an alias that no other file has, by adding `-2`, `-3`, and so on.

    The comparison ignores case: `Foo` and `foo` are too easy to mix up on a command line.

    Args:
        base: The wanted alias, for example from `derive_alias`.
        taken: The aliases that exist.

    Returns:
        `base` when it is free, else `base-2`, `base-3`, ... cut so that the result is not
        longer than the limit.
    """
    used = {alias.lower() for alias in taken}
    if base.lower() not in used:
        return base
    counter = 2
    while True:
        suffix = f"-{counter}"
        candidate = f"{base[: MAX_ALIAS_LENGTH - len(suffix)]}{suffix}"
        if candidate.lower() not in used:
            return candidate
        counter += 1
