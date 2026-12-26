"""The sampler that the CLI (`stats`) and the TUI (Dashboard) share (PRD 4.6, 5.2).

One `StatsSampler.tick()` takes the live servers, reads `/metrics` and `/slots` of each, reads
the hardware once, and gives rates from the sample before. It keeps a history of 300 values
(5 minutes at one tick per second) per series for the charts.

    sampler = create_sampler(load_paths())
    try:
        while running:                      # in a worker thread, once per second
            snapshot = sampler.tick()       # StatsSnapshot: the newest values
            history = sampler.history()     # History: the series, oldest first
            gen = history.servers["smol"].generated_tokens_per_second   # list[float | None]
            cpu = history.cpu_percent                                    # list[float | None]
            sleep(1.0)
    finally:
        sampler.close()
"""

import threading
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

from yyama.core.clock import SYSTEM_CLOCK, Clock
from yyama.core.http import create_client
from yyama.core.paths import Paths
from yyama.core.schemas import RunningServer
from yyama.metrics.hardware import sample_hardware
from yyama.metrics.llama_server import (
    ServerCounters,
    ServerSample,
    SlotStats,
    generated_tokens_in_flight,
    read_server,
)
from yyama.metrics.rates import RateState, ServerRates, compute_rates
from yyama.metrics.ring_buffer import DEFAULT_CAPACITY, RingBuffer
from yyama.metrics.system import PsutilApi, SystemApi, read_process_rss
from yyama.metrics.types import GpuSample, HardwareSample
from yyama.server.liveness import live_servers
from yyama.server.network import server_url

if TYPE_CHECKING:
    # For the types only: `create_client` imports `httpx` at the first read of a server.
    import httpx


@dataclass(frozen=True)
class ServerStats:
    """The newest figures of one live server.

    Every value that is not available is None (show `n/a`).

    Attributes:
        name: Profile name.
        model: Alias of the model.
        pid: Process id.
        url: Root URL, for example `http://127.0.0.1:8080`.
        reason: None when `/metrics` answered. Otherwise a short text: `no answer`,
            `loading`, `needs API key`, `metrics off`, `HTTP <code>`.
        counters: The metrics. All None when `reason` is set.
        slots: The slots, or None without slot data.
        generated_tokens_in_flight: Tokens that running requests have generated, or None
            without slot data.
        rates: The rates since the sample before. All None for the first sample of a server,
            and when `reason` is set.
        rss_bytes: Resident memory of the process, or None when it cannot be read.
        vram_bytes: Video memory of the process, summed over the GPUs. None when the driver
            gives no value per process (always on Windows) or the process does not use a GPU.
    """

    name: str
    model: str
    pid: int
    url: str
    reason: str | None
    counters: ServerCounters
    slots: tuple[SlotStats, ...] | None
    generated_tokens_in_flight: int | None
    rates: ServerRates
    rss_bytes: int | None
    vram_bytes: int | None

    @property
    def available(self) -> bool:
        """True when `/metrics` answered."""
        return self.reason is None

    @property
    def requests_processing(self) -> int | None:
        """Requests in work, or None."""
        value = self.counters.requests_processing
        return None if value is None else int(value)

    @property
    def requests_deferred(self) -> int | None:
        """Requests that wait for a free slot, or None."""
        value = self.counters.requests_deferred
        return None if value is None else int(value)


@dataclass(frozen=True)
class StatsSnapshot:
    """The result of one `tick()`.

    Attributes:
        timestamp: Time of the hardware sample, in seconds since the Unix epoch.
        hardware: CPU, RAM and GPUs. `cpu_percent` is None in the first tick of a process.
        servers: The live servers that yyama started, sorted by name. Empty when none runs.
    """

    timestamp: float
    hardware: HardwareSample
    servers: tuple[ServerStats, ...]


@dataclass(frozen=True)
class ServerHistory:
    """Series of one server, oldest first, at most 300 values. None is a missing value."""

    prompt_tokens_per_second: list[float | None]
    generated_tokens_per_second: list[float | None]


@dataclass(frozen=True)
class GpuHistory:
    """Series of one GPU, oldest first, at most 300 values. None is a missing value."""

    load_percent: list[float | None]
    vram_used_bytes: list[float | None]
    temperature_c: list[float | None]
    power_w: list[float | None]


