"""The data of the Dashboard as plain functions: rows of the server list, texts, the checklist.

No widget and no service call here, so each rule has a direct test.
"""

from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from urllib.parse import urlsplit

from yyama.core.schemas import Profile
from yyama.tui.services.servers import (
    ExternalServer,
    ManagedServer,
    ServerList,
    ServerStats,
    StatsSnapshot,
    format_uptime,
)
from yyama.tui.tabs import TabId, tab_spec

NOT_AVAILABLE = "n/a"

type RowState = Literal["ready", "loading", "no answer", "stopped", "failed", "external"]
"""What the list says about a row. The screen shows it as a symbol AND a word."""

type RowKind = Literal["server", "profile", "external"]
"""`server`: yyama started it and it runs (or loads). `profile`: a profile with no server.
`external`: a `llama-server` that yyama did not start."""


@dataclass(frozen=True)
class DashboardRow:
    """One row of the server list.

    Attributes:
        key: Stays the same while the row exists: `p:<profile>` or `x:<pid>`. A profile keeps
            its key when its server starts or stops, so the selection stays on it.
        kind: See `RowKind`.
        name: The profile name, or `pid <n>` for an external server.
        state: See `RowState`.
        port: The port, or None when it is not known.
        model: The model alias, or the file name of an external server.
        generated_tps: Generated tokens per second now, or None.
        uptime_seconds: Seconds since the start, or None.
        loading_seconds: Seconds since the Dashboard asked for the start, while it waits.
        managed: The listed server, for a `server` row whose list entry is there.
        stats: The newest statistics, for a `server` row.
        external: The process, for an `external` row.
    """

    key: str
    kind: RowKind
    name: str
    state: RowState
    port: int | None = None
    model: str | None = None
    generated_tps: float | None = None
    uptime_seconds: float | None = None
    loading_seconds: float | None = None
    managed: ManagedServer | None = None
    stats: ServerStats | None = None
    external: ExternalServer | None = None

    @property
    def is_running(self) -> bool:
        """True for a server of yyama that runs or loads."""
        return self.kind == "server"

    @property
    def profile_name(self) -> str | None:
        """The profile of the row, or None for an external server."""
        return None if self.kind == "external" else self.name

    @property
    def state_text(self) -> str:
        """The word of the state; a start that waits adds its time: `loading 12s`."""
        if self.state == "loading" and self.loading_seconds is not None:
            return f"loading {format_uptime(self.loading_seconds)}"
        return self.state


def profile_key(name: str) -> str:
    """Return the row key of a profile.

    Args:
        name: The profile name.
    """
    return f"p:{name}"


def _port_of(url: str) -> int | None:
    try:
        return urlsplit(url).port
    except ValueError:
        return None


def _server_state(
    name: str,
    stats: ServerStats | None,
    managed: ManagedServer | None,
    pending: Mapping[str, float],
) -> RowState:
    if name in pending:
        # In the first moments the process does not listen yet; "no answer" would look like
        # a failure.
        return "loading"
    if stats is not None:
        if stats.reason == "loading":
            return "loading"
        if stats.reason is None:
            return "ready"
    if managed is not None and managed.state == "ready":
        return "ready"
    if managed is not None and managed.state == "loading":
        return "loading"
    return "no answer"


