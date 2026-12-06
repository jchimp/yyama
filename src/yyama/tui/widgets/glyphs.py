"""Characters of the TUI, with an ASCII set for `yyama tui --ascii`.

Use `glyphs_for(node)` and not a literal box or block character, so that the ASCII mode works.
"""

from dataclasses import dataclass
from typing import ClassVar

from textual.dom import DOMNode
from textual.scrollbar import ScrollBar, ScrollBarRender

from yyama.tui.context import is_ascii


@dataclass(frozen=True)
class Glyphs:
    """One set of characters.

    Attributes:
        running: Marks a running server (with the word "running" next to it).
        stopped: Marks a stopped profile.
        external: Marks an external server.
        ok: Marks a good state.
        problem: Marks a bad state.
        bar_done: The done part of a progress bar.
        bar_left: The part of a progress bar that is not done.
        spark: The levels of a sparkline, lowest first.
        series: One line marker per chart series, used in the ASCII chart and the legend.
        spinner: The frames of a busy spinner, in order.
    """

    running: str
    stopped: str
    external: str
    ok: str
    problem: str
    bar_done: str
    bar_left: str
    spark: str
    series: tuple[str, ...]
    spinner: str


UNICODE = Glyphs(
    running="●",
    stopped="○",
    external="◌",
    ok="✓",
    problem="✗",
    bar_done="█",
    bar_left="░",
    spark="▁▂▃▄▅▆▇█",
    series=("●", "■", "▲", "◆"),
    spinner="⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏",
)

ASCII = Glyphs(
    running="*",
    stopped="o",
    external="x",
    ok="+",
    problem="!",
    bar_done="#",
    bar_left="-",
    spark="_.-=+*#@",
    series=("*", "+", "o", "x"),
    spinner="|/-\\",
)

# Box drawing (U+2500 to U+257F) as the ASCII mode draws it. Plotext draws its frame and ticks
# with these.
_BOX_TO_ASCII = str.maketrans(
    {
        **dict.fromkeys("─━┄┅┈┉╌╍═╴╶╸╺", "-"),
        **dict.fromkeys("│┃┆┇┊┋╎╏║╵╷╹╻", "|"),
        **dict.fromkeys("┌┍┎┏┐┑┒┓└┕┖┗┘┙┚┛├┝┞┟┠┡┢┣┤┥┦┧┨┩┪┫┬┭┮┯┰┱┲┳┴┵┶┷┸┹┺┻┼┽┾┿╀╁╂╃╄╅╆╇╈╉╊╋", "+"),
        **dict.fromkeys("╭╮╯╰", "+"),
    }
)


class AsciiScrollBarRender(ScrollBarRender):
    """A scroll bar with no block characters at the ends of the thumb.

    Textual draws the ends with eighth blocks (`▁` to `▇`). With spaces only, the thumb is a run
    of whole cells in the bar color, and it moves one cell at a time.
    """

    VERTICAL_BARS: ClassVar[list[str]] = [" "] * len(ScrollBarRender.VERTICAL_BARS)
    HORIZONTAL_BARS: ClassVar[list[str]] = [" "] * len(ScrollBarRender.HORIZONTAL_BARS)


def use_ascii_scrollbars() -> None:
    """Draw every scroll bar of the process with ASCII characters only.

    Textual reads the renderer from a class variable of `ScrollBar`, so the change is for the
    whole process. Call it only where the process runs one app in the ASCII mode (`run_app`).
    """
    ScrollBar.renderer = AsciiScrollBarRender


def glyphs_for(node: DOMNode) -> Glyphs:
    """Return the character set of the app of a node.

    Args:
        node: A mounted widget or screen.
    """
    return ASCII if is_ascii(node) else UNICODE


def box_to_ascii(text: str) -> str:
    """Replace box drawing characters with `-`, `|` and `+`.

    Args:
        text: Any text. Characters that are not box drawing characters do not change.
    """
    return text.translate(_BOX_TO_ASCII)


def sparkline_text(values: list[float], width: int, spark: str) -> str:
    """Draw values as one line of level characters, newest at the right.

    The newest `width` values are drawn, one character each. The scale goes from 0 (or the
    lowest value, when it is below 0) to the highest value.

    Args:
        values: The values, oldest first.
        width: The number of characters.
        spark: The level characters, lowest first.
    """
    if width <= 0 or not values:
        return ""
    shown = values[-width:]
    low = min(0.0, *shown)
    high = max(shown)
    span = high - low
    top = len(spark) - 1
    if span <= 0:
        return spark[0] * len(shown)
    return "".join(spark[round((value - low) / span * top)] for value in shown)
