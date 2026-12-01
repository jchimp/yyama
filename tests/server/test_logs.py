from pathlib import Path

import pytest

from tests.server.fakes import write_log
from yyama.core.errors import YyamaError
from yyama.core.paths import Paths
from yyama.server.logs import follow_log, read_last_lines, rotate_log, tail_log


def test_rotate_does_nothing_without_a_log(tmp_path: Path) -> None:
    assert rotate_log(tmp_path / "a.log", tmp_path / "a.log.1") is None
    assert not (tmp_path / "a.log.1").exists()


def test_rotate_keeps_a_log_that_is_not_larger_than_the_limit(tmp_path: Path) -> None:
    write_log(tmp_path / "a.log", "x" * 10)
    assert rotate_log(tmp_path / "a.log", tmp_path / "a.log.1", max_bytes=10) is None
    assert (tmp_path / "a.log").exists()


def test_rotate_replaces_an_older_old_log(tmp_path: Path) -> None:
    write_log(tmp_path / "a.log", "new" * 10)
    write_log(tmp_path / "a.log.1", "old")
    assert rotate_log(tmp_path / "a.log", tmp_path / "a.log.1", max_bytes=10) is None
    assert not (tmp_path / "a.log").exists()
    assert (tmp_path / "a.log.1").read_text() == "new" * 10


def test_rotate_warns_and_keeps_the_log_when_the_rename_fails(tmp_path: Path) -> None:
    write_log(tmp_path / "a.log", "x" * 20)

    def refuse(source: Path, target: Path) -> None:
        raise PermissionError("in use")

    warning = rotate_log(tmp_path / "a.log", tmp_path / "a.log.1", max_bytes=10, rename=refuse)
    assert warning is not None
    assert "could not be renamed" in warning
    assert (tmp_path / "a.log").exists()


@pytest.mark.parametrize("end", ["", "\n", "\r\n"])
def test_last_lines_with_and_without_a_line_end(tmp_path: Path, end: str) -> None:
    write_log(tmp_path / "a.log", end.join(["one", "two", "three"]) + end if end else "a\nb\nc")
    lines = read_last_lines(tmp_path / "a.log", 2)
    assert lines == (["b", "c"] if not end else ["two", "three"])


def test_last_lines_of_a_file_larger_than_one_block(tmp_path: Path) -> None:
    write_log(tmp_path / "a.log", "".join(f"line {n:06}\n" for n in range(20_000)))
    assert read_last_lines(tmp_path / "a.log", 3) == ["line 019997", "line 019998", "line 019999"]
    assert len(read_last_lines(tmp_path / "a.log", 15_000)) == 15_000
    assert read_last_lines(tmp_path / "a.log", 0) == []


def test_tail_works_after_the_server_ended(paths: Paths) -> None:
    write_log(paths.log_file("smol"), "a\nb\n")
    assert tail_log(paths, "smol", 50) == ["a", "b"]


def test_tail_fails_without_a_log_and_for_a_path(paths: Paths) -> None:
    with pytest.raises(YyamaError, match="There is no log for 'smol'"):
        tail_log(paths, "smol")
    with pytest.raises(YyamaError, match="not a valid server name"):
        tail_log(paths, "../config")


class _Steps:
    """A stop signal that runs one step of the test at each wait, then ends the follow."""

    def __init__(self, *steps: object) -> None:
        self.steps = list(steps)
        self.waits: list[float | None] = []

    def is_set(self) -> bool:
        return not self.steps

    def wait(self, timeout: float | None = None) -> bool:
        self.waits.append(timeout)
        if not self.steps:
            return True
        step = self.steps.pop(0)
        if callable(step):
            step()
        return False


def test_follow_gives_the_last_lines_then_new_text(paths: Paths) -> None:
    log = paths.log_file("smol")
    write_log(log, "old 1\nold 2\n")
    texts: list[str] = []

    def append(text: bytes) -> object:
        def step() -> None:
            with log.open("ab") as handle:
                handle.write(text)

        return step

    def rotate() -> None:
        log.replace(paths.old_log_file("smol"))
        write_log(log, "fresh\n")

    stop = _Steps(
        append(b"new \xc3"),  # a character cut in the middle
        append(b"\xa9\n"),
        None,
        rotate,
    )
    follow_log(paths, "smol", on_text=texts.append, stop=stop, lines=1, poll_seconds=0.25)
    assert texts == ["old 2\n", "new ", "é\n", "fresh\n"]
    assert set(stop.waits) == {0.25}


def test_follow_fails_without_a_log(paths: Paths) -> None:
    with pytest.raises(YyamaError, match="There is no log"):
        follow_log(paths, "smol", on_text=print, stop=_Steps())
