"""Fakes and helpers that the tests of all features share. The fixtures are in conftest.py."""

import ast
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from typer.testing import CliRunner

from yyama.cli import app


@dataclass(frozen=True)
class CliResult:
    """The result of one `yyama` command in a test.

    Attributes:
        exit_code: 0 for success.
        stdout: Standard output.
        stderr: Standard error.
    """

    exit_code: int
    stdout: str
    stderr: str


def run_cli(*args: str, input: str | None = None, env: dict[str, str] | None = None) -> CliResult:
    """Run `yyama <args>` in this process, with stdout and stderr captured.

    An exception that the CLI does not handle (a bug) is raised in the test, not hidden in
    the result.
    """
    result = CliRunner().invoke(app, list(args), input=input, env=env, catch_exceptions=False)
    return CliResult(result.exit_code, result.stdout, result.stderr)


def loaded_after(code: str, names: tuple[str, ...]) -> list[str]:
    """Run `code` in a new interpreter and return which of `names` it loaded.

    A new interpreter, because in the test process other tests have loaded most modules.
    """
    probe = f"{code}\nimport sys\nprint([name for name in {names!r} if name in sys.modules])\n"
    result = subprocess.run(
        [sys.executable, "-c", probe], capture_output=True, text=True, timeout=60, check=False
    )
    assert result.returncode == 0, result.stderr
    return ast.literal_eval(result.stdout.strip().splitlines()[-1])


class FakeClock:
    """A clock that moves only when a test moves it, or when code calls `sleep()`.

    It has the methods of `yyama.core.clock.Clock`.
    """

    def __init__(self, start: datetime | None = None) -> None:
        self._now = start or datetime(2026, 1, 1, tzinfo=UTC)
        self._monotonic = 1000.0
        self.sleeps: list[float] = []

    def now(self) -> datetime:
        return self._now

    def monotonic(self) -> float:
        return self._monotonic

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.advance(seconds)

    def advance(self, seconds: float) -> None:
        """Move the clock forward."""
        self._now += timedelta(seconds=seconds)
        self._monotonic += seconds


@dataclass
class FakeChild:
    """A child process that does what the test says. No real process starts.

    It has the methods of `yyama.core.process.ChildProcess`.

    Attributes:
        stdout: Text that `communicate()` returns as stdout.
        stderr: Text that `communicate()` returns as stderr.
        code: The exit code after a normal end.
        hang: True for a program that never ends: `communicate()` times out until `kill()`.
        killed: True after `kill()`.
        timeouts: The `timeout` of each `communicate()` call.
    """

    stdout: str = ""
    stderr: str = ""
    code: int = 0
    hang: bool = False
    killed: bool = False
    timeouts: list[float | None] = field(default_factory=list[float | None])
    returncode: int | None = None

    def communicate(
        self, input: str | None = None, timeout: float | None = None
    ) -> tuple[str, str]:
        self.timeouts.append(timeout)
        if self.hang and not self.killed:
            raise subprocess.TimeoutExpired("fake", timeout or 0)
        self.returncode = -9 if self.killed else self.code
        return self.stdout, self.stderr

    def kill(self) -> None:
        self.killed = True


@dataclass
class FakeSpawn:
    """A spawn function (`yyama.core.process.SpawnFn`) that records each start.

    Attributes:
        child: The child that the next start returns.
        error: When set, a start raises it, as a program that is not installed does.
        calls: The arguments of each start.
    """

    child: FakeChild = field(default_factory=FakeChild)
    error: OSError | None = None
    calls: list[list[str]] = field(default_factory=list[list[str]])

    def __call__(self, args: Sequence[str]) -> FakeChild:
        self.calls.append(list(args))
        if self.error is not None:
            raise self.error
        return self.child


@dataclass
class PromptAnswers:
    """Answers for the confirmation questions of `yyama.core.console.confirm`.

    Attributes:
        reply: The answer to every question.
        questions: The questions that were asked.
    """

    reply: bool = True
    questions: list[str] = field(default_factory=list[str])

    def __call__(self, question: str) -> bool:
        self.questions.append(question)
        return self.reply
