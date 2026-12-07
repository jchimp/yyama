"""The question of the Settings tab after a folder change: move the files, or not."""

from typing import ClassVar, Literal

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import HorizontalGroup, Vertical
from textual.content import Content
from textual.screen import ModalScreen
from textual.widgets import Button, Static

from yyama.tui.services.settings import MoveOffer

type MoveAnswer = Literal["move", "set"]
"""`move`: move the files, then set the folder. `set`: set the folder and move nothing."""


class MoveDialog(ModalScreen[MoveAnswer | None]):
    """Ask what to do with the files of the old folder. Escape (None) changes nothing.

    When the move cannot be done (a conflict, a running server, too little space), the dialog
    says why and has no Move button.
    """

    DEFAULT_CSS = """
    MoveDialog {
        align: center middle;
    }
    MoveDialog > Vertical {
        width: 76;
        max-width: 100%;
        height: auto;
        border: round $primary;
        background: $surface;
        padding: 0 1;
    }
    App.-ascii MoveDialog > Vertical {
        border: ascii $primary;
    }
    MoveDialog #move-title {
        text-style: bold;
        margin-bottom: 1;
    }
    MoveDialog #move-lines {
        height: auto;
        color: $text-muted;
    }
    MoveDialog #move-problem {
        height: auto;
        margin-top: 1;
        color: $text-error;
    }
    MoveDialog #move-buttons {
        height: auto;
        align-horizontal: right;
        margin-top: 1;
    }
    MoveDialog #move-buttons Button {
        margin-left: 1;
    }
    """

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("m", "answer('move')", "Move"),
        Binding("s", "answer('set')", "Set the folder only"),
        Binding("escape", "cancel", "Cancel"),
    ]

    def __init__(self, offer: MoveOffer) -> None:
        """Make the dialog.

        Args:
            offer: What a move does, and why it cannot be done when that is so.
        """
        super().__init__()
        self._offer = offer

    def compose(self) -> ComposeResult:
        """Make the text and the buttons."""
        offer = self._offer
        with Vertical():
            yield Static("Move the files to the new folder?", id="move-title", markup=False)
            yield Static("\n".join(offer.lines), id="move-lines", markup=False)
            if offer.problem is not None:
                # The word says it too: the color is not the only sign.
                yield Static(f"Cannot move: {offer.problem}", id="move-problem", markup=False)
            with HorizontalGroup(id="move-buttons"):
                if offer.problem is None:
                    yield Button(Content("[m] Move"), id="move", variant="primary")
                yield Button(Content("[s] Set the folder only"), id="set")
                yield Button(Content("[Esc] Cancel"), id="cancel")

    def on_mount(self) -> None:
        """Put the focus on Cancel: Enter must not move many GB by accident."""
        self.query_one("#cancel", Button).focus()

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        match event.button.id:
            case "move":
                self.dismiss("move")
            case "set":
                self.dismiss("set")
            case _:
                self.dismiss(None)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Turn the Move key off when the move cannot be done.

        Args:
            action: The action name.
            parameters: The action parameters.
        """
        if action == "answer" and parameters == ("move",):
            return self._offer.problem is None
        return True

    def action_answer(self, answer: MoveAnswer) -> None:
        """Close the dialog with an answer.

        Args:
            answer: `move` or `set`.
        """
        self.dismiss(answer)

    def action_cancel(self) -> None:
        """Close the dialog and change nothing."""
        self.dismiss(None)
