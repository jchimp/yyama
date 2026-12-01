import gc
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


async def test_run_blocking_twice_in_one_tick_runs_only_the_newest_call() -> None:
    # The first worker is cancelled before it starts. Its coroutine must not be left
    # un-awaited (a RuntimeWarning, an error in this suite), and only the newest handler runs.
    app: App[None] = App()
    ran: list[str] = []
    results: list[str] = []

    def work(name: str) -> str:
        ran.append(name)
        return name

    async with app.run_test() as pilot:
        run_blocking(app, lambda: work("first"), results.append, group="load")
        run_blocking(app, lambda: work("second"), results.append, group="load")
        await wait_until(pilot, lambda: bool(results))
        await pilot.pause()
    gc.collect()
    assert results == ["second"]
    assert ran == ["second"]


async def test_run_blocking_drops_the_result_of_a_started_call_that_a_newer_one_replaces() -> None:
    app: App[None] = App()
    started = threading.Event()
    release = threading.Event()
    results: list[str] = []
    errors: list[YyamaError] = []

    def slow() -> str:
        started.set()
        release.wait(5)
        return "old"

    def failing() -> str:
        raise YyamaError("No model 'x'.")

    async with app.run_test() as pilot:
        run_blocking(app, slow, results.append, on_error=errors.append, group="load")
        await wait_until(pilot, started.is_set)
        run_blocking(app, failing, results.append, on_error=errors.append, group="load")
        await wait_until(pilot, lambda: bool(errors))
        release.set()
        await pilot.pause(0.1)
    assert results == []
    assert [error.message for error in errors] == ["No model 'x'."]
