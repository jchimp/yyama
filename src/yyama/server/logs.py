"""Server log files: rotation at start, the last lines, and a follow (PRD 4.5).

A log is read from the file, not from the process, so it works after the server ended and
from a later command or the TUI.
"""

import codecs
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from yyama.core.errors import YyamaError
from yyama.core.paths import Paths

LOG_ROTATE_BYTES = 10 * 1024 * 1024
"""A log larger than this becomes `<name>.log.1` at the next start. llama-server writes lines
for every request, so without a limit the log of a server that runs often grows without
end."""

DEFAULT_TAIL_LINES = 50
FOLLOW_POLL_SECONDS = 0.3

_READ_BLOCK = 64 * 1024


def rotate_log(
    log_file: Path,
    old_file: Path,
    *,
    max_bytes: int = LOG_ROTATE_BYTES,
    rename: Callable[[Path, Path], object] = Path.replace,
) -> str | None:
    """Rename a log that is larger than `max_bytes` to `old_file`, which replaces it.

    Call it only when no server writes to the log.

    Args:
        log_file: The log, `<name>.log`.
        old_file: The previous log, `<name>.log.1`.
        max_bytes: The size limit.
        rename: Renames a file over another. Tests give a fake.

    Returns:
        A warning for the user when the rename failed, else None. A failure does not raise:
        the server can still start and write to the end of the old log. On Windows a rename
        fails while another program (an editor, a virus scanner) has the file open.
    """
    try:
        size = log_file.stat().st_size
    except FileNotFoundError:
        return None
    if size <= max_bytes:
        return None
    try:
        rename(log_file, old_file)
    except OSError as error:
        return (
            f"the log {log_file} is larger than {max_bytes // (1024 * 1024)} MiB, but it could "
            f"not be renamed to {old_file}: {error}. The server writes to the end of the old "
            "log. Close the program that has it open."
        )
    return None


def _split(data: bytes) -> list[str]:
    lines = data.decode("utf-8", errors="replace").splitlines()
    return lines


def read_last_lines(file: Path, count: int) -> list[str]:
    """Read the last lines of a text file without reading the whole file.

    A server log can be very large, so the file is read from its end in growing blocks.

    Args:
        file: The file.
        count: The number of lines. 0 gives an empty list.

    Raises:
        OSError: The file cannot be read (FileNotFoundError when it does not exist).
    """
    if count <= 0:
        return []
    with file.open("rb") as handle:
        size = handle.seek(0, 2)
        length = min(size, _READ_BLOCK)
        while True:
            handle.seek(size - length)
            lines = _split(handle.read(length))
            # One line more than asked for: the first line of a block can be cut in the middle.
            if len(lines) > count or length == size:
                return lines[-count:]
            length = min(size, length * 4)


def _log_file(paths: Paths, name: str) -> Path:
    # Paths.log_file() checks the name rule, so `logs ../config` cannot read another file.
    return paths.log_file(name)


def _no_log(name: str, file: Path) -> YyamaError:
    return YyamaError(
        f"There is no log for '{name}' (no file {file}).",
        "A log is made at the first `yyama run` of a profile.",
    )


def tail_log(paths: Paths, name: str, lines: int = DEFAULT_TAIL_LINES) -> list[str]:
    """Return the last lines of the log of a server. Works after the server ended.

    Args:
        paths: The locations.
        name: The server name (the profile name).
        lines: The number of lines.

    Raises:
        YyamaError: The name is not valid, or there is no log of that name.
    """
    file = _log_file(paths, name)
    try:
        return read_last_lines(file, lines)
    except FileNotFoundError as error:
        raise _no_log(name, file) from error


class StopSignal(Protocol):
    """Tells a follow to end. `threading.Event` has this form."""

    def is_set(self) -> bool:
        """True when the follow must end."""
        ...

    def wait(self, timeout: float | None = None) -> bool:
        """Wait up to `timeout` seconds for the signal; return True when it is set."""
        ...


def follow_log(
    paths: Paths,
    name: str,
    *,
    on_text: Callable[[str], None],
    stop: StopSignal,
    lines: int = DEFAULT_TAIL_LINES,
    poll_seconds: float = FOLLOW_POLL_SECONDS,
) -> None:
    """Give the last lines of a log, then all new text, until `stop` is set.

    The file is polled: file change events are not reliable for a file that another process
    appends to, and they differ between Windows and Linux. Safe to run in a worker thread;
    the caller sets `stop` (a `threading.Event`) from another thread to end it.

    Args:
        paths: The locations.
        name: The server name (the profile name).
        on_text: Gets each piece of text, with its line ends. Called in this thread.
        stop: Ends the follow when set.
        lines: The number of old lines given first.
        poll_seconds: Seconds between two checks of the file.

    Raises:
        YyamaError: The name is not valid, or there is no log of that name.
    """
    file = _log_file(paths, name)
    try:
        # The size first: text that is written between the two reads is given twice at
        # worst, never lost.
        position = file.stat().st_size
        last = read_last_lines(file, lines)
    except FileNotFoundError as error:
        raise _no_log(name, file) from error
    if last:
        on_text("\n".join(last) + "\n")
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    while not stop.wait(poll_seconds):
        try:
            size = file.stat().st_size
        except FileNotFoundError:
            # Between the rename of a rotation and the new file.
            continue
        if size < position:
            # A new, shorter file (a rotation at a new start): read it from its first byte.
            position = 0
            decoder.reset()
        if size == position:
            continue
        with file.open("rb") as handle:
            handle.seek(position)
            data = handle.read(size - position)
        position += len(data)
        text = decoder.decode(data)
        if text:
            on_text(text)