@dataclass(frozen=True)
class History:
    """A copy of all series. It does not change after it is returned.

    Every series gets one value per tick, so the series of one kind end at the same moment.
    A server or a GPU that appears later has a shorter list: align the lists at their END.

    Attributes:
        cpu_percent: CPU use, 0 to 100.
        ram_percent: RAM in use, 0 to 100 (used over total).
        gpus: Series by GPU index (the NVML index).
        servers: Series by profile name. A server that is gone has no entry.
    """

    cpu_percent: list[float | None]
    ram_percent: list[float | None]
    gpus: dict[int, GpuHistory]
    servers: dict[str, ServerHistory]


@dataclass
class _ServerBuffers:
    prompt: RingBuffer[float | None]
    generated: RingBuffer[float | None]


@dataclass
class _GpuBuffers:
    load: RingBuffer[float | None]
    vram: RingBuffer[float | None]
    temperature: RingBuffer[float | None]
    power: RingBuffer[float | None]


type _ServerKey = tuple[str, int, datetime]
"""A restart of a profile gives a new PID and start time, so its counters start at 0 and must
not be compared with the counters of the process before."""


def process_vram_bytes(gpus: Iterable[GpuSample], pid: int) -> int | None:
    """Return the video memory of one process, summed over the GPUs.

    Args:
        gpus: The GPU samples.
        pid: The process id.

    Returns:
        The bytes, or None when no GPU gives a number for this process.
    """
    values = [
        value
        for gpu in gpus
        if gpu.process_vram is not None
        for value in [gpu.process_vram.get(pid)]
        if value is not None
    ]
    return sum(values) if values else None


def _percent(used: int | None, total: int | None) -> float | None:
    if used is None or not total:
        return None
    return used / total * 100.0


