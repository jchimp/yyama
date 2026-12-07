"""Long work that lives longer than a screen: model pulls, llama.cpp installs, folder moves.

The app owns one `TransferManager`. A screen starts a transfer with a `TransferJob`; the job
runs in a worker thread, so the interface never blocks. The state is here and not in the
screen, so a download goes on, and stays visible in the transfer bar, when the user changes
tabs.

Threads: the job reports progress from its thread into a locked record. A timer on the
interface thread publishes the state four times per second (`changed`), so hundreds of network
chunks per second do not redraw the screen hundreds of times. The end of a transfer is
published at once (`finished`).

One transfer of each kind runs at a time, as in the reference application. A move of the
files to a new folder runs alone: a download has its target path from its start, so it must
not run while the folder changes.
"""

import asyncio
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Literal

from textual.app import App
from textual.signal import Signal

from yyama.core.errors import YyamaError
from yyama.files.display import format_size
from yyama.tui.widgets.notice import show_error, show_info

type TransferKind = Literal["pull", "install", "move"]
TRANSFER_KINDS: tuple[TransferKind, ...] = ("pull", "install", "move")

type OutcomeStatus = Literal["done", "failed", "cancelled"]

POLL_SECONDS = 0.25
"""Time between two publications of the progress."""

SPEED_WINDOW_SECONDS = 5.0
"""The speed is the mean over this time, so one slow second does not move the ETA."""

_MIN_SPEED_SPAN = 0.5

_VERBS: dict[TransferKind, str] = {"pull": "Pull", "install": "Install", "move": "Move"}


@dataclass(frozen=True)
class TransferProgress:
    """Progress of a transfer, as the job reports it.

    Attributes:
        done_bytes: Bytes on the disk for the whole transfer, resumed bytes included.
        total_bytes: Bytes of the whole transfer. 0 when not known yet.
        file: The file that downloads now, or None.
        file_index: 1 for the first file.
        file_count: Number of files of the transfer.
    """

    done_bytes: int
    total_bytes: int
    file: str | None = None
    file_index: int = 1
    file_count: int = 1

    @property
    def fraction(self) -> float | None:
        """Part that is done, from 0 to 1, or None when the total is not known."""
        if self.total_bytes <= 0:
            return None
        return min(1.0, max(0.0, self.done_bytes / self.total_bytes))


class TransferCancelledError(YyamaError):
    """Raised inside a job to stop it after a cancel, when the feature has no own exception."""

    def __init__(self) -> None:
        super().__init__("The transfer was cancelled.")


class TransferContext:
    """What a job gets in its thread: the cancel flag and the report functions."""

    def __init__(
        self,
        cancel: threading.Event,
        on_progress: Callable[[TransferProgress], None],
        on_phase: Callable[[str], None],
    ) -> None:
        """Make a context. The manager makes it; a test can make one with its own functions.

        Args:
            cancel: Set when the user cancels or the app quits.
            on_progress: Receives each progress report.
            on_phase: Receives the text of a step that is not a download.
        """
        self.cancel = cancel
        self._on_progress = on_progress
        self._on_phase = on_phase

    def report(self, progress: TransferProgress) -> None:
        """Report progress. Safe to call from the job thread many times per second.

        Args:
            progress: The progress now.
        """
        self._on_progress(progress)

    def phase(self, text: str) -> None:
        """Report a step that is not a download, for example "Extracting the archive".

        Args:
            text: One short line.
        """
        self._on_phase(text)

    def check_cancel(self) -> None:
        """Raise `TransferCancelledError` when the transfer was cancelled.

        Raises:
            TransferCancelledError: The cancel flag is set.
        """
        if self.cancel.is_set():
            raise TransferCancelledError


@dataclass(frozen=True)
class TransferJob[R]:
    """One request for a transfer. The texts are here, so the manager knows no feature.

    Attributes:
        kind: `pull`, `install` or `move`.
        label: Short name for the transfer bar, for example the alias of the model.
        title: What runs, as the start of a sentence: "Pull of 'smol'".
        run: The work. It runs in a worker thread, reports through the context, and stops
            soon after `context.cancel` is set (by raising).
        describe_success: Makes the message for a transfer that ended well.
        cancel_note: What a cancel leaves behind, in full sentences.
    """

    kind: TransferKind
    label: str
    title: str
    run: Callable[[TransferContext], R]
    describe_success: Callable[[R], str]
    cancel_note: str


@dataclass(frozen=True)
class ActiveTransfer:
    """The state of a transfer that runs.

    Attributes:
        kind: `pull` or `install`.
        label: Short name for the transfer bar.
        title: What runs.
        started_at: Monotonic seconds at the start.
        cancelling: True from the cancel request until the work has ended.
        progress: None until the first report.
        phase: The step that runs when it is not a download, or None.
        bytes_per_second: Mean speed over the last seconds, or None when not known yet.
        eta_seconds: Seconds until the transfer is complete at this speed, or None.
    """

    kind: TransferKind
    label: str
    title: str
    started_at: float
    cancelling: bool = False
    progress: TransferProgress | None = None
    phase: str | None = None
    bytes_per_second: float | None = None
    eta_seconds: float | None = None


