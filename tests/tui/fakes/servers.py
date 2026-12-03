"""Fake of `ServersService`, and builders of its data for the Dashboard tests."""

import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from yyama.core.errors import YyamaError
from yyama.core.schemas import RunningServer
from yyama.metrics.llama_server import ServerCounters, SlotStats
from yyama.metrics.rates import ServerRates
from yyama.metrics.sampler import ServerHistory
from yyama.server.network import ServerState
from yyama.tui.services.servers import (
    ExternalServer,
    GpuHistory,
    HardwareSample,
    History,
    ManagedServer,
    ServerList,
    ServerStats,
    StartOutcome,
    StatsSnapshot,
    StopResult,
)

SAFETY_SECONDS = 10.0
"""Longest time that a blocked fake call waits, so that no thread outlives a test."""


def make_record(
    name: str, port: int = 8080, *, pid: int = 4000, model: str = "smol"
) -> RunningServer:
    """A record of a server that started 61 seconds ago."""
    return RunningServer(
        name=name,
        model=model,
        install="b1-cpu",
        pid=pid,
        host="127.0.0.1",
        port=port,
        started_at=datetime.now(UTC) - timedelta(seconds=61),
    )


def make_managed(
    name: str, port: int = 8080, *, pid: int = 4000, state: ServerState = "ready"
) -> ManagedServer:
    """A listed server of yyama."""
    record = make_record(name, port, pid=pid)
    url = f"http://127.0.0.1:{port}"
    return ManagedServer(record, url, f"{url}/v1", state, 61.0)


def make_external(pid: int = 4412, port: int | None = 9000) -> ExternalServer:
    """A `llama-server` that yyama did not start."""
    return ExternalServer(
        pid=pid,
        port=port,
        host=None,
        model="other.gguf",
        exe="C:/llama/llama-server.exe",
        started_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


def make_stats(
    name: str,
    *,
    generated: float | None = 42.0,
    prompt: float | None = 120.0,
    port: int = 8080,
    pid: int = 4000,
    reason: str | None = None,
) -> ServerStats:
    """The statistics of one server for one sample."""
    return ServerStats(
        name=name,
        model="smol",
        pid=pid,
        url=f"http://127.0.0.1:{port}",
        reason=reason,
        counters=ServerCounters(requests_processing=1, requests_deferred=0),
        slots=(SlotStats(0, True, context_size_tokens=4096, context_used_tokens=1024),),
        generated_tokens_in_flight=10,
        rates=ServerRates(prompt_tokens_per_second=prompt, generated_tokens_per_second=generated),
        rss_bytes=512 * 1024**2,
        vram_bytes=None,
    )


class FakeServers:
    """Servers in memory. Nothing runs; set the results that a test needs.

    `sample_stats()` returns `hardware` and `stats` and adds them to a history, as the real
    sampler does. `start()` returns `start_outcome` (with the name), or raises `start_error`;
    with `hold_start` it first waits until `release_start` or its cancel event is set.
    """

    def __init__(self) -> None:
        self.servers = ServerList([], [], [])
        self.logs: dict[str, list[str]] = {}
        self.start_outcome = StartOutcome("ready", "", url="http://127.0.0.1:8080/v1")
        self.start_error: YyamaError | None = None
        self.hold_start = False
        self.release_start = threading.Event()
        self.start_cancels: list[threading.Event] = []
        self.stop_result: StopResult | None = None
        self.follows: list[tuple[str, threading.Event]] = []
        self.calls: list[tuple[str, object]] = []
        self.error: YyamaError | None = None
        self.hardware = HardwareSample(timestamp=0.0)
        self.stats: list[ServerStats] = []
        self.sample_error: YyamaError | None = None
        self.samples = 0
        self.closed = False
        self._lock = threading.Lock()
        self._cpu: list[float | None] = []
        self._ram: list[float | None] = []
        self._gpus: dict[int, GpuHistory] = {}
        self._servers: dict[str, ServerHistory] = {}

    def _check(self, name: str, argument: object = None) -> None:
        self.calls.append((name, argument))
        if self.error is not None:
            raise self.error

    def called(self, name: str) -> list[object]:
        """The arguments of each call of one function."""
        return [argument for call, argument in self.calls if call == name]

    def list_servers(self) -> ServerList:
        self._check("list_servers")
        return self.servers

    def start(self, target: str, cancel: threading.Event) -> StartOutcome:
        self._check("start", target)
        self.start_cancels.append(cancel)
        if self.hold_start:
            for _ in range(int(SAFETY_SECONDS / 0.01)):
                if cancel.wait(0.01) or self.release_start.is_set():
                    break
            if cancel.is_set():
                return StartOutcome("aborted", target)
        if self.start_error is not None:
            raise self.start_error
        return replace(self.start_outcome, name=target)

    def stop(self, name: str) -> StopResult:
        self._check("stop", name)
        if self.stop_result is None:
            raise YyamaError(f"No server '{name}' is recorded.")
        return replace(self.stop_result, name=name)

    def stop_external(self, server: ExternalServer) -> StopResult:
        self._check("stop_external", server.pid)
        return StopResult(f"pid {server.pid}", server.pid, "stopped", True, "Stopped it.")

    def tail_log(self, name: str, lines: int) -> list[str]:
        self._check("tail_log", name)
        if name not in self.logs:
            raise YyamaError(f"There is no log for '{name}'.")
        return self.logs[name][-lines:]

    def follow_log(
        self, name: str, lines: int, on_text: Callable[[str], None], cancel: threading.Event
    ) -> None:
        self.follows.append((name, cancel))
        for line in self.tail_log(name, lines):
            on_text(f"{line}\n")
        cancel.wait(SAFETY_SECONDS)

    def sample_stats(self) -> StatsSnapshot:
        with self._lock:
            self.samples += 1
            if self.sample_error is not None:
                raise self.sample_error
            hardware = self.hardware
            snapshot = StatsSnapshot(float(self.samples), hardware, tuple(self.stats))
            self._cpu.append(hardware.cpu_percent)
            used, total = hardware.ram_used_bytes, hardware.ram_total_bytes
            self._ram.append(None if used is None or not total else used / total * 100)
            for gpu in hardware.gpus:
                series = self._gpus.setdefault(gpu.index, GpuHistory([], [], [], []))
                series.load_percent.append(gpu.load_percent)
                vram = gpu.vram_used_bytes
                series.vram_used_bytes.append(None if vram is None else float(vram))
                series.temperature_c.append(gpu.temperature_c)
                series.power_w.append(gpu.power_w)
            names = {item.name for item in self.stats}
            for gone in [name for name in self._servers if name not in names]:
                del self._servers[gone]
            for item in self.stats:
                server = self._servers.setdefault(item.name, ServerHistory([], []))
                server.prompt_tokens_per_second.append(item.rates.prompt_tokens_per_second)
                server.generated_tokens_per_second.append(item.rates.generated_tokens_per_second)
            return snapshot

    def stats_history(self) -> History:
        with self._lock:
            return History(
                list(self._cpu),
                list(self._ram),
                {
                    index: GpuHistory(
                        list(item.load_percent),
                        list(item.vram_used_bytes),
                        list(item.temperature_c),
                        list(item.power_w),
                    )
                    for index, item in self._gpus.items()
                },
                {
                    name: ServerHistory(
                        list(item.prompt_tokens_per_second),
                        list(item.generated_tokens_per_second),
                    )
                    for name, item in self._servers.items()
                },
            )

    def close(self) -> None:
        self.closed = True
