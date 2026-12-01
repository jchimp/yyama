"""Fixtures of the server tests."""

import pytest

from tests.server.fakes import FakeProcesses, FakeSystem, make_system
from tests.support import FakeClock
from yyama.server import processes


@pytest.fixture(autouse=True)
def no_real_processes(monkeypatch: pytest.MonkeyPatch) -> processes.ProcessTable:
    """Replace the real process table: a unit test must not depend on the processes of the
    machine. A test that needs processes gives `system.deps()`."""
    fake = FakeProcesses()
    monkeypatch.setattr(processes, "SYSTEM_PROCESSES", fake)
    return fake


@pytest.fixture
def system(fake_clock: FakeClock) -> FakeSystem:
    """The fake operating system, network and clock."""
    return make_system(fake_clock)
