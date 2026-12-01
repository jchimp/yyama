"""`llama-server` processes that yyama did not start (PRD 4.5, "External servers").

They are shown, and stopped only after a question (`stop --pid`). Nothing here asks: the
caller asks between `plan_stop_external` and `stop_external`.
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import PureWindowsPath

from yyama.core.errors import YyamaError
from yyama.core.paths import Paths
from yyama.server.deps import ServerDeps
from yyama.server.liveness import live_servers
from yyama.server.processes import ProcessInfo, ProcessTable, is_server_name
from yyama.server.stopping import EndResult, end_process


@dataclass(frozen=True)
class ExternalServer:
    """A `llama-server` process that yyama did not start. None: not readable.

    Attributes:
        pid: The process ID.
        port: The port, from `--port` on its command line or from its listening socket.
        host: The listen address, from `--host`.
        model: The file name of its model (`-m`) or the Hugging Face repository (`-hf`).
        exe: The path of its executable.
        started_at: Its start time.
    """

    pid: int
    port: int | None
    host: str | None
    model: str | None
    exe: str | None
    started_at: datetime | None


@dataclass(frozen=True)
class ExternalStopResult:
    """The result of `stop_external`."""

    server: ExternalServer
    end: EndResult


def _option(cmdline: Sequence[str], names: tuple[str, ...]) -> str | None:
    value: str | None = None
    for index, word in enumerate(cmdline):
        for name in names:
            if word == name and index + 1 < len(cmdline):
                value = cmdline[index + 1]
            elif word.startswith(f"{name}="):
                value = word.split("=", 1)[1]
    # The last one wins, as llama-server reads a repeated option.
    return value


def _port(text: str | None) -> int | None:
    if text is None or not text.isdigit():
        return None
    port = int(text)
    return port if 1 <= port <= 65535 else None


def describe_external(info: ProcessInfo, processes: ProcessTable) -> ExternalServer:
    """Read what can be read about a `llama-server` process.

    Args:
        info: The process.
        processes: The process table, for the listening sockets.
    """
    cmdline = info.cmdline or ()
    port = _port(_option(cmdline, ("--port",)))
    if port is None:
        # Not on the command line: the default port or an environment variable. The socket
        # tells, once the server listens.
        listening = processes.listening_ports(info.pid)
        port = listening[0] if listening else None
    model_path = _option(cmdline, ("-m", "--model"))
    # PureWindowsPath splits at `/` and `\`, so the file name is found for both systems.
    model = (
        PureWindowsPath(model_path).name
        if model_path is not None
        else _option(cmdline, ("-hf", "--hf-repo"))
    )
    return ExternalServer(
        pid=info.pid,
        port=port,
        host=_option(cmdline, ("--host",)),
        model=model,
        exe=info.exe,
        started_at=info.started_at,
    )


def list_external_servers(
    processes: ProcessTable, managed_pids: Collection[int]
) -> list[ExternalServer]:
    """List the `llama-server` processes that are not in `state.json`.

    Args:
        processes: The process table.
        managed_pids: The PIDs of the live recorded servers.

    Returns:
        Sorted by PID.
    """
    found = [
        describe_external(info, processes)
        for info in processes.find_servers()
        if info.pid not in managed_pids
    ]
    return sorted(found, key=lambda item: item.pid)


def plan_stop_external(paths: Paths, pid: int, deps: ServerDeps | None = None) -> ExternalServer:
    """Check that a PID is an external `llama-server` and describe it. Nothing is stopped.

    Call it before the question, also for a dry run.

    Args:
        paths: The locations.
        pid: The process ID that the user gave.
        deps: The outside world. None for the real one.

    Raises:
        YyamaError: No process has the PID; it is not a `llama-server`; its program name
            cannot be read; or yyama started it (then `stop <name>` is the command).
    """
    system = deps or ServerDeps()
    info = system.processes.inspect(pid)
    if info is None:
        raise YyamaError(f"No process has the PID {pid}.", "Use `yyama ps` to see the servers.")
    if info.name is None:
        raise YyamaError(
            f"The program name of the process with the PID {pid} cannot be read, so it is not "
            "stopped. yyama stops only llama-server processes."
        )
    if not is_server_name(info.name):
        raise YyamaError(
            f"The process with the PID {pid} is {info.name}, not llama-server. "
            "yyama stops only llama-server processes."
        )
    for server in live_servers(paths, system.processes):
        if server.pid == pid:
            raise YyamaError(
                f"The PID {pid} is the server '{server.name}', which yyama started.",
                f"Stop it with `yyama stop {server.name}`.",
            )
    return describe_external(info, system.processes)


def stop_external(
    paths: Paths, planned: ExternalServer, deps: ServerDeps | None = None
) -> ExternalStopResult:
    """Stop an external `llama-server`. The caller asked the user first.

    The PID is checked again: between the question and now the process can end, and the
    system can give its PID to another program.

    On Linux the process gets SIGTERM, then SIGKILL after a time limit. On Windows it is
    killed at once: the Ctrl+Break request of yyama goes to the process group of the PID, and
    an external server need not lead its own group, so the event could reach other programs
    on its console (for example the shell that started it).

    Args:
        paths: The locations.
        planned: The result of `plan_stop_external`.
        deps: The outside world. None for the real one.

    Raises:
        YyamaError: The PID is not the planned process any more, or it did not end.
    """
    system = deps or ServerDeps()
    now = plan_stop_external(paths, planned.pid, system)
    if now.started_at != planned.started_at:
        raise YyamaError(
            f"The process with the PID {planned.pid} changed since the question. "
            "Nothing was stopped.",
            "Run the command again.",
        )
    info = system.processes.inspect(planned.pid)
    if info is None:
        raise YyamaError(f"The process with the PID {planned.pid} has ended already.")
    end = end_process(system, info, request=system.platform != "win32")
    if not end.gone:
        raise YyamaError(f"The process with the PID {planned.pid} did not end after a kill.")
    return ExternalStopResult(now, end)
