from yyama.core.errors import YyamaError


class TestYyamaError:
    def test_keeps_the_message_and_the_hint(self) -> None:
        error = YyamaError("No model 'x'.", "Use `yyama pull` first.")
        assert error.message == "No model 'x'."
        assert error.hint == "Use `yyama pull` first."
        assert str(error) == "No model 'x'. Use `yyama pull` first."

    def test_hint_is_optional(self) -> None:
        error = YyamaError("Plain.")
        assert error.hint is None
        assert str(error) == "Plain."
