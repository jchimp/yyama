"""Typed access to the app of a node. It imports nothing of yyama, so every module can use it."""

from textual.app import App
from textual.dom import DOMNode


def app_of(node: DOMNode) -> App[object]:
    """Return the app of a node, with a type that strict pyright accepts.

    Textual types `node.app` as `App[Unknown]`, which strict pyright refuses at each use. Use
    `app_of(self).push_screen(...)` in place of `self.app.push_screen(...)`.

    Args:
        node: A mounted widget or screen.
    """
    # The type argument of `App` is unknown to pyright, so the value is unknown in part.
    return node.app  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
