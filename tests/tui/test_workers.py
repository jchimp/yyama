import threading

import pytest
from textual.app import App

from tests.tui.conftest import wait_until
from yyama.core.errors import YyamaError
from yyama.tui.workers import run_blocking


async def test_run_blocking_gives_the_result_on_the_interface_thread() -> None:
    app: App[None] = App()
    threads: list[str] = []
    results: list[int] = []

    def work() -> int:
        threads.append(threading.current_thread().name)
        return 7

    async with app.run_test() as pilot:
        run_blocking(app, work, results.append)
        await wait_until(pilot, lambda: bool(results))
    assert results == [7]
    assert threads != [threading.main_thread().name]


async def test_run_blocking_sends_a_user_error_to_on_error() -> None:
    app: App[None] = App()
    errors: list[YyamaError] = []

    def work() -> int:
        raise YyamaError("No model 'x'.")

    async with app.run_test() as pilot:
        run_blocking(app, work, lambda _: None, on_error=errors.append)
        await wait_until(pilot, lambda: bool(errors))
    assert errors[0].message == "No model 'x'."


async def test_run_blocking_shows_a_user_error_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app: App[None] = App()
    shown: list[str] = []

    def work() -> int:
        raise YyamaError("No model 'x'.", "Use `yyama pull` first.")

    async with app.run_test() as pilot:
        monkeypatch.setattr(app, "notify", lambda message, **_: shown.append(message))
        run_blocking(app, work, lambda _: None)
        await wait_until(pilot, lambda: bool(shown))
    assert shown == ["No model 'x'.\nUse `yyama pull` first."]
