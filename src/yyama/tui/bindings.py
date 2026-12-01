"""The key bindings that a screen class declares itself, without those of Textual's `Screen`."""

from textual.binding import Binding
from textual.screen import Screen


def declared_bindings[T](screen: Screen[T]) -> list[Binding]:
    """Return the bindings of the screen class and its bases below `Screen`.

    A binding with two keys (`"n,escape"`) gives one `Binding` per key. Textual's own screen
    keys (Tab, Shift+Tab, Ctrl+C) are left out: they are the same on every screen.

    Args:
        screen: The screen.
    """
    found: list[Binding] = []
    for cls in type(screen).__mro__:
        if cls is Screen:
            break
        declared: object = cls.__dict__.get("BINDINGS")
        if isinstance(declared, list):
            # Textual checks the items when the class is made; here they are only listed.
            found.extend(Binding.make_bindings(declared))  # pyright: ignore[reportUnknownArgumentType]
    return found


def described_bindings[T](screen: Screen[T]) -> list[Binding]:
    """Return one binding per action that has a description: what the help and palette list.

    Args:
        screen: The screen.
    """
    found: list[Binding] = []
    actions: set[str] = set()
    for binding in declared_bindings(screen):
        if binding.description and binding.action not in actions:
            actions.add(binding.action)
            found.append(binding)
    return found
