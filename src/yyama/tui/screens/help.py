"""The `?` help: the keys of the current screen and of the app, and the text of the screen."""

from typing import ClassVar

from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.widgets import Static

from yyama.tui.app_access import app_of
from yyama.tui.bindings import described_bindings

QUIT_NOTE = (
    "Quit does not stop the servers: each llama-server is a separate process. Stop one on the "
    "Dashboard or with `yyama stop <name>`. Quit cancels a download that runs; a pull then "
    "continues from its partial file."
)

APP_KEYS: tuple[tuple[str, str], ...] = (
    ("1 to 6", "Open a tab"),
    ("] and [", "Next tab and tab before"),
    ("Mouse", "Click a tab or a button: the same as its key"),
    ("Tab", "Move the focus to the next field or list"),
    ("Ctrl+P", "Command palette: every action by name"),
    ("Ctrl+X", "Cancel the transfer that runs (pull first), also in a text field"),
    ("?", "This help"),
    ("q", "Quit (not in a dialog or a text field)"),
)


def screen_keys[T](screen: Screen[T]) -> list[tuple[str, str]]:
    """Return the keys of a screen that have a description, as (key, description) rows.

    Args:
        screen: The screen, with its BINDINGS.
    """
    app = app_of(screen)
    return [(app.get_key_display(item), item.description) for item in described_bindings(screen)]


def _key_table(rows: list[tuple[str, str]]) -> str:
    width = max((len(key) for key, _ in rows), default=0) + 2
    return "\n".join(f"{key.ljust(width)}{text}" for key, text in rows)


class HelpScreen(ModalScreen[None]):
    """The help of one tab screen. Escape, `?` or `q` closes it."""

    DEFAULT_CSS = """
    HelpScreen {
        align: center middle;
    }
    HelpScreen > Vertical {
        width: 80;
        max-width: 100%;
        height: auto;
        max-height: 100%;
        border: round $primary;
        background: $surface;
        padding: 0 1;
    }
    HelpScreen .help--title {
        text-style: bold;
    }
    HelpScreen .help--section {
        margin-top: 1;
        text-style: bold;
        color: $text-accent;
    }
    HelpScreen .help--note {
        margin-top: 1;
        color: $text-muted;
    }
    HelpScreen VerticalScroll {
        height: auto;
        max-height: 1fr;
    }
    """

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape,question_mark,q", "close", "Close help")
    ]

    def __init__(self, title: str, help_text: str, keys: list[tuple[str, str]]) -> None:
        """Make the help.

        Args:
            title: The title of the tab.
            help_text: The text of the screen (its `HELP`).
            keys: The keys of the screen, as (key, description) rows.
        """
        super().__init__()
        self._title = title
        self._help_text = help_text
        self._keys = keys

    def compose(self) -> ComposeResult:
        """Make the text, the key tables and the quit note."""
        with Vertical(), VerticalScroll():
            yield Static(f"Help: {self._title}", classes="help--title", markup=False)
            if self._help_text:
                yield Static(self._help_text, markup=False)
            if self._keys:
                yield Static("Keys of this tab", classes="help--section", markup=False)
                yield Static(_key_table(self._keys), markup=False, id="help-screen-keys")
            yield Static("Keys of every tab", classes="help--section", markup=False)
            yield Static(_key_table(list(APP_KEYS)), markup=False)
            yield Static(QUIT_NOTE, classes="help--note", markup=False)

    def action_close(self) -> None:
        """Close the help."""
        self.dismiss(None)
