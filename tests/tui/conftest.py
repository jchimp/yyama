"""Fixtures for TUI tests: fake services, and the app run headless with them."""

import asyncio
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager

import pytest
from textual._styles_cache import StylesCache
from textual.pilot import Pilot

from tests.tui.fakes import FakeServices
from yyama.core.schemas import ThemeName
from yyama.tui.app import YyamaApp
from yyama.tui.screens.dashboard import DashboardScreen

type RunTui = Callable[..., AbstractAsyncContextManager[tuple[YyamaApp, Pilot[None]]]]
"""`run_tui(size=(120, 40), ascii_mode=False, theme="dark")`, used with `async with`."""


@pytest.fixture(autouse=True)
def _drop_textual_style_cache() -> Iterator[None]:
    """Let the widgets of a finished app be freed.

    Textual 8.2 puts `functools.lru_cache(1024)` on the method `StylesCache.get_inner_outer`,
    so the cache keeps up to 1024 `StylesCache` objects of dead apps alive, with their
    rendered lines: about 430,000 objects after a few dozen apps. Every full garbage collection
    walks them, and the TUI tests then run 25 to 40% slower. The cached value depends only on
    two colors, so to empty the cache changes no result.
    """
    yield
    StylesCache.get_inner_outer.cache_clear()


@pytest.fixture
def fakes() -> Iterator[FakeServices]:
    """The fake services of the app. Set data on them before `run_tui`."""
    services = FakeServices()
    yield services
    services.release_all()


@pytest.fixture
def run_tui(fakes: FakeServices) -> RunTui:
    """Run the app headless with the fakes: `async with run_tui() as (app, pilot): ...`."""

    @asynccontextmanager
    async def run(
        *,
        size: tuple[int, int] = (120, 40),
        ascii_mode: bool = False,
        theme: ThemeName = "dark",
    ) -> AsyncIterator[tuple[YyamaApp, Pilot[None]]]:
        app = YyamaApp(fakes.services(), ascii_mode=ascii_mode, theme=theme)
        async with app.run_test(size=size) as pilot:
            await _wait_for_start(app, pilot)
            try:
                yield app, pilot
            finally:
                # A blocked fake must not keep a worker thread alive after the app.
                fakes.release_all()

    return run


async def _wait_for_start(app: YyamaApp, pilot: Pilot[None]) -> None:
    """Let the Dashboard end the reads of its start before a test does its first step.

    The Dashboard is the first tab, so its first sample, list read and setup read run in every
    test. A test that presses a key at once would race with them. A test that blocks a fake on
    purpose never gets a settled Dashboard, so this wait gives up without an error.

    The reads end a few milliseconds after the start, so the check runs every 5 ms: each
    `pilot.pause()` with no delay takes at least 20 ms, and it runs once, at the end, to let
    the app draw what the reads gave.
    """
    screen = app.screen
    if not isinstance(screen, DashboardScreen):
        await pilot.pause()
        return
    loop = asyncio.get_running_loop()
    deadline = loop.time() + 2.0
    while not screen.settled and loop.time() < deadline:
        await pilot.pause(0.005)
    await pilot.pause()


async def wait_until(
    pilot: Pilot[None], condition: Callable[[], bool], timeout: float = 5.0
) -> None:
    """Let the app run until `condition()` is true, also after a layout of what changed.

    The handler that makes the condition true can also show a widget, which gets its size only
    after the widgets have handled their messages and the screen has done its layout. So a true
    condition is followed by one short pause, and checked again. The last step before the
    return is that check, so a test can rely on the state that the condition describes.

    Raises:
        AssertionError: The condition is still false after `timeout` seconds.
    """
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        while not condition():
            if loop.time() > deadline:
                raise AssertionError("The condition did not become true in time.")
            await pilot.pause(0.02)
        await pilot.pause(0)
        if condition():
            return
