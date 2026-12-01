"""The outside world of the process manager, as one parameter.

Every plain function of the server feature takes `deps: ServerDeps | None`; None is the real
system. A test gives fakes, so that it starts no process and uses no network.
"""

import os
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from yyama.core.clock import SYSTEM_CLOCK, Clock
from yyama.server.liveness import default_processes
from yyama.server.network import PortCheckFn, is_port_free, open_health_client
from yyama.server.processes import ProcessTable
from yyama.server.spawn import SpawnServerFn, spawn_detached

if TYPE_CHECKING:
    # For the type only: `network.py` imports `httpx` when a client is made.
    import httpx


def _environment() -> dict[str, str]:
    return dict(os.environ)


@dataclass(frozen=True)
class ServerDeps:
    """The operating system, the network and the clock.

    Attributes:
        processes: The process table: inspect, find, stop and kill.
        spawn: Starts `llama-server` detached.
        port_free: Checks that a port can be used.
        open_client: Makes the HTTP client of the health check. The caller closes it.
        clock: Time, waits and timestamps.
        env: The environment that the server inherits.
        platform: `sys.platform`.
    """

    processes: ProcessTable = field(default_factory=default_processes)
    spawn: SpawnServerFn = spawn_detached
    port_free: PortCheckFn = is_port_free
    open_client: "Callable[[], httpx.Client]" = open_health_client
    clock: Clock = SYSTEM_CLOCK
    env: Mapping[str, str] = field(default_factory=_environment)
    platform: str = sys.platform
