"""Messages for the user: errors, warnings and information, shown the same way on every tab.

Use these functions, not `notify()` directly, so that an error always reads "Error: <message>"
with its hint on the next line. The word says the kind, so the message does not depend on color.
"""

from textual.dom import DOMNode

from yyama.core.errors import YyamaError
from yyama.tui.app_access import app_of

ERROR_TIMEOUT = 12.0
"""Seconds that an error stays. Longer than information: an error often names a command."""

INFO_TIMEOUT = 5.0


def error_text(error: YyamaError) -> str:
    """Return the text of an error for the screen: the message, then the hint on a new line.

    Args:
        error: The error.
    """
    return error.message if error.hint is None else f"{error.message}\n{error.hint}"


def show_error(node: DOMNode, error: YyamaError, *, title: str = "Error") -> None:
    """Show an error of an action as a notification.

    Args:
        node: Any widget or screen of the app.
        error: The error. Its message and hint are shown.
        title: The first word or words. The default is "Error".
    """
    app_of(node).notify(
        error_text(error), title=title, severity="error", timeout=ERROR_TIMEOUT, markup=False
    )


def show_warning(node: DOMNode, text: str, *, title: str = "Warning") -> None:
    """Show a warning, for example a file whose metadata could not be read.

    Args:
        node: Any widget or screen of the app.
        text: The text. It is not read as markup.
        title: The first word or words.
    """
    app_of(node).notify(text, title=title, severity="warning", timeout=ERROR_TIMEOUT, markup=False)


def show_info(node: DOMNode, text: str, *, title: str = "") -> None:
    """Show information, for example "Pull of 'smol' done.".

    Args:
        node: Any widget or screen of the app.
        text: The text. It is not read as markup.
        title: An optional title.
    """
    app_of(node).notify(
        text, title=title, severity="information", timeout=INFO_TIMEOUT, markup=False
    )
