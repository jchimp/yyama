import io
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from tests.support import PromptAnswers
from yyama.core import console
from yyama.core.console import (
    DRY_RUN_DONE,
    colors_enabled,
    confirm,
    echo,
    make_console,
    print_error,
    print_json,
    print_table,
    warn,
)
from yyama.core.errors import YyamaError
from yyama.core.schemas import Profile


class TestOutput:
    def test_echo_prints_markup_as_it_is(self, capsys: pytest.CaptureFixture[str]) -> None:
        echo("[bold]C:\\Models[/bold]")
        assert capsys.readouterr().out == "[bold]C:\\Models[/bold]\n"

    def test_warn_and_errors_go_to_stderr(self, capsys: pytest.CaptureFixture[str]) -> None:
        warn("low disk")
        print_error(YyamaError("No model 'x'.", "Use `yyama pull` first."))
        print_error(YyamaError("Plain."))
        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err == (
            "Warning: low disk\nError: No model 'x'.\nUse `yyama pull` first.\nError: Plain.\n"
        )

    def test_table_prints_cells_as_data(self, capsys: pytest.CaptureFixture[str]) -> None:
        print_table(["Alias", "Status"], [["[x]", "n/a"], ["smol", "ok"]])
        out = capsys.readouterr().out
        assert "[x]" in out
        assert "Alias" in out
        assert "\x1b[" not in out

    def test_json_prints_models_paths_and_dates(self, capsys: pytest.CaptureFixture[str]) -> None:
        print_json(
            {
                "profile": Profile(name="fast", model="smol"),
                "folder": Path("models"),
                "at": datetime(2026, 1, 1, tzinfo=UTC),
            }
        )
        out = capsys.readouterr().out
        assert '"name": "fast"' in out
        assert '"folder": "models"' in out
        assert '"at": "2026-01-01T00:00:00Z"' in out


class TestColors:
    def test_are_on_without_no_color(self) -> None:
        assert colors_enabled()
        assert not make_console().no_color

    @pytest.mark.parametrize("value", ["1", "true", "anything"])
    def test_are_off_with_no_color(self, value: str, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("NO_COLOR", value)
        assert not colors_enabled()
        assert make_console().no_color
        assert make_console(stderr=True).no_color

    def test_an_empty_no_color_is_ignored(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("NO_COLOR", "")
        assert colors_enabled()


class TestConfirm:
    def test_dry_run_changes_nothing_even_with_yes(
        self, answer_prompts: PromptAnswers, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert not confirm("Delete?", yes=True, dry_run=True)
        assert capsys.readouterr().out == f"{DRY_RUN_DONE}\n"
        assert answer_prompts.questions == []

    def test_yes_skips_the_question(self, answer_prompts: PromptAnswers) -> None:
        assert confirm("Delete?", yes=True, dry_run=False)
        assert answer_prompts.questions == []

    def test_asks_and_goes_on_after_yes(self, answer_prompts: PromptAnswers) -> None:
        assert confirm("Delete profile 'fast'?", yes=False, dry_run=False)
        assert answer_prompts.questions == ["Delete profile 'fast'?"]

    def test_raises_after_no(self, answer_prompts: PromptAnswers) -> None:
        answer_prompts.reply = False
        with pytest.raises(YyamaError, match=r"Not confirmed. Nothing was changed."):
            confirm("Delete?", yes=False, dry_run=False)

    def test_uses_a_given_ask_function(self) -> None:
        asked: list[str] = []

        def ask(question: str) -> bool:
            asked.append(question)
            return True

        assert confirm("Delete?", yes=False, dry_run=False, ask=ask)
        assert asked == ["Delete?"]

    def test_refuses_to_ask_without_a_terminal(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(console.sys.stdin, "isatty", lambda: False)
        with pytest.raises(YyamaError, match="not a terminal") as caught:
            confirm("Delete?", yes=False, dry_run=False)
        assert caught.value.hint is not None
        assert "--yes" in caught.value.hint


class FakeStdin(io.StringIO):
    """A stdin that says it is a terminal and gives the text that it holds."""

    def __init__(self, text: str, *, tty: bool = True) -> None:
        super().__init__(text)
        self._tty = tty

    def isatty(self) -> bool:
        return self._tty


class TestAskOnTerminal:
    def _terminal(self, monkeypatch: pytest.MonkeyPatch, stdin: object) -> None:
        monkeypatch.setattr(console.sys, "stdin", stdin)
        monkeypatch.setattr(console, "_stdin_is_terminal", lambda: True)

    @pytest.mark.parametrize(
        ("text", "expected"),
        [("y\n", True), ("YES\n", True), ("n\n", False), ("\n", False)],
    )
    def test_reads_an_answer(
        self, monkeypatch: pytest.MonkeyPatch, text: str, expected: bool
    ) -> None:
        self._terminal(monkeypatch, FakeStdin(text))
        assert console.ask_on_terminal("Delete?") is expected

    def test_asks_again_after_an_invalid_answer(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._terminal(monkeypatch, FakeStdin("what\ny\n"))
        assert console.ask_on_terminal("Delete?") is True

    def test_end_of_file_gives_the_yes_hint(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # The case of `< NUL` on a stdin that passes the terminal check.
        self._terminal(monkeypatch, FakeStdin(""))
        with pytest.raises(YyamaError, match="not a terminal") as caught:
            console.ask_on_terminal("Delete?")
        assert caught.value.hint is not None
        assert "--yes" in caught.value.hint

    def test_a_closed_stdin_gives_the_yes_hint(self, monkeypatch: pytest.MonkeyPatch) -> None:
        stdin = FakeStdin("y\n")
        stdin.close()
        monkeypatch.setattr(console.sys, "stdin", stdin)
        with pytest.raises(YyamaError, match="not a terminal"):
            console.ask_on_terminal("Delete?")

    def test_no_stdin_gives_the_yes_hint(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(console.sys, "stdin", None)
        with pytest.raises(YyamaError, match="not a terminal"):
            console.ask_on_terminal("Delete?")

    def test_a_read_error_gives_the_yes_hint(self, monkeypatch: pytest.MonkeyPatch) -> None:
        class Broken(FakeStdin):
            def readline(self, size: int = -1, /) -> str:
                raise OSError("bad handle")

        self._terminal(monkeypatch, Broken(""))
        with pytest.raises(YyamaError, match="not a terminal"):
            console.ask_on_terminal("Delete?")

    def test_nul_device_is_not_a_terminal_on_windows(self, monkeypatch: pytest.MonkeyPatch) -> None:
        if sys.platform != "win32":
            pytest.skip("Windows only")
        with Path(os.devnull).open(encoding="utf-8") as nul:
            monkeypatch.setattr(console.sys, "stdin", nul)
            assert console._stdin_is_terminal() is False
