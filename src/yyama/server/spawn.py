"""The detached start of `llama-server` (PRD 6.4).

The process must survive the end of the command that started it and the close of its
terminal. There is no daemon: after the start, `state.json` is the only link to it.
"""

import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

_ERROR_ACCESS_DENIED = 5


@dataclass(frozen=True)
class SpawnRequest:
    """What the process manager asks the system to start.

    Attributes:
        command: Absolute path of the `llama-server` executable.
        args: One entry per argument. Never joined into a shell string.
        cwd: The working folder: the install folder.
        env: The whole environment of the process.
        log_file: stdout and stderr are appended to this file.
    """

    command: Path
    args: list[str]
    cwd: Path
    env: Mapping[str, str]
    log_file: Path


class SpawnedServer(Protocol):
    """A started process. `subprocess.Popen` has this form."""

    @property
    def pid(self) -> int:
        """The process ID."""
        ...

    def poll(self) -> int | None:
        """The exit code when the process has ended, else None."""
        ...


type SpawnServerFn = Callable[[SpawnRequest], SpawnedServer]
"""Starts a server. Raises `OSError` when the program cannot be started."""


def server_env(env: Mapping[str, str], platform: str, exe_dir: Path) -> dict[str, str]:
    """Build the environment of the server process.

    The Linux release archives of llama.cpp have the shared libraries next to `llama-server`.
    Not every release has a run path that points at its own folder, so that folder goes first
    in the library search path. Windows always searches the folder of the executable first,
    so nothing changes there.

    Args:
        env: The environment of this process.
        platform: `sys.platform`.
        exe_dir: The folder of `llama-server`.

    Returns:
        A new mapping. `env` is not changed.
    """
    result = dict(env)
    name = {"linux": "LD_LIBRARY_PATH", "darwin": "DYLD_LIBRARY_PATH"}.get(platform)
    if name is not None:
        current = result.get(name, "")
        result[name] = str(exe_dir) if current == "" else f"{exe_dir}:{current}"
    return result


def spawn_detached(request: SpawnRequest) -> SpawnedServer:
    """Start a process that survives this program and its terminal.

    - Output goes to a file handle, not a pipe: a pipe closes when this program ends, and the
      server would then fail at its next write.
    - Windows: no console window, its own process group (so `stop` can send Ctrl+Break to it
      alone, see `processes.request_stop`), and out of the job object of the parent when the
      job allows it. A terminal or a launcher can put its children in a job that kills them
      when it closes.
    - Linux: a new session, so the close of the terminal (SIGHUP) and Ctrl+C there do not
      reach it.

    Args:
        request: What to start.

    Raises:
        OSError: The program cannot be started.
    """
    args = [str(request.command), *request.args]
    with request.log_file.open("ab") as log:
        if sys.platform == "win32":
            flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
            try:
                return subprocess.Popen(
                    args,
                    cwd=request.cwd,
                    env=dict(request.env),
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=log,
                    creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB,
                )
            except OSError as error:
                # The job of the parent does not allow a break away. Started in the job, the
                # server still runs after this program ends, unless the job is closed.
                if getattr(error, "winerror", None) != _ERROR_ACCESS_DENIED:
                    raise
            return subprocess.Popen(
                args,
                cwd=request.cwd,
                env=dict(request.env),
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                creationflags=flags,
            )
        return subprocess.Popen(
            args,
            cwd=request.cwd,
            env=dict(request.env),
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            start_new_session=True,
        )
