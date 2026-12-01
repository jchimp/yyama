"""A row of buttons for the key bindings of a screen: `[s] Start  [x] Stop`.

The buttons come from the BINDINGS of the screen, so the key, the footer, the help and the
button always agree. A click runs the same action as the key.

Enabled or not: the screen decides in `check_action()`, as for the footer. `True` enables the
button, `None` shows it disabled, `False` hides it. After a change of state, the screen calls
`self.refresh_bindings()`; the footer and the action bar both follow.
"""

from textual import actions
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import HorizontalGroup
from textual.content import Content
from textual.widgets import Button

from yyama.tui.app_access import app_of
from yyama.tui.bindings import declared_bindings


class KeyButton(Button):
    """One button of an action bar. Its label shows the key: `[s] Start`."""

    DEFAULT_CSS = """
    KeyButton {
        margin-right: 1;
        min-width: 0;
    }
    """

    def __init__(self, binding: Binding, key_display: str) -> None:
        """Make the button of one binding.

        Args:
            binding: The binding of the screen.
            key_display: The key as the footer shows it.
        """
        # `Content` and not a str: a str label is markup, and `[s]` would be a style tag.
        super().__init__(
            Content(f"[{key_display}] {binding.description}"),
            compact=True,
            action=f"screen.{binding.action}",
            classes="key-button",
        )
        self.binding = binding
        # The key does the same; focus on a button would take it away from a list or form.
        self.can_focus = False


class ActionBar(HorizontalGroup):
    """Buttons for some key bindings of the screen that contains the bar.

    Example, in a screen with `BINDINGS = [Binding("s", "start", "Start"), ...]`:

        yield ActionBar("s", "x")
    """

    DEFAULT_CSS = """
    ActionBar {
        height: auto;
        width: 1fr;
    }
    """

    def __init__(self, *keys: str, id: str | None = None, classes: str | None = None) -> None:
        """Make the bar.

        Args:
            keys: Keys of bindings in the BINDINGS of the screen, in button order.
            id: The widget id.
            classes: CSS classes.
        """
        super().__init__(id=id, classes=classes)
        self._keys = keys

    def _screen_bindings(self) -> dict[str, Binding]:
        found: dict[str, Binding] = {}
        for binding in declared_bindings(self.screen):
            found.setdefault(binding.key, binding)
        return found

    def compose(self) -> ComposeResult:
        """Make one button per key."""
        bindings = self._screen_bindings()
        for key in self._keys:
            binding = bindings.get(key)
            if binding is None:
                raise ValueError(f"The screen has no binding for the key '{key}'.")
            yield KeyButton(binding, app_of(self).get_key_display(binding))

    def on_mount(self) -> None:
        """Follow the enabled state of the screen."""
        # Textual declares the signal as `Signal[Screen]` with no type argument.
        self.screen.bindings_updated_signal.subscribe(  # pyright: ignore[reportUnknownMemberType]
            self, self._on_bindings_updated
        )
        self.update_states()

    def _on_bindings_updated(self, screen: object) -> None:
        del screen
        self.update_states()

    def update_states(self) -> None:
        """Enable, disable or hide each button from the `check_action()` of the screen."""
        for button in self.query(KeyButton):
            _, name, parameters = actions.parse(button.binding.action)
            state = self.screen.check_action(name, parameters)
            button.display = state is not False
            button.disabled = state is None
