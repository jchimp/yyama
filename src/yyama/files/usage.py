"""Who uses a GGUF file: the profiles and the running servers that name its alias."""

from dataclasses import dataclass
from typing import Literal

from yyama.core.errors import YyamaError
from yyama.core.paths import Paths
from yyama.core.store import list_profile_names, open_stores, read_profile

type UserKind = Literal["profile", "server"]
type UserRole = Literal["model", "mmproj", "draft_model"]


@dataclass(frozen=True)
class FileUser:
    """One profile or one running server that names an alias."""

    kind: UserKind
    name: str
    """Profile name, or the name of the server (the profile that it was started from)."""
    role: UserRole
    """The field that names the alias: `model`, `mmproj` or `draft_model`."""
    pid: int | None = None
    """Process ID of a running server. None for a profile."""

    def describe(self) -> str:
        """Return the user as text, for a message: `profile 'fast' (model)`."""
        pid = "" if self.pid is None else f", PID {self.pid}"
        return f"{self.kind} '{self.name}' ({self.role}{pid})"


@dataclass(frozen=True)
class FileUsage:
    """The result of `find_users`."""

    users: tuple[FileUser, ...]
    unreadable_profiles: tuple[str, ...]
    """Profiles whose file is not valid. They could not be checked, so a file that they use
    is not in `users`."""

    @property
    def in_use(self) -> bool:
        """True when at least one profile or server names the alias."""
        return len(self.users) > 0


def _roles(
    model: str, mmproj: str | None, draft_model: str | None
) -> list[tuple[UserRole, str | None]]:
    return [("model", model), ("mmproj", mmproj), ("draft_model", draft_model)]


def find_users(paths: Paths, alias: str) -> FileUsage:
    """Find the profiles and the running servers that name an alias.

    A profile names a file in `model`, `mmproj` and `draft_model`. A server (`state.json`)
    has the same three fields. The comparison is exact, as the profile code compares.

    `state.json` is read as it is. A server whose process has ended is removed by the server
    feature, not here, so call this after that cleanup when the answer must be exact.

    Args:
        paths: The locations.
        alias: The alias of a file.

    Raises:
        YyamaError: `state.json` is not valid.
    """
    users: list[FileUser] = []
    unreadable: list[str] = []
    for name in list_profile_names(paths):
        try:
            profile = read_profile(paths, name)
        except YyamaError:
            unreadable.append(name)
            continue
        for role, value in _roles(profile.model, profile.mmproj, profile.draft_model):
            if value == alias:
                users.append(FileUser("profile", name, role))
    for server in open_stores(paths).state.read().servers:
        for role, value in _roles(server.model, server.mmproj, server.draft_model):
            if value == alias:
                users.append(FileUser("server", server.name, role, server.pid))
    return FileUsage(tuple(users), tuple(unreadable))


def ensure_not_in_use(paths: Paths, alias: str, action: str) -> FileUsage:
    """Raise when a profile or a running server names the alias.

    Args:
        paths: The locations.
        alias: The alias of a file.
        action: The verb for the message, for example `delete`.

    Returns:
        The usage, which has no users. `unreadable_profiles` can still list profiles that
        could not be checked, for the caller to warn about.

    Raises:
        YyamaError: A user exists. The message names each one; the hint says what to do.
    """
    usage = find_users(paths, alias)
    if not usage.in_use:
        return usage
    names = ", ".join(user.describe() for user in usage.users)
    servers = sorted({user.name for user in usage.users if user.kind == "server"})
    profiles = sorted({user.name for user in usage.users if user.kind == "profile"})
    steps: list[str] = []
    if servers:
        steps.append(
            "Stop the server first: " + " ; ".join(f"yyama stop {name}" for name in servers)
        )
    if profiles:
        steps.append(
            "Change or remove the profile first: "
            + " ; ".join(f"yyama profile rm {name}" for name in profiles)
        )
    raise YyamaError(f"Cannot {action} '{alias}': it is used by {names}.", ". ".join(steps))
