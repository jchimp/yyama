"""What the app gives to its screens and widgets: services, transfers, navigation, options.

A screen reads it with `YyamaScreen.context`. A widget that can also run in a plain test app
uses `find_context()` and works without it.
"""

from dataclasses import dataclass

from textual.dom import DOMNode

from yyama.tui.app_access import app_of
from yyama.tui.navigation import Navigation
from yyama.tui.services import Services
from yyama.tui.transfers import TransferManager


@dataclass(frozen=True)
class AppContext:
    """The long-lived objects of one app.

    Attributes:
        services: The outside world.
        transfers: The pulls and installs that run.
        navigation: Tab changes with a task for the target screen.
        ascii: True with `yyama tui --ascii`: draw with ASCII characters only.
    """

    services: Services
    transfers: TransferManager
    navigation: Navigation
    ascii: bool


def find_context(node: DOMNode) -> AppContext | None:
    """Return the context of the app of a node, or None when the app is not a yyama app.

    Args:
        node: A mounted widget or screen.
    """
    context: object = getattr(app_of(node), "context", None)
    return context if isinstance(context, AppContext) else None


def require_context(node: DOMNode) -> AppContext:
    """Return the context of the app of a node.

    Args:
        node: A mounted widget or screen.

    Raises:
        RuntimeError: The app is not a yyama app (a bug, not a user error).
    """
    context = find_context(node)
    if context is None:
        raise RuntimeError(f"{node!r} runs in an app that has no yyama context.")
    return context


def is_ascii(node: DOMNode) -> bool:
    """Return True when the app draws with ASCII characters only.

    Args:
        node: A mounted widget or screen.
    """
    context = find_context(node)
    return context is not None and context.ascii
