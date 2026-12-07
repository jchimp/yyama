"""Plain values of the schemas: the name rule, the choices and the defaults.

They are here and not in `schemas.py`, so that a module can use them without the import of
Pydantic. A command signature shows some of them in `--help`, and `yyama --help` must start
fast. `schemas.py` imports them from here; import them from either module.
"""

import re
from typing import Literal

from yyama.core.errors import YyamaError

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

type DashboardLayout = Literal["classic", "log", "charts"]
"""How the Dashboard uses a wide screen. `classic`: cards, line charts and the log. `log`: two
rows of cards, and the log on half of the height. `charts`: two rows of cards and the line
charts, with no log panel."""
DASHBOARD_LAYOUTS: tuple[DashboardLayout, ...] = ("classic", "log", "charts")
DEFAULT_DASHBOARD_LAYOUT: DashboardLayout = "classic"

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
