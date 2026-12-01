"""Fake services for TUI tests: one fake per services module, and `FakeServices` to hold them.

A screen author adds to the fake of their own module only. Fake data is for tests only.
"""

from dataclasses import dataclass, field

from tests.tui.fakes.files import FakeFiles
from tests.tui.fakes.hardware import FakeHardware
from tests.tui.fakes.hub import FakeHub
from tests.tui.fakes.installs import FakeInstalls
from tests.tui.fakes.profiles import FakeProfiles
from tests.tui.fakes.servers import FakeServers
from tests.tui.fakes.settings import FakeSettings
from yyama.tui.services import Services


@dataclass
class FakeServices:
    """One fake per service. Change their fields before the app starts, or during a test."""

    installs: FakeInstalls = field(default_factory=FakeInstalls)
    files: FakeFiles = field(default_factory=FakeFiles)
    profiles: FakeProfiles = field(default_factory=FakeProfiles)
    hub: FakeHub = field(default_factory=FakeHub)
    hardware: FakeHardware = field(default_factory=FakeHardware)
    servers: FakeServers = field(default_factory=FakeServers)
    settings: FakeSettings = field(default_factory=FakeSettings)

    def services(self) -> Services:
        """Return the `Services` object for the app, made of these fakes."""
        return Services(
            installs=self.installs,
            files=self.files,
            profiles=self.profiles,
            hub=self.hub,
            hardware=self.hardware,
            servers=self.servers,
            settings=self.settings,
        )

    def release_all(self) -> None:
        """Let every blocked fake call end, so that no thread outlives the test."""
        self.hub.release.set()
        self.installs.release.set()