class StatsSampler:
    """Reads servers and hardware, and keeps rates and histories.

    Safe to use from several threads: `tick()` calls run one after the other, and `history()`
    and `latest()` never wait for a `tick()` that is in the network.
    """

    def __init__(
        self,
        list_servers: Callable[[], list[RunningServer]],
        *,
        client: "httpx.Client | None" = None,
        clock: Clock = SYSTEM_CLOCK,
        hardware: Callable[[], HardwareSample] = sample_hardware,
        system: SystemApi | None = None,
        capacity: int = DEFAULT_CAPACITY,
    ) -> None:
        """Make a sampler. Nothing is read until the first `tick()`.

        Args:
            list_servers: Gives the live servers at each tick. `create_sampler` gives
                `live_servers`.
            client: The HTTP client. None makes one at the first read of a server, which
                `close()` closes.
            clock: The time source for rates.
            hardware: Reads CPU, RAM and GPUs. It keeps its own state between calls (the CPU
                meter), so the same reader must serve all ticks.
            system: Reads the memory of a process. None for the real `psutil`.
            capacity: Values per series.
        """
        self._list_servers = list_servers
        self._owns_client = client is None
        # Made at the first read of a server, not here: `httpx` takes about 0.1 s to load, and
        # with no server running the TUI shows its first sample without it.
        self._client = client
        self._clock = clock
        self._hardware = hardware
        self._system = system or PsutilApi()
        self._capacity = capacity
        self._tick_lock = threading.Lock()
        self._data_lock = threading.Lock()
        self._rate_states: dict[_ServerKey, RateState] = {}
        self._cpu: RingBuffer[float | None] = RingBuffer(capacity)
        self._ram: RingBuffer[float | None] = RingBuffer(capacity)
        self._gpus: dict[int, _GpuBuffers] = {}
        self._servers: dict[str, _ServerBuffers] = {}
        self._latest: StatsSnapshot | None = None

    def close(self) -> None:
        """Close the HTTP client when the sampler made it. It does not stop NVML."""
        if self._owns_client and self._client is not None:
            self._client.close()

    def latest(self) -> StatsSnapshot | None:
        """Return the result of the newest `tick()`, or None before the first one."""
        with self._data_lock:
            return self._latest

    def history(self) -> History:
        """Return a copy of all series."""
        with self._data_lock:
            return History(
                cpu_percent=self._cpu.to_list(),
                ram_percent=self._ram.to_list(),
                gpus={
                    index: GpuHistory(
                        load_percent=buffers.load.to_list(),
                        vram_used_bytes=buffers.vram.to_list(),
                        temperature_c=buffers.temperature.to_list(),
                        power_w=buffers.power.to_list(),
                    )
                    for index, buffers in self._gpus.items()
                },
                servers={
                    name: ServerHistory(
                        prompt_tokens_per_second=buffers.prompt.to_list(),
                        generated_tokens_per_second=buffers.generated.to_list(),
                    )
                    for name, buffers in self._servers.items()
                },
            )

    def tick(self) -> StatsSnapshot:
        """Take one sample of everything. Call it once per second, from a worker thread.

        It blocks for the network: up to 2 seconds for a server that hangs (servers are read
        at the same time). A server that does not answer gives values of None, not an error.

        Returns:
            The newest figures. The same value is returned by `latest()` after this call.

        Raises:
            YyamaError: `state.json` is not valid, or its lock is not free in time.
        """
        with self._tick_lock:
            servers = sorted(self._list_servers(), key=lambda item: item.name)
            samples = self._read_servers(servers)
            hardware = self._hardware()
            rss = read_process_rss(self._system, [server.pid for server in servers])

            next_states: dict[_ServerKey, RateState] = {}
            stats: list[ServerStats] = []
            for server, sample in zip(servers, samples, strict=True):
                key: _ServerKey = (server.name, server.pid, server.started_at)
                rates, state = compute_rates(self._rate_states.get(key), sample)
                if state is not None:
                    next_states[key] = state
                stats.append(
                    ServerStats(
                        name=server.name,
                        model=server.model,
                        pid=server.pid,
                        url=server_url(server.host, server.port),
                        reason=sample.reason,
                        counters=sample.counters,
                        slots=sample.slots,
                        generated_tokens_in_flight=generated_tokens_in_flight(sample.slots),
                        rates=rates,
                        rss_bytes=rss.get(server.pid),
                        vram_bytes=process_vram_bytes(hardware.gpus, server.pid),
                    )
                )
            # Only the states of the servers in this tick are kept, so a server that stopped
            # leaves nothing behind.
            self._rate_states = next_states
            snapshot = StatsSnapshot(hardware.timestamp, hardware, tuple(stats))
            self._record(snapshot)
            return snapshot

    def _read_servers(self, servers: list[RunningServer]) -> list[ServerSample]:
        if not servers:
            return []
        # Under the tick lock, so two ticks never make two clients.
        if self._client is None:
            # No proxy settings: the servers are local, and a proxy would get the requests.
            self._client = create_client(trust_env=False)
        client = self._client

        def read(server: RunningServer) -> ServerSample:
            return read_server(client, server.host, server.port, self._clock)

        if len(servers) < 2:
            return [read(server) for server in servers]
        # One server that hangs must not delay the figures of the others by its time limit.
        with ThreadPoolExecutor(max_workers=len(servers)) as pool:
            return list(pool.map(read, servers))

    def _record(self, snapshot: StatsSnapshot) -> None:
        size = self._capacity
        hardware = snapshot.hardware
        with self._data_lock:
            self._cpu.push(hardware.cpu_percent)
            self._ram.push(_percent(hardware.ram_used_bytes, hardware.ram_total_bytes))
            for gpu in hardware.gpus:
                buffers = self._gpus.setdefault(
                    gpu.index,
                    _GpuBuffers(
                        RingBuffer(size), RingBuffer(size), RingBuffer(size), RingBuffer(size)
                    ),
                )
                buffers.load.push(gpu.load_percent)
                buffers.vram.push(
                    None if gpu.vram_used_bytes is None else float(gpu.vram_used_bytes)
                )
                buffers.temperature.push(gpu.temperature_c)
                buffers.power.push(gpu.power_w)
            for index in [
                index for index in self._gpus if index not in {g.index for g in hardware.gpus}
            ]:
                del self._gpus[index]
            names = {server.name for server in snapshot.servers}
            # The history of a server that is gone is dropped, so a new server with the same
            # name does not continue an old line.
            for name in [name for name in self._servers if name not in names]:
                del self._servers[name]
            for server in snapshot.servers:
                server_buffers = self._servers.setdefault(
                    server.name, _ServerBuffers(RingBuffer(size), RingBuffer(size))
                )
                server_buffers.prompt.push(server.rates.prompt_tokens_per_second)
                server_buffers.generated.push(server.rates.generated_tokens_per_second)
            self._latest = snapshot


def create_sampler(paths: Paths, *, client: "httpx.Client | None" = None) -> StatsSampler:
    """Make a sampler for the real machine: `live_servers`, real `psutil` and NVML.

    The caller calls `close()` when it is done. NVML is released with `shutdown_hardware()`.

    Args:
        paths: The locations (`state.json` lists the servers).
        client: An HTTP client, or None for a new one.
    """
    return StatsSampler(lambda: live_servers(paths), client=client)


__all__ = [
    "GpuHistory",
    "History",
    "ServerHistory",
    "ServerStats",
    "StatsSampler",
    "StatsSnapshot",
    "create_sampler",
    "process_vram_bytes",
]
