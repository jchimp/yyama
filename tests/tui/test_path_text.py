"""Tests of `shorten_middle`, and of `PathText` in a small app."""

import pytest
from textual.app import App, ComposeResult

from yyama.tui.widgets.path_text import PathText, shorten_middle

PATH = "C:\\Users\\name\\.yyama\\models\\user\\repo\\file-Q4_K_M.gguf"


def test_a_short_text_is_not_changed() -> None:
    assert shorten_middle("dir/a.gguf", 20) == "dir/a.gguf"


def test_a_text_that_fits_exactly_is_not_changed() -> None:
    assert shorten_middle(PATH, len(PATH)) == PATH


def test_one_character_over_is_cut_to_the_width() -> None:
    result = shorten_middle(PATH, len(PATH) - 1)
    assert len(result) == len(PATH) - 1
    assert "\u2026" in result
    assert result.endswith("file-Q4_K_M.gguf")


@pytest.mark.parametrize("width", [20, 30, 40, 50])
def test_the_result_has_the_width_and_keeps_the_file_name_when_it_can(width: int) -> None:
    result = shorten_middle(PATH, width)
    assert len(result) == width
    assert result.endswith("file-Q4_K_M.gguf")
    assert result.startswith("C:\\")


def test_the_start_gets_less_room_than_the_end() -> None:
    result = shorten_middle("a" * 100, 31)
    head, tail = result.split("\u2026")
    assert len(head) < len(tail)


def test_a_file_name_longer_than_the_room_is_cut_in_the_middle_too() -> None:
    name = "x" * 80
    result = shorten_middle(f"C:/dir/{name}", 21, "...")
    assert len(result) == 21
    assert "..." in result
    assert result.endswith("x" * 5)


def test_slashes_work_like_backslashes() -> None:
    result = shorten_middle("/home/name/.yyama/models/user/repo/file.gguf", 24)
    assert len(result) == 24
    assert result.endswith("file.gguf")


def test_a_width_smaller_than_the_mark_gives_the_start_of_the_mark() -> None:
    assert shorten_middle("abcdef", 3, "...") == "..."
    assert shorten_middle("abcdef", 2, "...") == ".."
    assert shorten_middle("abcdef", 1) == "\u2026"


def test_a_width_of_zero_or_less_gives_an_empty_text() -> None:
    assert shorten_middle("abcdef", 0) == ""
    assert shorten_middle("abcdef", -4) == ""


def test_an_empty_text_stays_empty() -> None:
    assert shorten_middle("", 0) == ""
    assert shorten_middle("", 5) == ""


def test_a_width_just_over_the_mark_keeps_one_character() -> None:
    assert shorten_middle("abcdef", 2) == "…f"


class PathApp(App[None]):
    def compose(self) -> ComposeResult:
        yield PathText(PATH, id="path")


async def test_the_widget_cuts_the_path_to_its_width_and_keeps_the_whole_value() -> None:
    app = PathApp()
    async with app.run_test(size=(30, 5)) as pilot:
        await pilot.pause()
        widget = app.query_one(PathText)
        assert len(str(widget.render())) <= 30
        assert str(widget.render()).endswith("file-Q4_K_M.gguf")
        assert widget.value == PATH
        assert widget.tooltip == PATH
        await pilot.resize_terminal(100, 5)
        await pilot.pause()
        assert str(widget.render()) == PATH
        assert widget.tooltip is None
