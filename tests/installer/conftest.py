"""Fixtures of the installer tests."""

from collections.abc import Iterator

import httpx
import pytest

from tests.installer.helpers import FakeGitHub
from tests.installer.real_asset_names import NVIDIA_SMI_NEW
from tests.server.fakes import FakeProcesses
from tests.support import FakeChild, FakeSpawn
from yyama.core.http import create_client
from yyama.server import processes


@pytest.fixture
def github() -> FakeGitHub:
    """The fake GitHub. Change `files` or `overrides` before the client is used."""
    return FakeGitHub()


@pytest.fixture
def client(github: FakeGitHub) -> Iterator[httpx.Client]:
    """An HTTP client that talks to the fake GitHub only."""
    with create_client(transport=github.transport()) as made:
        yield made


@pytest.fixture
def no_nvidia() -> FakeSpawn:
    """A spawn function for a machine where `nvidia-smi` is not installed."""
    return FakeSpawn(error=FileNotFoundError("nvidia-smi"))


@pytest.fixture
def nvidia_13_3() -> FakeSpawn:
    """A spawn function for a machine with a driver that supports CUDA 13.3."""
    return FakeSpawn(child=FakeChild(stdout=NVIDIA_SMI_NEW))


@pytest.fixture(autouse=True)
def recorded_servers_run(monkeypatch: pytest.MonkeyPatch) -> None:
    """Count every PID in `state.json` as a running server.

    `remove_install` checks that a recorded server still runs (`yyama.server.liveness`). The
    records of these tests have made-up PIDs, so the real process table must not answer.
    """
    monkeypatch.setattr(processes, "SYSTEM_PROCESSES", FakeProcesses(unknown_pids_alive=True))
