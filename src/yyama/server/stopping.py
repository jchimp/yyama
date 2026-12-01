"""End one process: ask first, kill after a time limit (PRD 6.4)."""

from dataclasses import dataclass

from yyama.server.deps import ServerDeps
from yyama.server.processes import ProcessInfo

STOP_GRACE_SECONDS = 10.0
"""Time for the process to end after the request, before it is killed. llama-server ends
in well under a second when no request is in work."""

KILL_WAIT_SECONDS = 10.0
"""Time for the process to be gone after the kill."""

STOP_POLL_SECONDS = 0.1


@dataclass(frozen=True)
class EndResult:
    """The result of `end_process`.

    Attributes:
        gone: True when the process ended.
        forced: True when it was killed (it did not end on request, or no request was sent).
        requested: True when a request to end was sent.
    """

    gone: bool
    forced: bool
    requested: bool


def _is_gone(deps: ServerDeps, original: ProcessInfo) -> bool:
    now = deps.processes.inspect(original.pid)
    # Another start time: the process ended and the system gave its PID to a new one.
    return now is None or (
        original.started_at is not None
        and now.started_at is not None
        and now.started_at != original.started_at
    )


def _wait_gone(deps: ServerDeps, original: ProcessInfo, seconds: float, poll: float) -> bool:
    deadline = deps.clock.monotonic() + seconds
    while True:
        if _is_gone(deps, original):
            return True
        if deps.clock.monotonic() >= deadline:
            return False
        deps.clock.sleep(poll)


def end_process(
    deps: ServerDeps,
    original: ProcessInfo,
    *,
    request: bool,
    grace_seconds: float = STOP_GRACE_SECONDS,
    kill_wait_seconds: float = KILL_WAIT_SECONDS,
    poll_seconds: float = STOP_POLL_SECONDS,
) -> EndResult:
    """Ask a process to end, wait, and kill it when it does not end in time.

    The caller has checked that the PID is the process to stop (`original`).

    Args:
        deps: The outside world.
        original: The process, as inspected just before.
        request: False to kill at once, with no request. See `processes.request_stop` for
            the processes that a request can be sent to.
        grace_seconds: Time after the request.
        kill_wait_seconds: Time after the kill.
        poll_seconds: Time between two checks.
    """
    gone = False
    requested = False
    if request:
        requested = deps.processes.request_stop(original.pid)
        if requested:
            gone = _wait_gone(deps, original, grace_seconds, poll_seconds)
    forced = not gone
    if not gone:
        deps.processes.kill(original.pid)
        gone = _wait_gone(deps, original, kill_wait_seconds, poll_seconds)
    return EndResult(gone=gone, forced=forced, requested=requested)
