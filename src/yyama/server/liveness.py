"""Which recorded servers still run (PRD 4.5, 6.4).

A record in `state.json` can outlive its process: the server can crash, or be killed by hand.
The operating system also gives a PID to a new process after the old one ended, so a PID
alone does not prove that the record's server still runs.

`live_servers()` is the one function that every feature calls for "which servers run now".
It removes the records of servers that ended on the way.

This module imports only `core` and `yyama.server.processes`. The files, installer and
profiles features import it, and the rest of the server feature imports them; an import of a
feature here would make an import cycle.
"""

from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Literal

from yyama.core.paths import Paths
from yyama.core.schemas import RunningServer, StateFile
from yyama.core.store import open_stores
from yyama.server import processes as process_module
from yyama.server.processes import ProcessInfo, ProcessTable, is_server_name

START_TOLERANCE = timedelta(seconds=10)
"""Largest accepted difference between `started_at` in the record and the start time that
the system reports. The record is taken a few milliseconds after the start, and Linux gives
the start time in clock ticks, so the real difference is far below a second. Ten seconds
leaves room for a slow machine, and is far too short for the system to give the same PID to
a new `llama-server`."""

type Identity = Literal["ours", "gone", "foreign", "unknown"]
"""- `ours`: the process is the `llama-server` of the record.
- `gone`: no process has the PID.
- `foreign`: another process has the PID now.
- `unknown`: a process has the PID, but the system did not give enough data to compare."""


@dataclass(frozen=True)
class IdentityResult:
    """The result of `identify_server`.

    Attributes:
        identity: See `Identity`.
        detail: One sentence for the user that says what was found.
    """

    identity: Identity
    detail: str


@dataclass(frozen=True)
class PrunedRecord:
    """A record that was removed because its process is not the server any more."""

    server: RunningServer
    reason: Literal["gone", "foreign"]
    detail: str


@dataclass(frozen=True)
class ReconcileResult:
    """The result of `reconcile_servers`.

    Attributes:
        live: Records whose process is the server, or could not be checked. Sorted by name.
        pruned: Records that were removed now.
    """

    live: list[RunningServer]
    pruned: list[PrunedRecord]


def default_processes() -> ProcessTable:
    """Return the process table of the system.

    Looked up at each call, so that a test can replace `processes.SYSTEM_PROCESSES`.
    """
    return process_module.SYSTEM_PROCESSES


def _same_file(actual: str, expected: Path) -> bool:
    try:
        # samefile() sees through links and, on Windows, through letter case.
        return Path(actual).samefile(expected)
    except OSError:
        return str(Path(actual)).casefold() == str(expected).casefold()


def _expected_exe(paths: Paths, server: RunningServer) -> Path | None:
    installs = open_stores(paths).installs.read().installs
    install = next((item for item in installs if item.id == server.install), None)
    if install is None:
        return None
    return paths.install_path(install.id, install.server_path)


def identify_info(paths: Paths, server: RunningServer, info: ProcessInfo | None) -> IdentityResult:
    """Compare what the system says about a PID with the record of a server.

    Three facts are compared, each when the system gives it:

    1. The program name must be `llama-server` (PRD 6.4).
    2. The start time must be `started_at` of the record, within `START_TOLERANCE`. A PID
       that was given again belongs to a process that started later.
    3. The executable must be the `llama-server` of the install in the record.

    One fact that differs gives `foreign`. `ours` needs the name and the start time; when one
    of them cannot be read, the result is `unknown`, never `ours`.

    Args:
        paths: The locations.
        server: The record.
        info: What the system says about `server.pid`, or None when no process has it.
    """
    pid = server.pid
    if info is None:
        return IdentityResult("gone", f"No process has the PID {pid}.")
    if info.name is not None and not is_server_name(info.name):
        return IdentityResult(
            "foreign", f"The PID {pid} belongs to another program now ({info.name})."
        )
    if info.started_at is not None:
        difference = abs(info.started_at - server.started_at)
        if difference > START_TOLERANCE:
            return IdentityResult(
                "foreign",
                f"The PID {pid} belongs to a process that started at "
                f"{info.started_at.isoformat(timespec='seconds')}, but '{server.name}' started "
                f"at {server.started_at.isoformat(timespec='seconds')}.",
            )
    if info.exe is not None:
        expected = _expected_exe(paths, server)
        if expected is not None and not _same_file(info.exe, expected):
            return IdentityResult(
                "foreign", f"The PID {pid} belongs to another program now ({info.exe})."
            )
    if info.name is None or info.started_at is None:
        missing = "program name" if info.name is None else "start time"
        return IdentityResult(
            "unknown", f"The system did not give the {missing} of the process with the PID {pid}."
        )
    return IdentityResult("ours", f"The PID {pid} is the llama-server that was started.")


def identify_server(
    paths: Paths, server: RunningServer, processes: ProcessTable | None = None
) -> IdentityResult:
    """Check that the PID of a record still belongs to the `llama-server` that was started.

    Args:
        paths: The locations.
        server: The record.
        processes: The process table. None for the real one.
    """
    table = processes or default_processes()
    return identify_info(paths, server, table.inspect(server.pid))


def remove_records(paths: Paths, records: list[RunningServer]) -> None:
    """Remove records from `state.json`.

    A record is matched by name and PID, so a newer record of the same name (from a `run`
    in the meantime) stays.

    Args:
        paths: The locations.
        records: The records to remove.
    """
    if not records:
        return
    keys = {(record.name, record.pid) for record in records}

    def drop(state: StateFile) -> StateFile:
        state.servers = [item for item in state.servers if (item.name, item.pid) not in keys]
        return state

    open_stores(paths).state.update(drop)


def reconcile_servers(paths: Paths, processes: ProcessTable | None = None) -> ReconcileResult:
    """Compare every record with the processes, and remove the records of ended servers.

    A record that cannot be checked (`unknown`) is kept: to lose a server that still runs is
    worse than to show one that does not.

    Args:
        paths: The locations.
        processes: The process table. None for the real one.

    Raises:
        YyamaError: `state.json` is not valid, or its lock is not free in time.
    """
    table = processes or default_processes()
    servers = open_stores(paths).state.read().servers
    live: list[RunningServer] = []
    pruned: list[PrunedRecord] = []
    for server in servers:
        result = identify_server(paths, server, table)
        if result.identity == "gone" or result.identity == "foreign":
            pruned.append(PrunedRecord(server, result.identity, result.detail))
        else:
            live.append(server)
    remove_records(paths, [item.server for item in pruned])
    return ReconcileResult(sorted(live, key=lambda item: item.name.lower()), pruned)


def live_servers(paths: Paths, processes: ProcessTable | None = None) -> list[RunningServer]:
    """Return the recorded servers that still run, and remove the records of the others.

    Use this, not a plain read of `state.json`, wherever a running server matters: a record
    of a crashed server must not block a delete or show as running.

    Args:
        paths: The locations.
        processes: The process table. None for the real one.

    Raises:
        YyamaError: `state.json` is not valid, or its lock is not free in time.
    """
    return reconcile_servers(paths, processes).live
