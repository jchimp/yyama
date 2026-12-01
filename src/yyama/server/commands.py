"""Commands of this feature: `run`, `stop`, `ps`, `logs` (PRD 4.5).

The commands parse, call the plain functions of `manager`, `external` and `logs`, and print.
Results go to stdout; information and progress go to stderr.
"""

import sys
import threading
from datetime import datetime
from typing import Annotated

import typer

from yyama.core.console import (
    DryRunOption,
    JsonOption,
    YesOption,
    confirm,
    echo,
    print_json,
    print_table,
    warn,
)
from yyama.core.errors import YyamaError
from yyama.core.paths import load_paths
from yyama.server.external import ExternalServer, plan_stop_external, stop_external
from yyama.server.liveness import PrunedRecord
from yyama.server.logs import DEFAULT_TAIL_LINES, follow_log, tail_log
from yyama.server.manager import (
    DEFAULT_READY_TIMEOUT,
    AlreadyRunning,
    Exited,
    ServerList,
    StopResult,
    TimedOut,
    list_servers,
    start_server,
    stop_all_servers,
    stop_server,
    wait_until_ready,
)
from yyama.server.network import ServerState, openai_base_url

API_KEY_PLACEHOLDER = "sk-no-key-required"
"""llama-server accepts any key unless it was started with `--api-key`. OpenAI clients refuse
to start without one, so the block sets this."""


