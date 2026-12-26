"""Fixtures for the tests of all features. The fake classes are in tests/support.py."""

import gc
from collections.abc import Callable
from pathlib import Path

import pytest

from tests.support import CliResult, FakeClock, FakeSpawn, PromptAnswers, run_cli
from yyama.core import console
from yyama.core.paths import HOME_ENV_VAR, Paths, get_paths


def pytest_collection_finish(session: pytest.Session) -> None:
    """Exclude the objects that live for the whole session from garbage collection.

    After the collection, the imported modules and the collected tests are about 140,000
    objects, and each full collection walks them all again. The TUI tests make much garbage, so
    full collections are frequent there. `gc.freeze()` moves the objects of this moment to a
    generation that the collector skips; the garbage of the tests is collected as before.
    """
    del session
    gc.collect()
    gc.freeze()


@pytest.fixture(autouse=True)
def yyama_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point `YYAMA_HOME` at a new temporary folder, for every test.

    Autouse, so that no test can touch the real `~/.yyama`. The folder does not exist yet,
    as on a new machine.
    """
    home = tmp_path / "yyama-home"
    monkeypatch.setenv(HOME_ENV_VAR, str(home))
    # Output in tests must not depend on the terminal of the person who runs them.
    monkeypatch.delenv("NO_COLOR", raising=False)
    # Typer writes color codes into the captured `--help` text when `GITHUB_ACTIONS`,
    # `FORCE_COLOR` or `PY_COLORS` is set. It reads them one time, at import, so a change of
    # the environment here would be too late.
    monkeypatch.setattr("typer.rich_utils.FORCE_TERMINAL", False)
    return home


@pytest.fixture
def paths(yyama_home: Path) -> Paths:
    """The default locations in the temporary data folder (no folder settings)."""
    return get_paths(yyama_home)


@pytest.fixture
def cli() -> Callable[..., CliResult]:
    """Run `yyama` in this process: `cli("config", "get")` returns a `CliResult`.

    Keyword arguments: `input` (text for stdin) and `env` (more environment variables).
    """
    return run_cli


@pytest.fixture
def fake_clock() -> FakeClock:
    """A clock that moves only on `advance()` and `sleep()`."""
    return FakeClock()


@pytest.fixture
def fake_spawn() -> FakeSpawn:
    """A spawn function that starts no process. Set `fake_spawn.child` to shape the result."""
    return FakeSpawn()


@pytest.fixture
def answer_prompts(monkeypatch: pytest.MonkeyPatch) -> PromptAnswers:
    """Answer every confirmation question with `answer_prompts.reply` (default yes).

    Without this fixture, a question in a test fails: the test input is not a terminal.
    """
    answers = PromptAnswers()
    monkeypatch.setattr(console, "ask_on_terminal", answers)
    return answers
