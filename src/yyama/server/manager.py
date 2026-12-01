"""Start, wait for, list and stop `llama-server` processes (PRD 4.5, 6.4).

These are the plain functions that the commands and the TUI call. They print nothing and ask
nothing. Each takes `deps: ServerDeps | None`; None is the real system.

`run` never downloads: a model that is not local is an error that names `yyama pull`.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

from yyama.core.errors import YyamaError
from yyama.core.model_ref import is_model_ref, parse_model_ref
from yyama.core.paths import Paths
from yyama.core.schemas import Install, ModelFile, Profile, RunningServer, StateFile, is_valid_name
from yyama.core.store import (
    list_profile_names,
    open_stores,
    profile_exists,
    read_config,
    read_profile,
)
from yyama.files.records import get_model, missing_file_error
from yyama.profiles.args import build_args
from yyama.profiles.rules import ensure_model_profile
from yyama.server.deps import ServerDeps
from yyama.server.external import ExternalServer, list_external_servers
from yyama.server.liveness import (
    PrunedRecord,
    identify_info,
    reconcile_servers,
    remove_records,
)
from yyama.server.logs import read_last_lines, rotate_log
from yyama.server.network import ServerState, probe_health, server_url
from yyama.server.spawn import SpawnedServer, SpawnRequest, server_env
from yyama.server.stopping import KILL_WAIT_SECONDS, STOP_GRACE_SECONDS, end_process

DEFAULT_READY_TIMEOUT = 600
"""Seconds that `run` waits for the model load. A 60 GB model read from a hard disk at
150 MB/s needs about 7 minutes. The wait ends at once when the process ends, and a timeout
does not stop the server, so a long value costs nothing."""

EARLY_EXIT_LOG_LINES = 30
"""Lines of the log that are shown when a server ends before it is ready."""

PORT_SCAN_COUNT = 1000
"""Ports tried from `port_range_start` before the search gives up."""

READY_POLL_SECONDS = 0.5

_SAFE_ARGUMENT = re.compile(r"[A-Za-z0-9_\-./:=,@+\\]+")


def _sorted_list(items: list[str]) -> str:
    return ", ".join(sorted(items, key=str.lower))


def format_command(command: Path, args: list[str]) -> str:
    """Write a command as one line, for the log and for messages. The start uses the list.

    Args:
        command: The program.
        args: Its arguments.
    """
    parts = [str(command), *args]
    return " ".join(part if _SAFE_ARGUMENT.fullmatch(part) else f'"{part}"' for part in parts)


# --- What to start ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RunTarget:
    """The result of `resolve_run_target`.

    Attributes:
        profile: The profile to start.
        created_profile: True when the profile was made now, for a model alias.
    """

    profile: Profile
    created_profile: bool


def _find_by_source(models: list[ModelFile], target: str) -> ModelFile | None:
    ref = parse_model_ref(target)
    matches = [
        model
        for model in models
        if model.source is not None
        and model.source.repo == ref.repo
        and (ref.quant is None or model.source.quant == ref.quant)
    ]
    if len(matches) > 1:
        raise YyamaError(
            f"'{target}' matches more than one local model: "
            f"{_sorted_list([model.alias for model in matches])}.",
            "Use one of these aliases.",
        )
    return matches[0] if matches else None


def resolve_run_target(paths: Paths, target: str | None) -> RunTarget:
    """Find the profile for `run [profile-or-model]`.

    Order: a profile with this name; then a local model with this alias (exact, then without
    letter case), or a Hugging Face reference (`user/repo[:QUANT]`) that a local model was
    pulled from; its profile is made when it is absent. With no name: the default profile.

    Args:
        paths: The locations.
        target: The name, or None for the default profile.

    Raises:
        YyamaError: Nothing matches (a reference that is not local names `yyama pull`), the
            model file is missing, or the profile file is not valid.
    """
    if target is None:
        name = read_config(paths).default_profile
        if name is None:
            raise YyamaError(
                "No profile or model was given, and no default profile is set.",
                "Use `yyama run <profile-or-model>`, or set a default with "
                "`yyama profile default <name>`.",
            )
        if not profile_exists(paths, name):
            raise YyamaError(
                f"The default profile '{name}' does not exist.",
                "Set another one with `yyama profile default <name>`, or give a name to "
                "`yyama run`.",
            )
        return RunTarget(read_profile(paths, name), created_profile=False)

    if is_valid_name(target) and profile_exists(paths, target):
        return RunTarget(read_profile(paths, target), created_profile=False)

    models = open_stores(paths).models.read().models
    lower = target.lower()
    model = next((item for item in models if item.alias == target), None) or next(
        (item for item in models if item.alias.lower() == lower), None
    )
    if model is None and is_model_ref(target):
        model = _find_by_source(models, target)
        if model is None:
            raise YyamaError(
                f"The model '{target}' is not local.",
                f"Download it first with `yyama pull {target}`.",
            )
    if model is None:
        profiles = list_profile_names(paths)
        aliases = [item.alias for item in models]
        raise YyamaError(
            f"No profile and no local model has the name '{target}'. "
            f"Profiles: {_sorted_list(profiles) if profiles else '(none)'}. "
            f"Models: {_sorted_list(aliases) if aliases else '(none)'}.",
            "Use `yyama pull <user/repo>` to download a model first.",
        )
    entry = get_model(paths, model.alias)
    if entry.missing:
        # Before the profile is made: a profile for a model that cannot start is of no use.
        raise missing_file_error(entry)
    created = not profile_exists(paths, model.alias)
    return RunTarget(ensure_model_profile(paths, model.alias), created_profile=created)


@dataclass(frozen=True)
class ResolvedInstall:
    """The llama.cpp install of a profile.

    Attributes:
        install: The record.
        dir: The folder of the install.
        exe: The absolute path of `llama-server`.
    """

    install: Install
    dir: Path
    exe: Path


def resolve_install(paths: Paths, profile: Profile) -> ResolvedInstall:
    """Find the install of a profile and check that its `llama-server` file exists.

    Args:
        paths: The locations.
        profile: The profile. Its `install`, or the default install.

    Raises:
        YyamaError: No install can be used. The message names `yyama llama install` or
            `yyama llama use`.
    """
    installs = open_stores(paths).installs.read().installs
    ids = [item.id for item in installs]
    install_id = profile.install or read_config(paths).default_install
    if install_id is None:
        if not installs:
            raise YyamaError(
                "No llama.cpp version is installed.", "Use `yyama llama install` first."
            )
        raise YyamaError(
            f"The profile '{profile.name}' names no install, and no default install is set.",
            f"Set one with `yyama llama use <id>`. Installed: {_sorted_list(ids)}.",
        )
    install = next((item for item in installs if item.id == install_id), None)
    if install is None:
        where = (
            "the default install"
            if profile.install is None
            else f"set in the profile '{profile.name}'"
        )
        known = f"Installed: {_sorted_list(ids)}." if ids else "Nothing is installed."
        raise YyamaError(
            f"The llama.cpp install '{install_id}' ({where}) does not exist. {known}",
            "Use `yyama llama install` to install one.",
        )
    exe = paths.install_path(install.id, install.server_path)
    if not exe.is_file():
        raise YyamaError(
            f"The install '{install.id}' has no llama-server file ({exe}).",
            f"Install it again with `yyama llama install {install.tag} --force`.",
        )
    return ResolvedInstall(install, paths.install_dir(install.id), exe)


@dataclass(frozen=True)
class ResolvedFiles:
    """The GGUF files of a profile, as absolute paths. None: the profile has no such file."""

    model: Path
    mmproj: Path | None
    draft_model: Path | None


def resolve_profile_files(paths: Paths, profile: Profile) -> ResolvedFiles:
    """Find the files of a profile: the model, and the projector and the draft model.

    Args:
        paths: The locations.
        profile: The profile.

    Raises:
        YyamaError: No local file has one of the aliases (it was removed or renamed; a
            rename does not change profiles), or a record exists but its file is not found.
    """
    models = open_stores(paths).models.read().models

    def resolve(alias: str, label: str, option: str) -> Path:
        if not any(item.alias == alias for item in models):
            known = (
                f"Known aliases: {_sorted_list([item.alias for item in models])}."
                if models
                else "There are no local files."
            )
            raise YyamaError(
                f"The profile '{profile.name}' uses the {label} '{alias}', but no local file "
                f"has that alias (it was removed or renamed). {known}",
                f"Change the profile with `yyama profile edit {profile.name} {option}`, or "
                "download the file with `yyama pull`.",
            )
        entry = get_model(paths, alias)
        if entry.missing:
            raise missing_file_error(entry)
        return entry.path

    model = resolve(profile.model, "model", "--model <alias>")
    mmproj = (
        None
        if profile.mmproj is None
        else resolve(profile.mmproj, "projector", "--mmproj <alias> (or --no-mmproj)")
    )
    draft = (
        None
        if profile.draft_model is None
        else resolve(
            profile.draft_model, "draft model", "--draft-model <alias> (or --no-draft-model)"
        )
    )
    return ResolvedFiles(model, mmproj, draft)


def choose_port(
    host: str,
    fixed_port: int | None,
    port_range_start: int,
    others: list[RunningServer],
    deps: ServerDeps,
) -> int:
    """Choose the port of a new server.

    Args:
        host: The listen address of the profile.
        fixed_port: `--port`, else the port of the profile, else None.
        port_range_start: The first port to try when no port is fixed.
        others: The records of the other servers. A server that started a moment ago does
            not listen yet, so the recorded ports are skipped, not only the busy sockets.
        deps: The outside world (the port check).

    Raises:
        YyamaError: The fixed port is in use, or no port is free in the range.
    """
    recorded = {server.port: server.name for server in others}
    if fixed_port is not None:
        owner = recorded.get(fixed_port)
        if owner is not None:
            raise YyamaError(
                f"The port {fixed_port} is used by the server '{owner}'.",
                "Give another port with --port, or stop that server.",
            )
        if not deps.port_free(host, fixed_port):
            raise YyamaError(
                f"The port {fixed_port} on {host} is in use by another program, or cannot be "
                "opened.",
                "Give another port with --port, or remove the fixed port of the profile with "
                "`yyama profile edit <name> --no-port`.",
            )
        return fixed_port
    last = min(65535, port_range_start + PORT_SCAN_COUNT - 1)
    for port in range(port_range_start, last + 1):
        if port not in recorded and deps.port_free(host, port):
            return port
    raise YyamaError(
        f"No free port from {port_range_start} to {last} on {host}.",
        "Check the host of the profile, or give a port with --port.",
    )


# --- Start -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class StartedServer:
    """A server that was started now.

    Attributes:
        server: Its record, as written to `state.json`.
        profile: The profile.
        created_profile: True when the profile was made now, for a model alias.
        log_file: The log of the server.
        command: The executable and its arguments, for display.
        handle: The process. Only the command that started it has it; `wait_until_ready`
            uses it to see an early end at once.
        removed_stale: A record of this profile whose process had ended, removed now.
        log_warning: The large log could not be renamed. The server started anyway.
    """

    server: RunningServer
    profile: Profile
    created_profile: bool
    log_file: Path
    command: list[str]
    handle: SpawnedServer
    removed_stale: PrunedRecord | None = None
    log_warning: str | None = None
    status: Literal["started"] = "started"


@dataclass(frozen=True)
class AlreadyRunning:
    """A server of the profile runs already. Nothing was started."""

    server: RunningServer
    profile: Profile
    log_file: Path
    status: Literal["already running"] = "already running"


type StartResult = StartedServer | AlreadyRunning


def start_server(
    paths: Paths,
    target: str | None = None,
    *,
    port: int | None = None,
    deps: ServerDeps | None = None,
) -> StartResult:
    """Start `llama-server` for a profile, detached, and record it in `state.json`.

    Returns right after the start; call `wait_until_ready` to wait for the model load. One
    server per profile: when a server of the profile runs, nothing is started.

    Args:
        paths: The locations.
        target: A profile name, a model alias or a Hugging Face reference of a local model.
            None for the default profile.
        port: Overrides the port of the profile.
        deps: The outside world. None for the real one.

    Raises:
        YyamaError: The name matches nothing, the install or a file is missing, the port is
            in use, or the process cannot be started.
    """
    system = deps or ServerDeps()
    run_target = resolve_run_target(paths, target)
    profile = run_target.profile
    log_file = paths.log_file(profile.name)

    reconciled = reconcile_servers(paths, system.processes)
    running = next((item for item in reconciled.live if item.name == profile.name), None)
    if running is not None:
        return AlreadyRunning(running, profile, log_file)
    stale = next((item for item in reconciled.pruned if item.server.name == profile.name), None)

    resolved_install = resolve_install(paths, profile)
    files = resolve_profile_files(paths, profile)
    port_range_start = read_config(paths).port_range_start
    log_file.parent.mkdir(parents=True, exist_ok=True)

    # The port choice, the start and the record are one step under the lock of the state
    # file: two `run` commands at the same time must not take the same port, or start two
    # servers for one profile.
    outcome: list[StartedServer | AlreadyRunning] = []
    spawned: list[SpawnedServer] = []

    def start(state: StateFile) -> StateFile:
        current = next((item for item in state.servers if item.name == profile.name), None)
        if current is not None:
            check = identify_info(paths, current, system.processes.inspect(current.pid))
            if check.identity in ("ours", "unknown"):
                # Another `run` started this profile after the check above.
                outcome.append(AlreadyRunning(current, profile, log_file))
                return state
        others = [item for item in state.servers if item.name != profile.name]
        chosen = choose_port(
            profile.host,
            port if port is not None else profile.port,
            port_range_start,
            others,
            system,
        )
        args = build_args(
            profile,
            model_path=files.model,
            port=chosen,
            mmproj_path=files.mmproj,
            draft_path=files.draft_model,
        )
        # No server of this profile runs, and the lock keeps a second `run` out, so nothing
        # writes to the log while it is renamed.
        log_warning = rotate_log(log_file, paths.old_log_file(profile.name))
        with log_file.open("a", encoding="utf-8") as log:
            log.write(
                f"\n[yyama] {system.clock.now().isoformat(timespec='seconds')} start of "
                f"'{profile.name}': {format_command(resolved_install.exe, args)}\n"
            )
        try:
            handle = system.spawn(
                SpawnRequest(
                    command=resolved_install.exe,
                    args=args,
                    cwd=resolved_install.dir,
                    env=server_env(system.env, system.platform, resolved_install.exe.parent),
                    log_file=log_file,
                )
            )
        except OSError as error:
            raise YyamaError(
                f"Could not start {resolved_install.exe}: {error}",
                f"Check the install, or install it again with "
                f"`yyama llama install {resolved_install.install.tag} --force`.",
            ) from error
        spawned.append(handle)
        server = RunningServer(
            name=profile.name,
            model=profile.model,
            mmproj=profile.mmproj,
            draft_model=profile.draft_model,
            install=resolved_install.install.id,
            pid=handle.pid,
            host=profile.host,
            port=chosen,
            # Taken after the start, so that it is near the start time that the system keeps
            # for the process. The liveness check compares the two.
            started_at=system.clock.now(),
        )
        outcome.append(
            StartedServer(
                server=server,
                profile=profile,
                created_profile=run_target.created_profile,
                log_file=log_file,
                command=[str(resolved_install.exe), *args],
                handle=handle,
                removed_stale=stale,
                log_warning=log_warning,
            )
        )
        state.servers = [*others, server]
        return state

    try:
        open_stores(paths).state.update(start)
    except BaseException:
        if spawned:
            # The record was not written. A server with no record cannot be found by `ps`
            # or `stop`, so it is stopped now. The PID is from the start a moment ago.
            system.processes.kill(spawned[0].pid)
        raise
    return outcome[-1]


# --- Wait ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Ready:
    """The server answers `/health` with 200: the model is loaded."""

    elapsed: float
    status: Literal["ready"] = "ready"


@dataclass(frozen=True)
class TimedOut:
    """The server still loads after the time limit. It was not stopped."""

    elapsed: float
    status: Literal["timeout"] = "timeout"


@dataclass(frozen=True)
class Exited:
    """The process ended before it was ready. Its record was removed.

    Attributes:
        exit_code: The exit code, when the command that started it knows it.
        log_tail: The last lines of the log.
        log_file: The log.
    """

    exit_code: int | None
    log_tail: list[str]
    log_file: Path
    status: Literal["exited"] = "exited"


type WaitResult = Ready | TimedOut | Exited

type ProgressFn = Callable[[float, ServerState], None]
"""Gets the seconds since the wait started and the state of the server, before each wait."""


def wait_until_ready(
    paths: Paths,
    server: RunningServer,
    *,
    timeout: float = DEFAULT_READY_TIMEOUT,
    handle: SpawnedServer | None = None,
    on_progress: ProgressFn | None = None,
    poll_seconds: float = READY_POLL_SECONDS,
    deps: ServerDeps | None = None,
) -> WaitResult:
    """Wait until the server answers `GET /health` with 200.

    When the process ends first, its record is removed and the last lines of its log are
    returned. On a timeout nothing is stopped: a large model can need more time.

    Args:
        paths: The locations.
        server: The record of the server.
        timeout: Seconds.
        handle: From `start_server`. Without it, the PID tells that the process ended.
        on_progress: Called before each wait.
        poll_seconds: Seconds between two checks.
        deps: The outside world. None for the real one.
    """
    system = deps or ServerDeps()
    begin = system.clock.monotonic()
    with system.open_client() as client:
        while True:
            code = None if handle is None else handle.poll()
            ended = code is not None or (
                handle is None
                and identify_info(paths, server, system.processes.inspect(server.pid)).identity
                in ("gone", "foreign")
            )
            if ended:
                remove_records(paths, [server])
                log_file = paths.log_file(server.name)
                try:
                    tail = read_last_lines(log_file, EARLY_EXIT_LOG_LINES)
                except FileNotFoundError:
                    tail = []
                return Exited(code, tail, log_file)
            state = probe_health(client, server.host, server.port)
            elapsed = system.clock.monotonic() - begin
            if state == "ready":
                return Ready(elapsed)
            if elapsed >= timeout:
                return TimedOut(elapsed)
            if on_progress is not None:
                on_progress(elapsed, state)
            system.clock.sleep(poll_seconds)


# --- List ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ServerStatus:
    """One live recorded server for a list.

    Attributes:
        server: The record.
        url: The root URL, as a client on this machine reaches it.
        state: The answer of `/health`, or None when it was not asked.
        uptime_seconds: Seconds since the start.
    """

    server: RunningServer
    url: str
    state: ServerState | None
    uptime_seconds: float


@dataclass(frozen=True)
class ServerList:
    """The result of `list_servers`.

    Attributes:
        servers: The live servers that yyama started, sorted by name.
        external: The `llama-server` processes that yyama did not start, sorted by PID.
        pruned: Records that were removed now because their process ended.
    """

    servers: list[ServerStatus]
    external: list[ExternalServer]
    pruned: list[PrunedRecord]


def _uptime(now: datetime, started_at: datetime) -> float:
    return max(0.0, (now - started_at).total_seconds())


def list_servers(
    paths: Paths,
    *,
    check_health: bool = True,
    include_external: bool = True,
    deps: ServerDeps | None = None,
) -> ServerList:
    """List the running servers, and remove the records of servers that ended.

    Args:
        paths: The locations.
        check_health: Ask `/health` of each server (up to 2 seconds each when one hangs).
        include_external: Also look for `llama-server` processes that yyama did not start.
        deps: The outside world. None for the real one.
    """
    system = deps or ServerDeps()
    reconciled = reconcile_servers(paths, system.processes)
    now = system.clock.now()
    statuses: list[ServerStatus] = []
    if check_health and reconciled.live:
        with system.open_client() as client:
            for server in reconciled.live:
                statuses.append(
                    ServerStatus(
                        server,
                        server_url(server.host, server.port),
                        probe_health(client, server.host, server.port),
                        _uptime(now, server.started_at),
                    )
                )
    else:
        statuses = [
            ServerStatus(
                server,
                server_url(server.host, server.port),
                None,
                _uptime(now, server.started_at),
            )
            for server in reconciled.live
        ]
    external = (
        list_external_servers(system.processes, {server.pid for server in reconciled.live})
        if include_external
        else []
    )
    return ServerList(statuses, external, reconciled.pruned)


# --- Stop ------------------------------------------------------------------------------------


type StopOutcome = Literal["stopped", "not running", "not ours", "unverified"]
"""- `stopped`: the process ended and the record was removed.
- `not running`: no process had the PID. The record was removed.
- `not ours`: another program has the PID now. Nothing was stopped; the record was removed.
- `unverified`: the process could not be checked. Nothing was stopped; the record was KEPT,
  because the server probably still runs and must stay visible."""


@dataclass(frozen=True)
class StopResult:
    """The result of a stop of one recorded server.

    Attributes:
        server: The record.
        outcome: See `StopOutcome`.
        forced: True when the process was killed because it did not end on request.
        detail: One sentence for the user about what was found.
    """

    server: RunningServer
    outcome: StopOutcome
    forced: bool
    detail: str


def _stop_record(
    paths: Paths,
    server: RunningServer,
    system: ServerDeps,
    grace_seconds: float,
    kill_wait_seconds: float,
) -> StopResult:
    info = system.processes.inspect(server.pid)
    check = identify_info(paths, server, info)
    if check.identity == "gone" or check.identity == "foreign" or info is None:
        remove_records(paths, [server])
        outcome: StopOutcome = "not running" if check.identity == "gone" else "not ours"
        return StopResult(server, outcome, forced=False, detail=check.detail)
    if check.identity == "unknown":
        return StopResult(server, "unverified", forced=False, detail=check.detail)
    end = end_process(
        system,
        info,
        request=True,
        grace_seconds=grace_seconds,
        kill_wait_seconds=kill_wait_seconds,
    )
    if not end.gone:
        raise YyamaError(
            f"The server '{server.name}' (PID {server.pid}) did not end "
            f"{kill_wait_seconds:g} seconds after a kill. Its record was kept.",
            "Try again.",
        )
    remove_records(paths, [server])
    return StopResult(server, "stopped", forced=end.forced, detail=check.detail)


def stop_server(
    paths: Paths,
    name: str,
    *,
    grace_seconds: float = STOP_GRACE_SECONDS,
    kill_wait_seconds: float = KILL_WAIT_SECONDS,
    deps: ServerDeps | None = None,
) -> StopResult:
    """Stop one recorded server and remove its record.

    The PID is checked first: it must still be the server that was started (see
    `liveness.identify_info`). The process is asked to end (Ctrl+Break on Windows, SIGTERM on
    Linux) and killed after `grace_seconds`.

    Args:
        paths: The locations.
        name: The server name (the profile name).
        grace_seconds: Time to end on request.
        kill_wait_seconds: Time to be gone after the kill.
        deps: The outside world. None for the real one.

    Raises:
        YyamaError: No server of this name is recorded, or the process did not end.
    """
    system = deps or ServerDeps()
    servers = open_stores(paths).state.read().servers
    server = next((item for item in servers if item.name == name), None)
    if server is None:
        known = (
            f"Recorded servers: {_sorted_list([item.name for item in servers])}."
            if servers
            else "No server is recorded."
        )
        raise YyamaError(f"No server '{name}' is recorded. {known}", "Use `yyama ps`.")
    return _stop_record(paths, server, system, grace_seconds, kill_wait_seconds)


def stop_all_servers(
    paths: Paths,
    *,
    grace_seconds: float = STOP_GRACE_SECONDS,
    kill_wait_seconds: float = KILL_WAIT_SECONDS,
    deps: ServerDeps | None = None,
) -> list[StopResult]:
    """Stop every recorded server. External servers are not touched.

    One failure does not stop the others; the failures are raised together at the end.

    Args:
        paths: The locations.
        grace_seconds: Time to end on request, for each server.
        kill_wait_seconds: Time to be gone after the kill.
        deps: The outside world. None for the real one.

    Raises:
        YyamaError: At least one server did not end. The message names each one.
    """
    system = deps or ServerDeps()
    results: list[StopResult] = []
    failures: list[str] = []
    for server in open_stores(paths).state.read().servers:
        try:
            results.append(_stop_record(paths, server, system, grace_seconds, kill_wait_seconds))
        except YyamaError as error:
            failures.append(error.message)
    if failures:
        raise YyamaError(" ".join(failures), "Try again.")
    return results