def format_uptime(seconds: float) -> str:
    """Write a duration with its two largest units, for example `2h 5m`.

    Args:
        seconds: The duration.
    """
    total = int(seconds)
    days, rest = divmod(total, 86_400)
    hours, rest = divmod(rest, 3600)
    minutes, secs = divmod(rest, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    if minutes:
        return f"{minutes}m {secs}s"
    return f"{secs}s"


def _local_time(moment: datetime | None) -> str:
    return "n/a" if moment is None else moment.astimezone().strftime("%Y-%m-%d %H:%M")


def connection_lines(host: str, port: int) -> list[str]:
    """Return the lines that tell how to point an OpenAI-compatible client at a server.

    `OPENAI_BASE_URL` and `OPENAI_API_KEY` are the names that the OpenAI client libraries
    read.

    Args:
        host: The listen address of the server.
        port: Its port.
    """
    base = openai_base_url(host, port)
    return [
        f"OpenAI-compatible base URL: {base}",
        "",
        "PowerShell:",
        f'  $env:OPENAI_BASE_URL = "{base}"',
        f'  $env:OPENAI_API_KEY = "{API_KEY_PLACEHOLDER}"',
        "",
        "Bash:",
        f'  export OPENAI_BASE_URL="{base}"',
        f'  export OPENAI_API_KEY="{API_KEY_PLACEHOLDER}"',
    ]


def pruned_line(item: PrunedRecord) -> str:
    """Return the notice for a record that was removed because its process ended.

    Args:
        item: The removed record.
    """
    why = (
        "its process does not run any more"
        if item.reason == "gone"
        else "its PID belongs to another program now, which was not touched"
    )
    return f"Removed the record of '{item.server.name}' (PID {item.server.pid}): {why}."


def _info(text: str) -> None:
    # Information goes to stderr, so that stdout holds only the result (the URL block).
    typer.echo(text, err=True)


def _print_connection(host: str, port: int) -> None:
    for line in connection_lines(host, port):
        echo(line)


class _ProgressPrinter:
    """Prints the wait for the model load to stderr.

    On a terminal one line is drawn again; in a file or a pipe, one line every 10 seconds.
    """

    def __init__(self, name: str, redraw: bool) -> None:
        self._name = name
        self._redraw = redraw
        self._last_step = -1
        self._drew = False

    def __call__(self, elapsed: float, state: ServerState) -> None:
        seconds = int(elapsed)
        what = "loads the model" if state == "loading" else "starts"
        line = f"Waiting until '{self._name}' is ready: it {what} ({seconds} s)"
        if self._redraw:
            # The spaces remove what is left of a longer line that was drawn before.
            typer.echo(f"\r{line}   ", err=True, nl=False)
            self._drew = True
            return
        step = seconds // 10
        if step != self._last_step:
            self._last_step = step
            _info(line)

    def finish(self) -> None:
        if self._drew:
            typer.echo("", err=True)


def run(
    target: Annotated[
        str | None,
        typer.Argument(
            metavar="[PROFILE-OR-MODEL]",
            help="Profile name or model alias. Without it, the default profile.",
            show_default=False,
        ),
    ] = None,
    port: Annotated[
        int | None,
        typer.Option(
            "--port",
            min=1,
            max=65535,
            help="Port to listen on. Default: the port of the profile, or a free port.",
        ),
    ] = None,
    no_wait: Annotated[
        bool, typer.Option("--no-wait", help="Return after the start; do not wait for the load.")
    ] = False,
    timeout: Annotated[
        int,
        typer.Option("--timeout", min=1, max=86_400, help="Longest wait for the load, seconds."),
    ] = DEFAULT_READY_TIMEOUT,
) -> None:
    """Start llama-server for a profile or a local model and print the URL.

    Waits until the model is loaded. The server keeps running after this command ends.
    """
    paths = load_paths()
    result = start_server(paths, target, port=port)
    server = result.server
    if isinstance(result, AlreadyRunning):
        _info(f"'{server.name}' is already running (PID {server.pid}). No server was started.")
        _print_connection(server.host, server.port)
        return
    if result.created_profile:
        _info(f"Made the profile '{result.profile.name}' for the model '{server.model}'.")
    if result.removed_stale is not None:
        _info(pruned_line(result.removed_stale))
    if result.log_warning is not None:
        warn(result.log_warning)
    _info(
        f"Started '{server.name}' (PID {server.pid}) on {server.host}:{server.port}. "
        f"Log: {result.log_file}"
    )
    if no_wait:
        _info(f"The model of '{server.name}' can still be loading. Check with `yyama ps`.")
        _print_connection(server.host, server.port)
        return
    printer = _ProgressPrinter(server.name, sys.stderr.isatty())
    waited = wait_until_ready(
        paths, server, timeout=timeout, handle=result.handle, on_progress=printer
    )
    printer.finish()
    if isinstance(waited, Exited):
        _info(f"Last lines of {waited.log_file}:")
        for line in waited.log_tail:
            _info(f"  {line}")
        code = "" if waited.exit_code is None else f" (exit code {waited.exit_code})"
        raise YyamaError(
            f"The server '{server.name}' ended before it was ready{code}. Its record was removed.",
            f"See the full log with `yyama logs {server.name}`.",
        )
    if isinstance(waited, TimedOut):
        _print_connection(server.host, server.port)
        raise YyamaError(
            f"'{server.name}' was not ready after {timeout} seconds. It was NOT stopped and "
            "can still be loading the model.",
            f"Check with `yyama ps` and `yyama logs {server.name}`. "
            f"Stop it with `yyama stop {server.name}`.",
        )
    _info(f"'{server.name}' is ready (PID {server.pid}, loaded in {waited.elapsed:.1f} s).")
    _print_connection(server.host, server.port)


def _report_stop(result: StopResult) -> None:
    server = result.server
    if result.outcome == "stopped":
        note = " It did not end on request and was killed." if result.forced else ""
        echo(f"Stopped '{server.name}' (PID {server.pid}).{note}")
    elif result.outcome == "not running":
        echo(f"'{server.name}' was not running. {result.detail} Its record was removed.")
    elif result.outcome == "not ours":
        echo(
            f"'{server.name}' was not running. {result.detail} That process was not touched. "
            "The record was removed."
        )
    else:
        warn(
            f"did not stop '{server.name}': {result.detail} Without that check the process is "
            f"not stopped, and its record was kept. Look at the PID {server.pid} yourself."
        )


def _describe_external(server: ExternalServer) -> str:
    port = "n/a" if server.port is None else str(server.port)
    return (
        f"llama-server with the PID {server.pid}: port {port}, model {server.model or 'n/a'}, "
        f"started {_local_time(server.started_at)}, {server.exe or 'executable n/a'}"
    )


def stop(
    name: Annotated[
        str | None,
        typer.Argument(
            help="Server name (the name of its profile), as `ps` shows it.", show_default=False
        ),
    ] = None,
    all_servers: Annotated[
        bool, typer.Option("--all", help="Stop every server that yyama started.")
    ] = False,
    pid: Annotated[
        int | None,
        typer.Option(
            "--pid", min=1, help="Stop an external llama-server by PID. Asks for confirmation."
        ),
    ] = None,
    yes: YesOption = False,
    dry_run: DryRunOption = False,
) -> None:
    """Stop a running server, all of them with --all, or an external one with --pid."""
    if sum((name is not None, all_servers, pid is not None)) != 1:
        raise YyamaError(
            "Give one of: a server name, --all, or --pid <pid>.",
            "`yyama ps` shows the names and the PIDs.",
        )
    if pid is None and (yes or dry_run):
        raise YyamaError("--yes and --dry-run are for --pid only.")
    paths = load_paths()
    if pid is not None:
        # Checked before the question, also for a dry run.
        planned = plan_stop_external(paths, pid)
        echo(f"Will stop the external {_describe_external(planned)}.")
        echo("yyama did not start this server.")
        if not confirm(f"Stop the llama-server with the PID {pid}?", yes=yes, dry_run=dry_run):
            return
        result = stop_external(paths, planned)
        echo(f"Stopped the external llama-server (PID {result.server.pid}).")
        return
    if name is not None:
        results = [stop_server(paths, name)]
    else:
        results = stop_all_servers(paths)
        if not results:
            echo("No server is recorded. Nothing to stop.")
    for result in results:
        _report_stop(result)
    unverified = [result for result in results if result.outcome == "unverified"]
    if unverified:
        raise YyamaError(f"{len(unverified)} server(s) could not be checked and were not stopped.")


def _ps_json(listing: ServerList) -> dict[str, object]:
    return {
        "servers": [
            {
                **item.server.model_dump(mode="json"),
                "url": item.url,
                "base_url": openai_base_url(item.server.host, item.server.port),
                "status": item.state,
                "uptime_seconds": int(item.uptime_seconds),
            }
            for item in listing.servers
        ],
        "external": [
            {
                "pid": item.pid,
                "port": item.port,
                "host": item.host,
                "model": item.model,
                "exe": item.exe,
                "started_at": item.started_at,
            }
            for item in listing.external
        ],
        "removed": [
            {"name": item.server.name, "pid": item.server.pid, "reason": item.reason}
            for item in listing.pruned
        ],
    }


def ps(as_json: JsonOption = False) -> None:
    """Show the running servers, also the llama-server processes that yyama did not start."""
    listing = list_servers(load_paths())
    if as_json:
        print_json(_ps_json(listing))
        return
    for item in listing.pruned:
        _info(pruned_line(item))
    if not listing.servers and not listing.external:
        echo("No server is running. Start one with `yyama run <profile-or-model>`.")
        return
    rows = [
        [
            item.server.name,
            item.server.model,
            str(item.server.pid),
            str(item.server.port),
            item.state or "n/a",
            _local_time(item.server.started_at),
            format_uptime(item.uptime_seconds),
        ]
        for item in listing.servers
    ]
    rows += [
        [
            "(external)",
            item.model or "n/a",
            str(item.pid),
            "n/a" if item.port is None else str(item.port),
            "external",
            _local_time(item.started_at),
            "n/a",
        ]
        for item in listing.external
    ]
    print_table(["Name", "Model", "PID", "Port", "Status", "Started", "Uptime"], rows)


def logs(
    name: Annotated[str, typer.Argument(help="Server name (the name of its profile).")],
    lines: Annotated[
        int, typer.Option("--lines", "-n", min=0, help="Number of lines.")
    ] = DEFAULT_TAIL_LINES,
    follow: Annotated[
        bool, typer.Option("--follow", "-f", help="Keep printing new text until Ctrl+C.")
    ] = False,
) -> None:
    """Print the last lines of the log of a server. Works after the server ended."""
    paths = load_paths()
    if not follow:
        for line in tail_log(paths, name, lines):
            echo(line)
        return

    def write(text: str) -> None:
        typer.echo(text, nl=False)

    try:
        follow_log(paths, name, on_text=write, stop=threading.Event(), lines=lines)
    except KeyboardInterrupt:
        # Ctrl+C is the normal end of a follow.
        return


def register(app: typer.Typer) -> None:
    """Add the commands of this feature: `run`, `stop`, `ps`, `logs`.

    Args:
        app: The root application of `cli.py`.
    """
    app.command("run")(run)
    app.command("stop")(stop)
    app.command("ps")(ps)
    app.command("logs")(logs)
