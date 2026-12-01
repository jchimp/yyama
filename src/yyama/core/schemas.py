"""Pydantic models of every record and settings file.

Field names are snake_case. The JSON records (`installs.json`, `models.json`, `state.json`)
and the TOML files (`config.toml`, `profiles/<name>.toml`) use the same names.

Every model refuses unknown fields. A typo in a file that a user edits by hand is then an
error with the field name, not a setting that is silently ignored; and a record that a newer
version wrote is not rewritten without its new fields.
"""

import re
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Annotated, Literal, cast

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictInt,
)

from yyama.core.errors import YyamaError
from yyama.core.flags import ProfileFlags, validate_profile_flags

NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
"""Names become file names (profiles, logs) and CLI arguments, so the character set is
limited to what is safe on Windows and Linux without quoting."""

NAME_RULE = (
    "Use 1 to 64 characters: letters, digits, '.', '_' or '-'. Start with a letter or digit."
)

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT_RANGE_START = 8080

type Backend = Literal["cpu", "cuda", "vulkan", "metal"]
BACKENDS: tuple[Backend, ...] = ("cpu", "cuda", "vulkan", "metal")

type ThemeName = Literal["dark", "light"]
THEMES: tuple[ThemeName, ...] = ("dark", "light")
DEFAULT_THEME: ThemeName = "dark"

type FileKind = Literal["model", "mmproj"]
"""`mmproj` is a multimodal projector: it is loaded next to a model and cannot run alone."""


def is_valid_name(text: str) -> bool:
    """Return True when the text follows the name rule (`NAME_RULE`).

    Args:
        text: A profile name, alias or install id.
    """
    return NAME_PATTERN.fullmatch(text) is not None


def check_name(text: str, what: str = "name") -> str:
    """Check a name that the user typed.

    Args:
        text: The name.
        what: What the name is for the message, for example "profile name".

    Returns:
        The name, unchanged.

    Raises:
        YyamaError: The name does not follow the rule. The message gives the rule.
    """
    if not is_valid_name(text):
        raise YyamaError(f"'{text}' is not a valid {what}.", NAME_RULE)
    return text


def _name(value: str) -> str:
    if not is_valid_name(value):
        raise ValueError(NAME_RULE)
    return value


def _relative_record_path(value: str) -> str:
    # Records store paths relative to the installs or models folder, so that the folder can
    # move. An absolute path or `..` would point outside it, and a later delete could remove
    # a file that yyama does not own. Both Windows and POSIX rules are checked, because a
    # record must work on both.
    if value.strip() == "":
        raise ValueError("The path is empty.")
    for pure in (PurePosixPath(value), PureWindowsPath(value)):
        if pure.is_absolute() or pure.drive or pure.root:
            raise ValueError(f"'{value}' must be a path relative to its folder.")
        if ".." in pure.parts:
            raise ValueError(f"'{value}' must not contain '..'.")
    return value


def _flags(value: object) -> object:
    # Before the type check: Pydantic would turn `temp = true` into 1, and the catalog check
    # would then accept it.
    if not isinstance(value, dict):
        raise ValueError("Expected a table of flag names and values.")
    table = cast(dict[object, object], value)
    return validate_profile_flags({str(key): item for key, item in table.items()})


def _absolute_folder(value: Path) -> Path:
    # A relative path would depend on the folder that a command runs in, so the same setting
    # would point to a different place each time.
    if not value.is_absolute():
        raise ValueError(f"'{value}' is not an absolute path.")
    return value


type Name = Annotated[str, AfterValidator(_name)]
"""A profile name, alias or install id. See `NAME_RULE`."""

type RecordPath = Annotated[str, AfterValidator(_relative_record_path)]
"""A path relative to the installs folder or the models folder, with `/` as separator."""

type Port = Annotated[StrictInt, Field(ge=1, le=65535)]

type GpuLayers = Annotated[StrictInt, Field(ge=0)] | Literal["auto", "all"]
"""Value of `llama-server -ngl`: a number of layers, `auto` (the server fits as many as the
free VRAM allows) or `all`."""


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class Install(_Record):
    """One downloaded llama.cpp release. Its files are in `Paths.install_dir(id)`."""

    id: Name
    """`<tag>-<backend>`, so two backends of the same release can exist together."""
    tag: Annotated[str, Field(min_length=1)]
    """llama.cpp GitHub release tag, for example `b6123`."""
    backend: Backend
    server_path: RecordPath
    """Path of the `llama-server` executable, relative to the install folder."""
    installed_at: AwareDatetime


