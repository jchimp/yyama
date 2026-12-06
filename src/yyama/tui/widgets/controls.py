"""Textual form controls that follow the ASCII mode (`yyama tui --ascii`).

Textual draws the arrows of a `Select` and the sides of a `Checkbox` with characters that are
not ASCII. Screens use these subclasses and not the Textual classes.
"""

from collections.abc import Hashable

from textual.content import Content
from textual.widgets import Checkbox, Select, Static

from yyama.tui.context import is_ascii


class GlyphSelect[T: Hashable](Select[T]):
    """A `Select` whose open and closed arrows are `^` and `v` in the ASCII mode."""

    def on_mount(self) -> None:
        """Replace the arrows that Textual composed."""
        if not is_ascii(self):
            return
        # The class names come from Textual's `SelectCurrent`.
        for arrow in self.query(".down-arrow").results(Static):
            arrow.update("v")
        for arrow in self.query(".up-arrow").results(Static):
            arrow.update("^")


class GlyphCheckbox(Checkbox):
    """A `Checkbox` drawn as `[X]` or `[ ]` in the ASCII mode.

    Textual always shows the `X` and marks the value with color only. The ASCII form shows the
    `X` only when the box is checked, so the value does not depend on color.
    """

    @property
    def _button(self) -> Content:
        if not is_ascii(self):
            return super()._button
        inner = "X" if self.value else " "
        return Content.assemble("[", (inner, self.get_visual_style("toggle--button")), "]")
