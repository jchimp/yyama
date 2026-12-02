"""One line of text that is cut in the middle, so that the end (the file name) stays visible."""

from textual.widgets import Static

from yyama.tui.widgets.glyphs import ASCII, glyphs_for

SEPARATORS = "\\/"
"""Both separators, because a record can come from either system."""
HEAD_SHARE = 3
"""The head keeps one part in this many of the characters that remain; the tail keeps the rest."""


def shorten_middle(text: str, width: int, mark: str = "\u2026") -> str:
    """Cut a text to at most `width` characters, with `mark` in the middle.

    The end of the text keeps more room than the start: for a path, the end is the file name.
    When the last part (after the last separator) fits, all of it stays.

    Args:
        text: The text, for example a path.
        width: The most characters that the result can have.
        mark: What replaces the removed characters.

    Returns:
        The text itself when it fits. A width that is smaller than the mark gives the start
        of the mark, and a width of 0 or less gives an empty text.
    """
    if len(text) <= width:
        return text
    if width <= len(mark):
        return mark[: max(width, 0)]
    keep = width - len(mark)
    name = len(text) - 1 - max(text.rfind(separator) for separator in SEPARATORS)
    tail = keep - keep // HEAD_SHARE
    if tail < name <= keep:
        tail = name
    head = keep - tail
    return text[:head] + mark + text[len(text) - tail :]


class PathText(Static):
    """A one-line text that shows a long path with a middle ellipsis.

    The whole value is in `value` and in the tooltip. The line is cut again when the widget
    changes its width.
    """

    DEFAULT_CSS = """
    PathText {
        height: auto;
        text-wrap: nowrap;
    }
    """

    def __init__(
        self, value: str = "", *, id: str | None = None, classes: str | None = None
    ) -> None:
        super().__init__("", id=id, classes=classes, markup=False)
        self.value = value

    def set_value(self, value: str) -> None:
        """Show a new text.

        Args:
            value: The whole text. It is cut when it does not fit.
        """
        self.value = value
        self._show()

    def on_resize(self) -> None:
        """Cut the text again for the new width."""
        self._show()

    def _show(self) -> None:
        width = self.size.width
        # Before the first layout there is no width: show the whole text, and cut it at the
        # first resize.
        mark = "..." if glyphs_for(self) is ASCII else "\u2026"
        shown = shorten_middle(self.value, width, mark) if width > 0 else self.value
        self.tooltip = self.value if shown != self.value else None
        self.update(shown)
