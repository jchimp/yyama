"""Rules about GGUF file names that more than one feature needs."""

import re
from pathlib import PurePosixPath, PureWindowsPath

# Hugging Face has no manifest that links a model to its projector, so the file name is the
# only sign; llama.cpp's own `-hf` option uses it too.
_PROJECTOR = re.compile(r"(^|[-._])mmproj([-._]|$)", re.IGNORECASE)


def is_projector_file(file: str) -> bool:
    r"""Return True when the file is a multimodal projector (`mmproj-F16.gguf`).

    A projector is loaded next to a model with `--mmproj` and cannot run alone.

    Args:
        file: A file name or a path, with `/` or `\` as separator.
    """
    # PureWindowsPath splits at both separators; PurePosixPath keeps a name with `\` whole.
    name = PureWindowsPath(PurePosixPath(file).name).name
    return _PROJECTOR.search(name) is not None
