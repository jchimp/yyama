"""Read the metadata of one GGUF file with the `gguf` library.

This is the only module of yyama that imports `gguf` for reading, so the rest of the code
does not depend on the types of that library.

`gguf.GGUFReader` memory-maps the whole file (`numpy.memmap`) and parses only the header,
the key/value block and the tensor table. It does not read tensor data: the tensor objects
hold lazy views of the map. A multi-gigabyte file opens in milliseconds and needs almost no
memory. See `tests/files/test_gguf_meta.py`, which checks this on a 3 GiB file.
"""

import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from gguf import GGUFReader

# `gguf` is imported in the functions that read, not at the top: it loads numpy (about 0.1 s),
# and `ps`, `run` and the TUI import this module through the file records but read a file
# only when a scan finds a new one.


@cache
def _file_type_names() -> dict[int, str]:
    from gguf import LlamaFileType

    return {
        # `MOSTLY_Q4_K_M` is `Q4_K_M`, and `ALL_F32` is `F32`: the names that people use.
        member.value: re.sub(r"^(MOSTLY|ALL)_", "", member.name)
        for member in LlamaFileType
    }


@dataclass(frozen=True)
class GgufMetadata:
    """The few metadata values that yyama stores. A value that is not in the file is None."""

    display_name: str | None = None
    """`general.name`."""
    architecture: str | None = None
    """`general.architecture`, for example `llama`."""
    context_length: int | None = None
    """`<architecture>.context_length`."""
    block_count: int | None = None
    """`<architecture>.block_count`: the number of layers."""
    quantization: str | None = None
    """Name of `general.file_type`, for example `Q4_K_M`."""


class GgufReadError(Exception):
    """The file is not a GGUF file that `gguf` can parse.

    The message says why, in one line, and is fit to show to the user.
    """


def quantization_name(file_type: int) -> str:
    """Return the name of a `general.file_type` number.

    Args:
        file_type: The value from the file, from the `llama_ftype` enum of llama.cpp.

    Returns:
        For example `Q4_K_M`. A number that this version of `gguf` does not know gives
        `ftype <number>`.
    """
    return _file_type_names().get(file_type, f"ftype {file_type}")


def read_gguf_metadata(path: Path) -> GgufMetadata:
    """Read the metadata of a GGUF file. Tensor data is not read.

    Args:
        path: The GGUF file. For a model in parts, the first part.

    Returns:
        The metadata. A key that the file does not have is None.

    Raises:
        GgufReadError: The file cannot be opened or parsed (not GGUF, too short, damaged,
            or a version that `gguf` does not know).
    """
    from gguf import GGUFReader

    try:
        # `reader` goes out of scope when `_read` returns and releases the map. On Windows a
        # file with a live map cannot be deleted, and `files rm` can follow a read.
        return _read(GGUFReader(path))
    except Exception as error:
        # `gguf` raises ValueError, OSError, IndexError, struct and numpy errors for a bad
        # file, and none of them is a stable contract. A bad file must never stop a scan,
        # so every failure of the read becomes one error type.
        reason = str(error) or type(error).__name__
        raise GgufReadError(f"{path.name} cannot be read as GGUF: {reason}") from error


def _read(reader: "GGUFReader") -> GgufMetadata:
    architecture = _text(reader, "general.architecture")
    file_type = _integer(reader, "general.file_type")
    return GgufMetadata(
        display_name=_text(reader, "general.name"),
        architecture=architecture,
        context_length=_positive(
            None if architecture is None else _integer(reader, f"{architecture}.context_length")
        ),
        block_count=_non_negative(
            None if architecture is None else _integer(reader, f"{architecture}.block_count")
        ),
        quantization=None if file_type is None else quantization_name(file_type),
    )


def _text(reader: "GGUFReader", key: str) -> str | None:
    field = reader.get_field(key)
    if field is None:
        return None
    value: object = field.contents()
    return value if isinstance(value, str) and value != "" else None


def _integer(reader: "GGUFReader", key: str) -> int | None:
    field = reader.get_field(key)
    if field is None:
        return None
    value: object = field.contents()
    # bool is an int in Python, and a flag is not a number here.
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _positive(value: int | None) -> int | None:
    return value if value is not None and value >= 1 else None


def _non_negative(value: int | None) -> int | None:
    return value if value is not None and value >= 0 else None


def read_gguf_metadata_or_warn(path: Path) -> tuple[GgufMetadata, str | None]:
    """Read the metadata, and turn a read error into a warning.

    A file that cannot be parsed must not stop a pull or a scan: it gets a record without
    metadata, and the user sees the warning.

    Args:
        path: The GGUF file. For a model in parts, the first part.

    Returns:
        The metadata and None; or empty metadata and the text of a warning.
    """
    try:
        return read_gguf_metadata(path), None
    except GgufReadError as error:
        return GgufMetadata(), f"{error}. It is listed without metadata."