class ModelSource(_Record):
    """Where a GGUF file came from on Hugging Face. Absent for a file the user copied in."""

    repo: Annotated[str, Field(pattern=r"^[^/\s:]+/[^/\s:]+$")]
    """`user/repo`."""
    quant: Annotated[str, Field(min_length=1)] | None = None
    filename: Annotated[str, Field(min_length=1)]
    """File name inside the repository."""


class ModelFile(_Record):
    """One GGUF file in the models folder: a model, a projector or a draft model.

    The metadata fields are read once from the file (at pull or at scan) and stored, because
    the `gguf` library reads slowly on very large files. None means "not read" or "not in the
    file".
    """

    alias: Name
    """Short local name used on the command line."""
    file: RecordPath
    """Path of the GGUF file, relative to the models folder. For a model in parts, the first
    part."""
    size_bytes: Annotated[StrictInt, Field(ge=0)]
    """Size on disk; for a model in parts, of all parts."""
    added_at: AwareDatetime
    kind: FileKind = "model"
    source: ModelSource | None = None
    mmproj: Name | None = None
    """Alias of the projector that was pulled with this model. A new profile for the model
    starts with it. A profile, not this field, decides what `run` loads."""
    display_name: str | None = None
    """`general.name` of the GGUF metadata."""
    architecture: str | None = None
    """`general.architecture`, for example `llama` or `qwen3`."""
    context_length: Annotated[StrictInt, Field(ge=1)] | None = None
    """Training context length (`<architecture>.context_length`)."""
    block_count: Annotated[StrictInt, Field(ge=0)] | None = None
    """Number of layers (`<architecture>.block_count`)."""
    quantization: str | None = None
    """Quantization name, for example `Q4_K_M`."""


class Profile(_Record):
    """A model plus the `llama-server` settings to run it with.

    Stored one TOML file per profile. The file name is the profile name; the name is not
    written into the file, so the two can never disagree.

    A field that is None is not passed to `llama-server`, which then uses its own default.
    yyama keeps no defaults of its own for these settings.
    """

    name: Name
    model: Name
    """Alias of a GGUF file in the model records."""
    install: Name | None = None
    """Install id. When None, the default install of the config is used."""
    host: Annotated[str, Field(min_length=1)] = DEFAULT_HOST
    port: Port | None = None
    """When None, a free port is chosen at start, from `Config.port_range_start`."""
    ctx_size: Annotated[StrictInt, Field(ge=1)] | None = None
    gpu_layers: GpuLayers | None = None
    threads: Annotated[StrictInt, Field(ge=1)] | None = None
    mmproj: Name | None = None
    """Alias of a projector, `llama-server --mmproj`."""
    draft_model: Name | None = None
    """Alias of a draft model for speculative decoding, `llama-server --model-draft`."""
    flags: Annotated[ProfileFlags, BeforeValidator(_flags)] = Field(
        default_factory=dict[str, int | float | str]
    )
    """Values of the common flags of `core.flags.FLAGS`, by flag name."""
    extra_args: list[str] = Field(default_factory=list[str])
    """Passed to `llama-server` unchanged, after the generated arguments."""


class RunningServer(_Record):
    """A `llama-server` process that yyama started."""

    name: Name
    """Name of the profile it was started from. One server per profile."""
    model: Name
    mmproj: Name | None = None
    draft_model: Name | None = None
    """Projector and draft model aliases, so that a delete of one of them sees that it is in
    use."""
    install: Name
    pid: Annotated[StrictInt, Field(ge=1)]
    host: Annotated[str, Field(min_length=1)]
    port: Port
    started_at: AwareDatetime


class Config(_Record):
    """The settings of `config.toml` (`yyama config ...`)."""

    installs_dir: Annotated[Path, AfterValidator(_absolute_folder)] | None = None
    """Folder of the llama.cpp installs. When None, `bin/` in the data folder."""
    models_dir: Annotated[Path, AfterValidator(_absolute_folder)] | None = None
    """Folder of the GGUF files. When None, `models/` in the data folder."""
    theme: ThemeName | None = None
    """Color theme of the TUI. When None, `DEFAULT_THEME`."""
    default_install: Name | None = None
    """Install id used when a profile names none."""
    default_profile: Name | None = None
    """Profile that `run` with no name starts."""
    port_range_start: Port = DEFAULT_PORT_RANGE_START
    """First port tried when a profile has no fixed port."""


class InstallsFile(_Record):
    """Contents of `installs.json`."""

    installs: list[Install] = Field(default_factory=list[Install])


class ModelsFile(_Record):
    """Contents of `models.json`."""

    models: list[ModelFile] = Field(default_factory=list[ModelFile])


class StateFile(_Record):
    """Contents of `state.json`."""

    servers: list[RunningServer] = Field(default_factory=list[RunningServer])
