"""Fixtures of these tests."""

import pytest

from tests.server.fakes import FakeProcesses
from yyama.server import processes


@pytest.fixture(autouse=True)
def recorded_servers_run(monkeypatch: pytest.MonkeyPatch) -> None:
    """Count every PID in `state.json` as a running server.

    The features check that a recorded server still runs (`yyama.server.liveness`). The
    records of these tests have made-up PIDs, so the real process table must not answer.
    """
    monkeypatch.setattr(processes, "SYSTEM_PROCESSES", FakeProcesses(unknown_pids_alive=True))
