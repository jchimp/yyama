"""The process table of the operating system, as a parameter.

Everything the process manager asks the system about a PID goes through `ProcessTable`, so a
unit test gives a fake and touches no real process. `SYSTEM_PROCESSES` is the real one, on
top of `psutil`.

This module imports only `core` and `psutil`. The files, installer and profiles features
import `yyama.server.liveness`, which imports this module; an import of a feature from here
would make an import cycle.
"""

import signal
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

import psutil

from yyama.core.process import SpawnFn, run_command, spawn_piped

SERVER_NAMES = ("llama-server", "llama-server.exe")
"""Program names of `llama-server`, compared without letter case."""

_STOP_HELPER_TIMEOUT = 10.0

# Run in a separate short-lived Python process on Windows. A console control event reaches
# only processes that share a console; the server has its own hidden console, so the helper
# leaves its own console, attaches to the server's, and sends Ctrl+Break to the process group
# of the server (its PID: the server is started with CREATE_NEW_PROCESS_GROUP). Ctrl+C would
# not work: a new process group starts with Ctrl+C disabled. llama-server handles Ctrl+Break
# like Ctrl+C: it finishes its work and exits with code 0.
_WINDOWS_STOP_HELPER = """
import ctypes, sys
kernel32 = ctypes.windll.kernel32
pid = int(sys.argv[1])
kernel32.FreeConsole()
if not kernel32.AttachConsole(pid):
    sys.exit(2)
if not kernel32.GenerateConsoleCtrlEvent(1, pid):
    sys.exit(3)
"""


def is_server_name(name: str) -> bool:
    """Return True when a program name is the name of `llama-server`.

    Args:
        name: The program name, for example `llama-server.exe`.
    """
    return name.lower() in SERVER_NAMES


@dataclass(frozen=True)
class ProcessInfo:
    """What the system tells about one process. A field is None when it cannot be read.

    Attributes:
        pid: The process ID.
        name: The program name, for example `llama-server.exe`.
        exe: The absolute path of the executable.
        started_at: The start time, in UTC.
        cmdline: The program and its arguments.
    """

    pid: int
    name: str | None
    exe: str | None
    started_at: datetime | None
    cmdline: tuple[str, ...] | None = None


class ProcessTable(Protocol):
    """The questions and requests about processes that the process manager uses."""

    def inspect(self, pid: int) -> ProcessInfo | None:
        """Return what is known about a PID, or None when no process has it."""
        ...

    def find_servers(self) -> list[ProcessInfo]:
        """Return every process whose program name is `llama-server`."""
        ...

    def listening_ports(self, pid: int) -> list[int]:
        """Return the TCP ports that a process listens on. Empty when unknown."""
        ...

    def request_stop(self, pid: int) -> bool:
        """Ask a process to end. Return False when the request could not be sent."""
        ...

    def kill(self, pid: int) -> None:
        """End a process at once. No error when it has ended already."""
        ...


def _read[T](read: Callable[[], T]) -> T | None:
    # Access denied is normal for a process of another user or a protected one: that fact
    # is then unknown, not an error. NoSuchProcess (and ZombieProcess) go to the caller.
    try:
        return read()
    except psutil.AccessDenied:
        return None


def _info(process: psutil.Process) -> ProcessInfo | None:
    try:
        with process.oneshot():
            if _read(process.status) == psutil.STATUS_ZOMBIE:
                return None
            created = _read(process.create_time)
            cmdline = _read(process.cmdline)
            return ProcessInfo(
                pid=process.pid,
                name=_read(process.name),
                exe=_read(process.exe) or None,
                started_at=None if created is None else datetime.fromtimestamp(created, UTC),
                cmdline=None if cmdline is None else tuple(cmdline),
            )
    except psutil.NoSuchProcess:
        # Also a zombie: a process that has ended but was not collected yet.
        return None


class PsutilProcesses:
    """`ProcessTable` on top of the real `psutil`.

    Attributes:
        spawn: Starts the stop helper on Windows. Tests give a fake.
        platform: `sys.platform` of the machine.
    """

    def __init__(self, *, spawn: SpawnFn = spawn_piped, platform: str = sys.platform) -> None:
        self.spawn = spawn
        self.platform = platform

    def inspect(self, pid: int) -> ProcessInfo | None:
        """Return what is known about a PID, or None when no process has it."""
        try:
            return _info(psutil.Process(pid))
        except psutil.NoSuchProcess:
            return None

    def find_servers(self) -> list[ProcessInfo]:
        """Return every process whose program name is `llama-server`."""
        found: list[ProcessInfo] = []
        for process in psutil.process_iter():
            try:
                name = _read(process.name)
            except psutil.NoSuchProcess:
                continue
            if name is not None and is_server_name(name):
                info = _info(process)
                if info is not None:
                    found.append(info)
        return found

    def listening_ports(self, pid: int) -> list[int]:
        """Return the TCP ports that a process listens on. Empty when unknown."""
        listening: set[int] = set()
        try:
            for connection in psutil.Process(pid).net_connections(kind="tcp"):
                if connection.status == psutil.CONN_LISTEN and connection.laddr:
                    listening.add(connection.laddr[1])
        except psutil.NoSuchProcess:
            return []
        except psutil.AccessDenied:
            # The table of the whole system can be readable when the one of the process is not.
            try:
                for connection in psutil.net_connections(kind="tcp"):
                    if (
                        connection.pid == pid
                        and connection.status == psutil.CONN_LISTEN
                        and connection.laddr
                    ):
                        listening.add(connection.laddr[1])
            except (psutil.AccessDenied, OSError):
                return []
        return sorted(listening)

    def request_stop(self, pid: int) -> bool:
        """Ask a process to end: SIGTERM on Linux, Ctrl+Break on Windows.

        On Windows this works only for a process that leads its own process group on its own
        console, as `spawn_detached` starts the server. Do not call it for a process that
        yyama did not start.
        """
        if self.platform == "win32":
            try:
                result = run_command(
                    [sys.executable, "-I", "-c", _WINDOWS_STOP_HELPER, str(pid)],
                    timeout=_STOP_HELPER_TIMEOUT,
                    spawn=self.spawn,
                )
            except OSError:
                return False
            return result.code == 0
        try:
            psutil.Process(pid).send_signal(signal.SIGTERM)
        except psutil.NoSuchProcess:
            return True
        except psutil.AccessDenied:
            return False
        return True

    def kill(self, pid: int) -> None:
        """End a process at once (TerminateProcess on Windows, SIGKILL on Linux)."""
        try:
            psutil.Process(pid).kill()
        except psutil.NoSuchProcess:
            # It ended between the check and the kill. That is the wanted result.
            return


SYSTEM_PROCESSES: ProcessTable = PsutilProcesses()
"""The real process table. Code looks it up at call time, so a test can replace it."""