@dataclass(frozen=True)
class TransferOutcome:
    """How a transfer ended.

    Attributes:
        kind: `pull` or `install`.
        status: `done`, `failed` or `cancelled`.
        title: The title of the job.
        message: The success message, the error message, or the cancel note.
        hint: The hint of the error, or None.
    """

    kind: TransferKind
    status: OutcomeStatus
    title: str
    message: str
    hint: str | None = None


class _Run:
    """The mutable state of one transfer. The job thread and the interface thread share it."""

    def __init__(self, active: ActiveTransfer, clock: Callable[[], float]) -> None:
        self.cancel = threading.Event()
        self._lock = threading.Lock()
        self._active = active
        self._clock = clock
        self._samples: deque[tuple[float, int]] = deque()
        self._dirty = False

    @property
    def active(self) -> ActiveTransfer:
        with self._lock:
            return self._active

    def take_dirty(self) -> bool:
        with self._lock:
            dirty = self._dirty
            self._dirty = False
            return dirty

    def report(self, progress: TransferProgress) -> None:
        now = self._clock()
        with self._lock:
            if self._samples and progress.done_bytes < self._samples[-1][1]:
                # A job that starts its count again (a new file) must not give a negative speed.
                self._samples.clear()
            self._samples.append((now, progress.done_bytes))
            while len(self._samples) > 2 and now - self._samples[0][0] > SPEED_WINDOW_SECONDS:
                self._samples.popleft()
            speed = _speed(self._samples)
            left = progress.total_bytes - progress.done_bytes
            eta = None if speed is None or speed <= 0 or left < 0 else left / speed
            self._active = replace(
                self._active, progress=progress, phase=None, bytes_per_second=speed, eta_seconds=eta
            )
            self._dirty = True

    def set_phase(self, text: str) -> None:
        with self._lock:
            self._active = replace(self._active, phase=text)
            self._dirty = True

    def mark_cancelling(self) -> None:
        self.cancel.set()
        with self._lock:
            self._active = replace(self._active, cancelling=True)
            self._dirty = True


def _speed(samples: deque[tuple[float, int]]) -> float | None:
    if len(samples) < 2:
        return None
    (first_time, first_bytes), (last_time, last_bytes) = samples[0], samples[-1]
    span = last_time - first_time
    if span < _MIN_SPEED_SPAN:
        return None
    return max(0.0, (last_bytes - first_bytes) / span)


