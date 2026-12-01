"""Every outside-world function of the TUI, in one object: `Services`.

A screen gets all data and all actions from `Services` and imports no feature module. So a
test renders a screen with fakes (`tests/tui/fakes/`): no disk, no network, no process.

There is one module per feature, each with a `Protocol` and the real adapter. A screen author
who needs one more function changes only the module of their feature: the protocol, the real
adapter, and the fake.
"""

from dataclasses import dataclass

from yyama.core.paths import Paths, load_paths
from yyama.tui.services.files import FilesService, RealFiles
from yyama.tui.services.hardware import HardwareService, RealHardware
from yyama.tui.services.hub import HubService, RealHub
from yyama.tui.services.installs import InstallsService, RealInstalls
from yyama.tui.services.profiles import ProfilesService, RealProfiles
from yyama.tui.services.servers import RealServers, ServersService
from yyama.tui.services.settings import RealSettings, SettingsService


@dataclass(frozen=True)
class Services:
    """The outside world of the TUI, one service per feature.

    All functions block (disk, network, child processes). Call them from a worker
    (`yyama.tui.workers.run_blocking`), never from an event handler.
    """

    installs: InstallsService
    files: FilesService
    profiles: ProfilesService
    hub: HubService
    hardware: HardwareService
    servers: ServersService
    settings: SettingsService


def build_services(paths: Paths) -> Services:
    """Make the real services.

    Args:
        paths: The locations at start. Only the data folder is kept: the adapters read the
            folder settings again for each operation, so a change on the Settings tab applies
            at once.
    """
    home = paths.home

    def current_paths() -> Paths:
        return load_paths(home)

    hardware = RealHardware()
    return Services(
        installs=RealInstalls(current_paths),
        files=RealFiles(current_paths),
        profiles=RealProfiles(current_paths),
        hub=RealHub(current_paths),
        hardware=hardware,
        # One hardware reader for both: it keeps the CPU meter between two samples.
        servers=RealServers(current_paths, hardware=hardware.sample),
        settings=RealSettings(home),
    )
