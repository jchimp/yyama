import pytest

from tests.support import FakeChild, FakeSpawn
from yyama.core.errors import YyamaError
from yyama.core.process import (
    DEFAULT_COMMAND_TIMEOUT,
    CommandResult,
    CommandTimeoutError,
    run_command,
)


def test_returns_the_exit_code_and_the_output(fake_spawn: FakeSpawn) -> None:
    fake_spawn.child = FakeChild(stdout="out", stderr="err", code=3)
    result = run_command(["tool", "-a", "b c"], spawn=fake_spawn)
    assert result == CommandResult(code=3, stdout="out", stderr="err")
    assert fake_spawn.calls == [["tool", "-a", "b c"]]
    assert not fake_spawn.child.killed


def test_uses_the_default_time_limit(fake_spawn: FakeSpawn) -> None:
    run_command(["tool"], spawn=fake_spawn)
    assert fake_spawn.child.timeouts == [DEFAULT_COMMAND_TIMEOUT]


def test_kills_a_program_that_does_not_end_in_time(fake_spawn: FakeSpawn) -> None:
    fake_spawn.child = FakeChild(hang=True)
    with pytest.raises(CommandTimeoutError) as caught:
        run_command(["nvidia-smi"], timeout=5, spawn=fake_spawn)
    assert fake_spawn.child.killed
    assert caught.value.message == "nvidia-smi did not end in 5 seconds and was stopped."
    assert caught.value.timeout == 5
    assert caught.value.command == "nvidia-smi"
    # The killed process is collected, with a limit of its own.
    assert len(fake_spawn.child.timeouts) == 2


def test_a_timeout_is_an_error_for_the_user() -> None:
    assert issubclass(CommandTimeoutError, YyamaError)


def test_passes_on_the_error_of_a_program_that_cannot_start(fake_spawn: FakeSpawn) -> None:
    fake_spawn.error = FileNotFoundError("no such program")
    with pytest.raises(FileNotFoundError):
        run_command(["missing"], spawn=fake_spawn)


def test_refuses_an_empty_command(fake_spawn: FakeSpawn) -> None:
    with pytest.raises(ValueError, match="needs a program"):
        run_command([], spawn=fake_spawn)
    assert fake_spawn.calls == []