class TransferManager:
    """Runs the pulls, installs and folder moves of the app, one of each kind at a time.

    Subscribe to `changed` to redraw progress, and to `finished` to read a list again after a
    transfer. Both are published on the interface thread.
    """

    def __init__(self, owner: App[None], *, clock: Callable[[], float] = time.monotonic) -> None:
        """Make the manager of an app. Call `attach()` when the app is mounted.

        Args:
            owner: The app. Workers, timers and notifications belong to it.
            clock: Monotonic seconds, for the speed. A test can give its own.
        """
        self._owner = owner
        self._clock = clock
        self._runs: dict[TransferKind, _Run] = {}
        self.changed: Signal[None] = Signal(owner, "transfers-changed")
        """Published when a transfer starts, makes progress, or ends."""
        self.finished: Signal[TransferOutcome] = Signal(owner, "transfer-finished")
        """Published once when a transfer ends, after `changed`."""

    def attach(self) -> None:
        """Start the timer that publishes the progress. The app calls it once, when mounted."""
        self._owner.set_interval(POLL_SECONDS, self.poll, name="transfer-progress")

    def start[R](self, job: TransferJob[R]) -> None:
        """Start a job in a worker thread.

        Args:
            job: The job.

        Raises:
            YyamaError: A transfer of the same kind runs now, a move runs, or the job is a
                move and another transfer runs.
        """
        moving = self._runs.get("move")
        if moving is not None and job.kind != "move":
            raise YyamaError(
                f"{moving.active.title} runs now, so no download can start.",
                "Wait until it has ended, or cancel it with Ctrl+X.",
            )
        if job.kind == "move" and self._runs and moving is None:
            raise YyamaError(
                "A download runs, so the files cannot move now.",
                "Wait until it has ended, or cancel it with Ctrl+X.",
            )
        current = self._runs.get(job.kind)
        if current is not None:
            raise YyamaError(
                f"One {job.kind} at a time: {current.active.title} runs now.",
                "Wait until it has ended, or cancel it.",
            )
        run = _Run(ActiveTransfer(job.kind, job.label, job.title, self._clock()), self._clock)
        self._runs[job.kind] = run

        def work(context: TransferContext) -> str:
            return job.describe_success(job.run(context))

        self._owner.run_worker(
            self._run(job.kind, run, job.title, job.cancel_note, work),
            name=f"transfer-{job.kind}",
            group="transfers",
        )
        self.changed.publish(None)

    async def _run(
        self,
        kind: TransferKind,
        run: _Run,
        title: str,
        cancel_note: str,
        work: Callable[[TransferContext], str],
    ) -> None:
        context = TransferContext(run.cancel, run.report, run.set_phase)
        try:
            message = await asyncio.to_thread(work, context)
            outcome = TransferOutcome(kind, "done", title, message)
        except asyncio.CancelledError:
            # The app quits. The thread cannot be killed, so it is told to stop.
            run.cancel.set()
            raise
        except Exception as error:
            if run.cancel.is_set():
                # Also for an error that is not the cancel exception: a cancel can break the
                # download in any place, and the user asked for the stop.
                outcome = TransferOutcome(kind, "cancelled", title, cancel_note)
            elif isinstance(error, YyamaError):
                outcome = TransferOutcome(kind, "failed", title, error.message, error.hint)
            else:
                # A bug in a feature: shown to the user and logged with its traceback, not hidden.
                self._owner.log.error(f"{title} failed", error)
                outcome = TransferOutcome(kind, "failed", title, f"{type(error).__name__}: {error}")
        self._finish(kind, outcome)

    def _finish(self, kind: TransferKind, outcome: TransferOutcome) -> None:
        self._runs.pop(kind, None)
        self.changed.publish(None)
        self.finished.publish(outcome)
        if outcome.status == "done":
            show_info(self._owner, outcome.message)
        elif outcome.status == "cancelled":
            show_info(self._owner, f"{outcome.title} was cancelled. {outcome.message}")
        else:
            show_error(
                self._owner,
                YyamaError(f"{outcome.title} failed: {outcome.message}", outcome.hint),
            )

    def poll(self) -> None:
        """Publish `changed` when a transfer reported since the last call (interface thread)."""
        dirty = [run.take_dirty() for run in list(self._runs.values())]
        if any(dirty):
            self.changed.publish(None)

    def cancel(self, kind: TransferKind) -> bool:
        """Ask the transfer of a kind to stop.

        Args:
            kind: `pull` or `install`.

        Returns:
            False when no transfer of this kind runs.
        """
        run = self._runs.get(kind)
        if run is None:
            return False
        run.mark_cancelling()
        self.changed.publish(None)
        return True

    def active(self, kind: TransferKind) -> ActiveTransfer | None:
        """Return the transfer of a kind that runs now, or None."""
        run = self._runs.get(kind)
        return None if run is None else run.active

    def all_active(self) -> list[ActiveTransfer]:
        """Return the transfers that run now, pulls first."""
        return [run.active for kind in TRANSFER_KINDS if (run := self._runs.get(kind)) is not None]

    @property
    def busy(self) -> bool:
        """True while any transfer runs. A change of the folders must wait for this."""
        return bool(self._runs)

    def shutdown(self) -> None:
        """Ask every transfer to stop. The app calls it when it quits.

        A pull keeps its partial file, so the next pull continues it. An install removes its
        work folder.
        """
        for run in self._runs.values():
            run.cancel.set()


def format_eta(seconds: float) -> str:
    """Format a time span as `m:ss`, or `h:mm:ss` from one hour.

    Args:
        seconds: The time span, 0 or more.
    """
    whole = max(0, round(seconds))
    hours, rest = divmod(whole, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02}:{secs:02}" if hours else f"{minutes}:{secs:02}"


def describe_transfer(active: ActiveTransfer) -> str:
    """Return the state of a transfer in a few words: `Pull smol 2/3 45% 12.3 MiB/s ETA 0:12`.

    Args:
        active: The transfer.
    """
    head = f"{_VERBS[active.kind]} {active.label}"
    if active.cancelling:
        return f"{head}: cancelling"
    if active.phase is not None:
        return f"{head}: {active.phase}"
    progress = active.progress
    if progress is None:
        return f"{head}: starting"
    parts = [head]
    if progress.file_count > 1:
        parts.append(f"file {progress.file_index}/{progress.file_count}")
    fraction = progress.fraction
    if fraction is not None:
        parts.append(f"{int(fraction * 100)}%")
        parts.append(f"{format_size(progress.done_bytes)} / {format_size(progress.total_bytes)}")
    if active.bytes_per_second is not None:
        parts.append(f"{format_size(int(active.bytes_per_second))}/s")
    if active.eta_seconds is not None:
        parts.append(f"ETA {format_eta(active.eta_seconds)}")
    return "  ".join(parts)
