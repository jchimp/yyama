"""Hugging Face model references: `user/repo` or `user/repo:QUANT`.

`pull` reads them, and `run` uses `is_model_ref()` to tell a reference from a local alias, so
that it can name `pull` when the model is not local.
"""

import re
from dataclasses import dataclass

from yyama.core.errors import YyamaError

_MODEL_REF = re.compile(r"([^/\s:]+/[^/\s:]+)(?::([^/\s:]+))?")


@dataclass(frozen=True)
class ModelRef:
    """A parsed model reference.

    Attributes:
        repo: `user/repo`.
        quant: The quantization after `:`, for example `Q4_K_M`, or None.
    """

    repo: str
    quant: str | None = None

    def __str__(self) -> str:
        return self.repo if self.quant is None else f"{self.repo}:{self.quant}"


def is_model_ref(text: str) -> bool:
    """Return True when the text has the form of a model reference, not of a local alias."""
    return _MODEL_REF.fullmatch(text) is not None


def parse_model_ref(text: str) -> ModelRef:
    """Parse `user/repo` or `user/repo:QUANT`.

    Args:
        text: The reference.

    Raises:
        YyamaError: The text is not in that form.
    """
    match = _MODEL_REF.fullmatch(text)
    if match is None:
        raise YyamaError(
            f"'{text}' is not a model reference.", "Expected 'user/repo' or 'user/repo:QUANT'."
        )
    return ModelRef(repo=match.group(1), quant=match.group(2))
