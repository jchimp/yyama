"""Run a short-lived program with a time limit.

Why a time limit: a system tool can hang (`nvidia-smi` with a stuck driver, a WMI query), and a
command that waits for it without a limit hangs too, with no message.

This module is for tools that end by themselves. The detached start of `llama-server` is in
the server feature.
"""

import contextlib
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from yyama.core.errors import YyamaError

DEFAULT_COMMAND_TIMEOUT = 15.0
"""Seconds, when the caller gives no limit. The tools that are run answer in well under a
second; a cold PowerShell start on a slow machine with a virus scanner can need a few."""

_REAP_TIMEOUT = 2.0


@dataclass(frozen=True)
class CommandResult:
    """The result of a program that ended.

    Attributes:
        code: The exit code. On Linux, a negative number when a signal stopped the program.
        stdout: The standard output, as text.
        stderr: The standard error, as text.
    """

    code: int
    stdout: str
    stderr: str


class CommandTimeoutError(YyamaError):
    """The program did not end in time and was killed.

    It is not the same as "not installed": that is an `OSError` from the start.

    Attributes:
        command: The program.
        timeout: The limit in seconds.
    """

    def __init__(self, command: str, timeout: float) -> None:
        super().__init__(f"{command} did not end in {timeout:g} seconds and was stopped.")
        self.command = command
        self.timeout = timeout


class ChildProcess(Protocol):
    """The part of `subprocess.Popen` that `run_command` uses. Tests give a fake."""

    @property
    def returncode(self) -> int | None:
        """The exit code, or None while the process runs."""
        ...

    def communicate(
        self, input: str | None = None, timeout: float | None = None
    ) -> tuple[str, str]:
        """Wait for the end and return stdout and stderr. `input` is always None here.

        Raises:
            subprocess.TimeoutExpired: The process did not end in time.
        """
        ...

    def kill(self) -> None:
        """Stop the process at once."""
        ...


type SpawnFn = Callable[[Sequence[str]], ChildProcess]
"""Start a program with its stdout and stderr piped as text."""


def spawn_piped(args: Sequence[str]) -> ChildProcess:
    """Start a program with stdout and stderr piped and no input.

    No shell: the arguments contain file paths, and a shell would interpret their characters.

    Args:
        args: The program and its arguments.

    Raises:
        OSError: The program cannot be started, for example because it is not installed.
    """
    # On Windows a console program started from the TUI would open a console window.
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    return subprocess.Popen(
        list(args),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=flags,
    )


def run_command(
    args: Sequence[str],
    *,
    timeout: float = DEFAULT_COMMAND_TIMEOUT,
    spawn: SpawnFn = spawn_piped,
) -> CommandResult:
    """Run a program, wait for its end, and collect its output.

    Args:
        args: The program and its arguments. Must not be empty.
        timeout: The longest run time in seconds.
        spawn: Starts the program. Tests give a fake, so that no real process starts.

    Returns:
        The exit code and the output. A code that is not zero is not an error here; the
        caller decides.

    Raises:
        OSError: The program cannot be started.
        CommandTimeoutError: The program did not end in time. It was killed.
    """
    if not args:
        raise ValueError("run_command needs a program.")
    child = spawn(args)
    try:
        stdout, stderr = child.communicate(timeout=timeout)
    except subprocess.TimeoutExpired as error:
        # A program that hangs does not answer a polite request, so kill it at once.
        child.kill()
        # Collect the killed process so that it does not stay as a zombie. A grandchild that
        # holds the pipes open can block this, so it has a limit of its own.
        with contextlib.suppress(subprocess.TimeoutExpired):
            child.communicate(timeout=_REAP_TIMEOUT)
        raise CommandTimeoutError(args[0], timeout) from error
    code = child.returncode
    # communicate() returns only after the process ended, so the code is set. A fake child
    # that forgets it is a test error.
    if code is None:
        raise RuntimeError(f"{args[0]} ended without an exit code.")
    return CommandResult(code=code, stdout=stdout, stderr=stderr)
