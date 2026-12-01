"""Modal dialogs: a yes or no question, and a line of text.

Open one with `push_screen` and a callback, or with `push_screen_wait` in an async worker:

    def removed(confirmed: bool | None) -> None:
        if confirmed:
            ...

    self.app.push_screen(ConfirmDialog("Remove 'smol'?", detail="4.2 GiB"), removed)
"""

from collections.abc import Callable
from typing import ClassVar

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import HorizontalGroup, Vertical
from textual.content import Content
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Static

_DIALOG_CSS = """
{name} {
    align: center middle;
}
{name} > Vertical {
    width: 64;
    max-width: 100%;
    height: auto;
    border: round $primary;
    background: $surface;
    padding: 0 1;
}
{name} .dialog--title {
    text-style: bold;
    margin-bottom: 1;
}
{name} .dialog--detail {
    color: $text-muted;
    margin-bottom: 1;
}
{name} .dialog--error {
    color: $text-error;
    height: auto;
}
{name} .dialog--buttons {
    height: auto;
    align-horizontal: right;
    margin-top: 1;
}
{name} .dialog--buttons Button {
    margin-left: 1;
}
"""


class ConfirmDialog(ModalScreen[bool]):
    """A question with Yes and No. Returns True for yes, False for no or Escape."""

    DEFAULT_CSS = _DIALOG_CSS.replace("{name}", "ConfirmDialog")

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("y", "answer(True)", "Yes"),
        Binding("n,escape", "answer(False)", "No"),
    ]

    def __init__(self, question: str, *, detail: str | None = None, yes_label: str = "Yes") -> None:
        """Make the dialog.

        Args:
            question: The question, for example "Remove the profile 'fast'?".
            detail: More text under the question, for example the files that go.
            yes_label: The text of the yes button, for example "Remove".
        """
        super().__init__()
        self._question = question
        self._detail = detail
        self._yes_label = yes_label

    def compose(self) -> ComposeResult:
        """Make the question and the buttons."""
        with Vertical():
            yield Static(self._question, classes="dialog--title", markup=False)
            if self._detail:
                yield Static(self._detail, classes="dialog--detail", markup=False)
            with HorizontalGroup(classes="dialog--buttons"):
                yield Button(Content(f"[y] {self._yes_label}"), id="yes", variant="primary")
                yield Button(Content("[n] No"), id="no")

    def on_mount(self) -> None:
        """Put the focus on No: Enter must not delete by accident."""
        self.query_one("#no", Button).focus()

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "yes")

    def action_answer(self, answer: bool) -> None:
        """Close the dialog with an answer.

        Args:
            answer: True for yes.
        """
        self.dismiss(answer)


class TextInputDialog(ModalScreen[str | None]):
    """A line of text. Returns the text for Enter, or None for Escape.

    With `validate`, the dialog stays open and shows the problem until the text is valid.
    """

    DEFAULT_CSS = _DIALOG_CSS.replace("{name}", "TextInputDialog")

    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "cancel", "Cancel")]

    def __init__(
        self,
        title: str,
        *,
        value: str = "",
        placeholder: str = "",
        validate: Callable[[str], str | None] | None = None,
        submit_label: str = "OK",
    ) -> None:
        """Make the dialog.

        Args:
            title: The question, for example "New alias for 'smol'".
            value: The text at the start.
            placeholder: Shown while the field is empty.
            validate: Returns a problem as one sentence, or None when the text is valid.
            submit_label: The text of the submit button.
        """
        super().__init__()
        self._title = title
        self._value = value
        self._placeholder = placeholder
        self._validate = validate
        self._submit_label = submit_label

    def compose(self) -> ComposeResult:
        """Make the title, the field and the buttons."""
        with Vertical():
            yield Static(self._title, classes="dialog--title", markup=False)
            yield Input(value=self._value, placeholder=self._placeholder, id="value")
            yield Static("", classes="dialog--error", markup=False)
            with HorizontalGroup(classes="dialog--buttons"):
                yield Button(
                    Content(f"[Enter] {self._submit_label}"), id="submit", variant="primary"
                )
                yield Button(Content("[Esc] Cancel"), id="cancel")

    def on_mount(self) -> None:
        """Put the focus in the field."""
        self.query_one("#value", Input).focus()

    def _submit(self) -> None:
        text = self.query_one("#value", Input).value
        problem = None if self._validate is None else self._validate(text)
        if problem is not None:
            self.query_one(".dialog--error", Static).update(f"Error: {problem}")
            return
        self.dismiss(text)

    @on(Input.Submitted)
    def _submitted(self) -> None:
        self._submit()

    @on(Button.Pressed, "#submit")
    def _submit_pressed(self) -> None:
        self._submit()

    @on(Button.Pressed, "#cancel")
    def _cancel_pressed(self) -> None:
        self.dismiss(None)

    def action_cancel(self) -> None:
        """Close the dialog with no text."""
        self.dismiss(None)
