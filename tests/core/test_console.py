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