def build_rows(
    profiles: Sequence[Profile],
    listing: ServerList | None,
    snapshot: StatsSnapshot | None,
    pending: Mapping[str, float],
    failed: Collection[str],
    now: datetime,
    monotonic_now: float,
) -> list[DashboardRow]:
    """Build the rows: running servers first, then the other profiles, then external servers.

    Args:
        profiles: All profiles.
        listing: The newest server list, or None before the first one.
        snapshot: The newest statistics, or None before the first sample.
        pending: The starts that the Dashboard waits for: profile name to the monotonic time
            of the request.
        failed: Profiles whose last start from the Dashboard failed.
        now: The time now, for the uptime.
        monotonic_now: The monotonic time now, for the time of a start that waits.
    """
    managed = {item.record.name: item for item in listing.managed} if listing else {}
    stats = {item.name: item for item in snapshot.servers} if snapshot else {}
    models = {profile.name: profile.model for profile in profiles}
    running_names = sorted(set(managed) | set(stats) | set(pending), key=str.lower)

    rows: list[DashboardRow] = []
    for name in running_names:
        entry = managed.get(name)
        figures = stats.get(name)
        started = pending.get(name)
        if entry is not None:
            port: int | None = entry.record.port
            model: str | None = entry.record.model
            uptime: float | None = max(0.0, (now - entry.record.started_at).total_seconds())
        elif figures is not None:
            port, model, uptime = _port_of(figures.url), figures.model, None
        else:
            port, model, uptime = None, models.get(name), None
        rows.append(
            DashboardRow(
                key=profile_key(name),
                kind="server",
                name=name,
                state=_server_state(name, figures, entry, pending),
                port=port,
                model=model,
                generated_tps=None
                if figures is None
                else figures.rates.generated_tokens_per_second,
                uptime_seconds=uptime,
                loading_seconds=None if started is None else max(0.0, monotonic_now - started),
                managed=entry,
                stats=figures,
            )
        )
    shown = set(running_names)
    for profile in sorted(profiles, key=lambda item: item.name.lower()):
        if profile.name in shown:
            continue
        rows.append(
            DashboardRow(
                key=profile_key(profile.name),
                kind="profile",
                name=profile.name,
                state="failed" if profile.name in failed else "stopped",
                port=profile.port,
                model=profile.model,
            )
        )
    for server in listing.external if listing else []:
        rows.append(
            DashboardRow(
                key=f"x:{server.pid}",
                kind="external",
                name=f"pid {server.pid}",
                state="external",
                port=server.port,
                model=server.model,
                external=server,
            )
        )
    return rows


# --- Numbers ---------------------------------------------------------------------------------

_GIB = 1024**3
_MIB = 1024**2


def format_bytes(value: float | None) -> str:
    """Write a size in GiB (from 1 GiB) or MiB: `18.2 GiB`, `512 MiB`, or `n/a`.

    Args:
        value: Bytes, or None.
    """
    if value is None:
        return NOT_AVAILABLE
    if value >= _GIB:
        return f"{value / _GIB:.1f} GiB"
    return f"{value / _MIB:.0f} MiB"


def format_used_of_total(used: float | None, total: float | None) -> str:
    """Write `76% 18.2/24.0 GiB`; `n/a` for a missing part.

    The percentage comes first: in a narrow panel the end of the text is cut.

    Args:
        used: Bytes in use, or None.
        total: Bytes in all, or None.
    """
    if used is None:
        return NOT_AVAILABLE
    if total is None or total <= 0:
        return format_bytes(used)
    return f"{used / total * 100:.0f}% {used / _GIB:.1f}/{total / _GIB:.1f} GiB"


def format_rate(value: float | None) -> str:
    """Write tokens per second with one decimal, or `n/a`.

    Args:
        value: The rate, or None.
    """
    return NOT_AVAILABLE if value is None else f"{value:.1f}"


def combine_series(
    series: Sequence[Sequence[float | None]], combine: Callable[[Iterable[float]], float]
) -> list[float | None]:
    """Make one series from the series of several GPUs: the total power, the highest heat.

    The series end at the same moment and a GPU that appeared later has a shorter one, so they
    are aligned at their end. A moment at which no series has a reading gives None.

    Args:
        series: The series, each oldest first.
        combine: Makes one value from the readings of one moment, for example `sum` or `max`.
    """
    length = max((len(item) for item in series), default=0)
    result: list[float | None] = []
    for back in range(length, 0, -1):
        values = [item[-back] for item in series if len(item) >= back]
        readings = [value for value in values if value is not None]
        result.append(combine(readings) if readings else None)
    return result


def format_count(value: int | float | None) -> str:
    """Write a whole number, or `n/a`.

    Args:
        value: The number, or None.
    """
    return NOT_AVAILABLE if value is None else str(int(value))


