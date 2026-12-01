"""Build the `llama-server` argument list of a profile (PRD 4.4, 4.5).

The functions are pure: the caller resolves the file paths and the port, so a test needs no
file and no process. The process manager calls `build_args`; `profile show` calls
`preview_args`.
"""

from pathlib import Path

from yyama.core.flags import flag_args
from yyama.core.schemas import Profile

METRICS_FLAG = "--metrics"
"""`llama-server` answers `GET /metrics` only when it starts with this flag. The token
statistics (PRD 4.6) read that endpoint, so every start passes it. It adds a read-only
endpoint and nothing else."""

MODEL_PATH_PLACEHOLDER = "<model-path>"
PORT_PLACEHOLDER = "<port>"
MMPROJ_PATH_PLACEHOLDER = "<mmproj-path>"
DRAFT_PATH_PLACEHOLDER = "<draft-model-path>"


def _arguments(
    profile: Profile, model: str, port: str, mmproj: str | None, draft: str | None
) -> list[str]:
    # The files come first and together, so a log line reads as one set.
    args = ["-m", model]
    if mmproj is not None:
        args += ["--mmproj", mmproj]
    if draft is not None:
        args += ["--model-draft", draft]
    args += ["--host", profile.host, "--port", port]
    if profile.ctx_size is not None:
        args += ["-c", str(profile.ctx_size)]
    if profile.gpu_layers is not None:
        args += ["-ngl", str(profile.gpu_layers)]
    if profile.threads is not None:
        args += ["-t", str(profile.threads)]
    args += flag_args(profile.flags)
    # Not added twice when the user already has it in the extra arguments.
    if METRICS_FLAG not in profile.extra_args:
        args.append(METRICS_FLAG)
    # Last, so that a user argument wins where `llama-server` takes the last of a repeated flag.
    args += profile.extra_args
    return args


def build_args(
    profile: Profile,
    *,
    model_path: Path,
    port: int,
    mmproj_path: Path | None = None,
    draft_path: Path | None = None,
) -> list[str]:
    """Build the `llama-server` arguments of a profile.

    Pass the result to the spawn function as a list. Never join it into a shell string: a path
    with spaces then needs no quoting.

    Args:
        profile: The profile to start.
        model_path: Absolute path of the model GGUF file.
        port: The final port. It is used even when the profile has one: the caller decides.
        mmproj_path: Absolute path of the projector. Give it exactly when the profile has
            `mmproj`.
        draft_path: Absolute path of the draft model. Give it exactly when the profile has
            `draft_model`.

    Returns:
        One entry per argument, without the program name. A field that the profile leaves
        empty is not passed.

    Raises:
        ValueError: A path is not absolute (the server would resolve it against its own
            working folder), a path is given or missing against the profile, or the port is
            not from 1 to 65535. These are mistakes of the caller, not of the user.
    """
    given = (("model", model_path), ("projector", mmproj_path), ("draft model", draft_path))
    for label, path in given:
        if path is not None and not path.is_absolute():
            raise ValueError(f"The {label} path must be absolute, but it is '{path}'.")
    if (profile.mmproj is None) != (mmproj_path is None):
        raise ValueError("The projector path must be given exactly when the profile has one.")
    if (profile.draft_model is None) != (draft_path is None):
        raise ValueError("The draft model path must be given exactly when the profile has one.")
    if not 1 <= port <= 65535:
        raise ValueError(f"The port must be from 1 to 65535, but it is {port}.")
    return _arguments(
        profile,
        str(model_path),
        str(port),
        None if mmproj_path is None else str(mmproj_path),
        None if draft_path is None else str(draft_path),
    )


def preview_args(profile: Profile) -> list[str]:
    """Build the arguments for display, with placeholders for what is known only at start.

    The placeholders stand for the file paths, and for the port when the profile has none.

    Args:
        profile: The profile.
    """
    return _arguments(
        profile,
        MODEL_PATH_PLACEHOLDER,
        PORT_PLACEHOLDER if profile.port is None else str(profile.port),
        None if profile.mmproj is None else MMPROJ_PATH_PLACEHOLDER,
        None if profile.draft_model is None else DRAFT_PATH_PLACEHOLDER,
    )
