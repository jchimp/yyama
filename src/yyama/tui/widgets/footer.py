"""The footer of every tab screen: the keys of the app, and the screen keys with no button.

Each tab screen shows its actions as buttons in an `ActionBar` just above the footer. Textual's
`Footer` shows every key of the screen too, so a tab with six actions did not fit in 80
columns, and the last keys of the app (`? Help`) were cut. This footer leaves out a screen key
that a button of the screen already shows. The `?` help and the command palette still list
every key.
"""

from textual.app import ComposeResult
from textual.binding import ActiveBinding
from textual.widgets import Footer

# Textual does not export `FooterKey` from `textual.widgets`; it is the widget of one key.
from textual.widgets._footer import FooterKey

from yyama.tui.widgets.action_bar import KeyButton


class ShellFooter(Footer):
    """A `Footer` without the screen keys that an `ActionBar` button of the screen shows."""

    def compose(self) -> ComposeResult:
        """Make the keys of `Footer`, less the screen keys that have a button."""
        screen = self.screen
        with_button = {button.binding.action for button in screen.query(KeyButton)}
        # Read only once `Footer` yields keys: before that the screen body can be missing, and
        # the `check_action` of a screen can need its widgets.
        active: dict[str, ActiveBinding] | None = None
        for widget in super().compose():
            if isinstance(widget, FooterKey):
                if active is None:
                    active = screen.active_bindings
                item = active.get(widget.key)
                # Only the screen's own keys: a key of the app or of the focused widget stays.
                if item is not None and item.node is screen and item.binding.action in with_button:
                    continue
            yield widget