def context_text(stats: ServerStats) -> str:
    """Write the use of the fullest slot: `1234/4096 (30%)`, or `n/a` without slot data.

    The fullest slot is the one nearest to its limit, so it is the one that matters.

    Args:
        stats: The statistics of the server.
    """
    slots = stats.slots
    if not slots:
        return NOT_AVAILABLE
    fullest = max(slots, key=lambda slot: slot.context_used_tokens or 0)
    # A slot that was never used holds no tokens: a real 0, not a missing value.
    used = fullest.context_used_tokens or 0
    size = fullest.context_size_tokens
    if not size:
        return f"{used}/{NOT_AVAILABLE}"
    return f"{used}/{size} ({used / size * 100:.0f}%)"


def figures_lines(row: DashboardRow | None) -> list[str]:
    """Return the lines about the selected row, under the token chart.

    Args:
        row: The selected row, or None when the list is empty.
    """
    if row is None:
        return []
    if row.kind == "external":
        server = row.external
        port = NOT_AVAILABLE if row.port is None else str(row.port)
        exe = NOT_AVAILABLE if server is None or server.exe is None else server.exe
        return [
            f"External llama-server  PID {row.name.removeprefix('pid ')}  port {port}",
            f"yyama did not start it: no statistics and no log. Program: {exe}",
        ]
    if row.kind == "profile":
        if row.state == "failed":
            return [f"The last start of '{row.name}' failed. The log (l) tells why."]
        return [f"'{row.name}' is stopped. Press s to start it."]
    stats = row.stats
    managed = row.managed
    pid = stats.pid if stats else managed.record.pid if managed else None
    url = managed.base_url if managed else f"{stats.url}/v1" if stats else NOT_AVAILABLE
    first = f"PID {format_count(pid)}  {url}"
    if stats is None:
        return [first, "Waiting for the first sample."]
    requests = f"{format_count(stats.requests_processing)} in work"
    if stats.requests_deferred:
        requests += f", {stats.requests_deferred} waiting"
    lines = [
        first,
        f"RSS {format_bytes(stats.rss_bytes)}  VRAM {format_bytes(stats.vram_bytes)}  "
        f"requests {requests}",
        f"context {context_text(stats)}",
    ]
    if stats.reason is not None and stats.reason != "loading":
        lines.append(f"Statistics: {stats.reason}.")
    return lines


# --- New machine -----------------------------------------------------------------------------


@dataclass(frozen=True)
class SetupStatus:
    """What a start needs, and whether this machine has it.

    Attributes:
        has_install: A llama.cpp install exists.
        has_model: A model file is local.
        has_profile: A profile exists.
    """

    has_install: bool
    has_model: bool
    has_profile: bool

    @property
    def complete(self) -> bool:
        """True when nothing is missing."""
        return self.has_install and self.has_model and self.has_profile


@dataclass(frozen=True)
class ChecklistItem:
    """One step of the checklist.

    Attributes:
        done: True when the step is done.
        text: The step, with the tab that does it when it is not done.
    """

    done: bool
    text: str


def _tab_text(tab: TabId) -> str:
    spec = tab_spec(tab)
    return f"tab {spec.title} (key {spec.key})"


def checklist(status: SetupStatus) -> list[ChecklistItem]:
    """Return the steps of a first start, in the order of the work.

    A profile needs a model, and a start needs both and an install.

    Args:
        status: What the machine has.
    """
    return [
        ChecklistItem(True, "llama.cpp is installed.")
        if status.has_install
        else ChecklistItem(False, f"Install llama.cpp: {_tab_text('llama-cpp')}."),
        ChecklistItem(True, "A model file is local.")
        if status.has_model
        else ChecklistItem(False, f"Download a model: {_tab_text('hugging-face')}."),
        ChecklistItem(True, "A profile exists.")
        if status.has_profile
        else ChecklistItem(False, f"Make a profile: {_tab_text('profiles')}."),
    ]
