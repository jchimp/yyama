import threading
from collections.abc import Callable
from datetime import UTC, datetime

import httpx
import pytest

from tests.metrics.fakes import FakeSystem
from tests.support import FakeClock
from yyama.core.http import create_client
from yyama.core.schemas import RunningServer
from yyama.metrics import sampler as sampler_module
from yyama.metrics.sampler import StatsSampler, process_vram_bytes
from yyama.metrics.types import GpuSample, HardwareSample

STARTED = datetime(2026, 1, 1, tzinfo=UTC)


def _server(name: str, port: int, pid: int = 100, started: datetime = STARTED) -> RunningServer:
    return RunningServer(
        name=name,
        model="smol",
        install="b1-cuda",
        pid=pid,
        host="127.0.0.1",
        port=port,
        started_at=started,
    )


def _metrics(prompt: int, generated: int) -> str:
    return (
        f"llamacpp:prompt_tokens_total {prompt}\n"
        f"llamacpp:tokens_predicted_total {generated}\n"
        "llamacpp:requests_processing 1\n"
    )


class World:
    """Fake servers, hardware and clock for a sampler."""

    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self.servers: list[RunningServer] = []
        # Port -> function that gives the answer of /metrics.
        self.metrics: dict[int, Callable[[], httpx.Response]] = {}
        self.cpu: float | None = 10.0
        self.gpus: tuple[GpuSample, ...] = ()
        self.system = FakeSystem()
        self.hardware_calls = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        answer = self.metrics.get(request.url.port or 0)
        if answer is None:
            raise httpx.ConnectError("refused", request=request)
        if request.url.path == "/metrics":
            return answer()
        return httpx.Response(404)

    def hardware(self) -> HardwareSample:
        self.hardware_calls += 1
        return HardwareSample(
            timestamp=1000.0 + self.hardware_calls,
            cpu_percent=self.cpu,
            ram_used_bytes=25,
            ram_total_bytes=100,
            gpus=self.gpus,
        )

    def sampler(self, capacity: int = 300) -> StatsSampler:
        return StatsSampler(
            lambda: list(self.servers),
            client=create_client(transport=httpx.MockTransport(self.handler)),
            clock=self.clock,
            hardware=self.hardware,
            system=self.system,
            capacity=capacity,
        )


def _ok(body: str) -> Callable[[], httpx.Response]:
    return lambda: httpx.Response(200, text=body)


def test_tick_with_no_server_is_not_an_error(fake_clock: FakeClock) -> None:
    world = World(fake_clock)
    sampler = world.sampler()

    snapshot = sampler.tick()

    assert snapshot.servers == ()
    assert snapshot.hardware.ram_total_bytes == 100
    assert sampler.latest() is snapshot
    assert sampler.history().servers == {}
    assert sampler.history().ram_percent == [25.0]


def test_latest_is_none_before_the_first_tick(fake_clock: FakeClock) -> None:
    assert World(fake_clock).sampler().latest() is None


def test_rates_come_from_two_ticks(fake_clock: FakeClock) -> None:
    world = World(fake_clock)
    world.servers = [_server("smol", 8151)]
    sampler = world.sampler()
    world.metrics[8151] = _ok(_metrics(prompt=100, generated=1000))
    first = sampler.tick()
    fake_clock.advance(2.0)
    world.metrics[8151] = _ok(_metrics(prompt=300, generated=1100))

    second = sampler.tick()

    assert first.servers[0].rates.prompt_tokens_per_second is None
    stats = second.servers[0]
    assert stats.rates.prompt_tokens_per_second == 100
    assert stats.rates.generated_tokens_per_second == 50
    assert stats.requests_processing == 1
    assert stats.requests_deferred is None
    assert stats.url == "http://127.0.0.1:8151"
    history = sampler.history().servers["smol"]
    assert history.prompt_tokens_per_second == [None, 100.0]
    assert history.generated_tokens_per_second == [None, 50.0]


def test_a_server_that_does_not_answer_gives_none_and_a_reason(fake_clock: FakeClock) -> None:
    world = World(fake_clock)
    world.servers = [_server("down", 8152), _server("keyed", 8153)]
    world.metrics[8153] = lambda: httpx.Response(401, text="no")
    sampler = world.sampler()

    stats = {item.name: item for item in sampler.tick().servers}

    assert stats["down"].reason == "no answer"
    assert stats["keyed"].reason == "needs API key"
    assert stats["down"].rates.generated_tokens_per_second is None
    assert stats["down"].requests_processing is None
    assert sampler.history().servers["down"].generated_tokens_per_second == [None]


def test_the_history_of_a_gone_server_is_dropped(fake_clock: FakeClock) -> None:
    world = World(fake_clock)
    world.servers = [_server("a", 8151), _server("b", 8152)]
    world.metrics[8151] = _ok(_metrics(1, 1))
    world.metrics[8152] = _ok(_metrics(1, 1))
    sampler = world.sampler()
    sampler.tick()
    assert set(sampler.history().servers) == {"a", "b"}

    world.servers = [_server("a", 8151)]
    sampler.tick()

    assert set(sampler.history().servers) == {"a"}
    assert len(sampler.history().servers["a"].prompt_tokens_per_second) == 2


def test_a_restarted_server_does_not_compare_with_the_old_process(fake_clock: FakeClock) -> None:
    world = World(fake_clock)
    world.servers = [_server("a", 8151, pid=100)]
    world.metrics[8151] = _ok(_metrics(1000, 1000))
    sampler = world.sampler()
    sampler.tick()
    fake_clock.advance(1.0)
    world.servers = [_server("a", 8151, pid=200, started=datetime(2026, 1, 2, tzinfo=UTC))]
    world.metrics[8151] = _ok(_metrics(10, 10))

    stats = sampler.tick().servers[0]

    assert stats.rates.prompt_tokens_per_second is None


def test_history_has_a_fixed_length_and_series_for_hardware(fake_clock: FakeClock) -> None:
    world = World(fake_clock)
    world.gpus = (
        GpuSample(
            index=0,
            load_percent=87.0,
            vram_used_bytes=2000,
            vram_total_bytes=8000,
            temperature_c=71.0,
            power_w=350.0,
        ),
    )
    sampler = world.sampler(capacity=3)

    for cpu in (None, 1.0, 2.0, 3.0, 4.0):
        world.cpu = cpu
        sampler.tick()

    history = sampler.history()
    assert history.cpu_percent == [2.0, 3.0, 4.0]
    gpu = history.gpus[0]
    assert gpu.load_percent == [87.0] * 3
    assert gpu.vram_used_bytes == [2000.0] * 3
    assert gpu.temperature_c == [71.0] * 3
    assert gpu.power_w == [350.0] * 3


def test_a_gpu_that_disappears_loses_its_history(fake_clock: FakeClock) -> None:
    world = World(fake_clock)
    world.gpus = (GpuSample(index=0, load_percent=1.0),)
    sampler = world.sampler()
    sampler.tick()
    world.gpus = ()

    sampler.tick()

    assert sampler.history().gpus == {}


def test_history_is_a_copy(fake_clock: FakeClock) -> None:
    world = World(fake_clock)
    sampler = world.sampler()
    sampler.tick()
    before = sampler.history()

    sampler.tick()

    assert len(before.cpu_percent) == 1
    assert len(sampler.history().cpu_percent) == 2


def test_rss_and_process_vram_per_server(fake_clock: FakeClock) -> None:
    world = World(fake_clock)
    world.servers = [_server("a", 8151, pid=100), _server("b", 8152, pid=200)]
    world.metrics[8151] = _ok(_metrics(1, 1))
    world.metrics[8152] = _ok(_metrics(1, 1))
    world.system.rss = {100: 4096}
    world.gpus = (
        GpuSample(index=0, process_vram={100: 1000, 200: None}),
        GpuSample(index=1, process_vram={100: 500}),
    )
    sampler = world.sampler()

    stats = {item.name: item for item in sampler.tick().servers}

    assert stats["a"].rss_bytes == 4096
    assert stats["a"].vram_bytes == 1500
    # Windows: the driver lists the process but gives no size. Also: no rss for pid 200.
    assert stats["b"].rss_bytes is None
    assert stats["b"].vram_bytes is None


def test_process_vram_bytes_is_none_without_a_process_list() -> None:
    assert process_vram_bytes([GpuSample(index=0, process_vram=None)], 1) is None
    assert process_vram_bytes([], 1) is None


def test_ticks_from_several_threads_run_one_after_the_other(fake_clock: FakeClock) -> None:
    world = World(fake_clock)
    world.servers = [_server("a", 8151)]
    world.metrics[8151] = _ok(_metrics(1, 1))
    sampler = world.sampler()

    threads = [threading.Thread(target=sampler.tick) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert world.hardware_calls == 8
    assert len(sampler.history().servers["a"].prompt_tokens_per_second) == 8


def test_close_closes_only_a_client_that_the_sampler_made(fake_clock: FakeClock) -> None:
    world = World(fake_clock)
    given = create_client(transport=httpx.MockTransport(world.handler))
    sampler = StatsSampler(list, client=given, hardware=world.hardware)

    sampler.close()

    assert not given.is_closed
    own = StatsSampler(list, hardware=world.hardware)
    own.close()


def test_the_client_that_the_sampler_makes_ignores_proxy_settings(
    fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = World(fake_clock)
    world.servers = [_server("a", 8150)]
    world.metrics[8150] = lambda: httpx.Response(200, text=_metrics(1, 1))
    seen: list[bool] = []

    def make_client(*, trust_env: bool = True) -> httpx.Client:
        seen.append(trust_env)
        return create_client(transport=httpx.MockTransport(world.handler))

    monkeypatch.setattr(sampler_module, "create_client", make_client)
    sampler = StatsSampler(
        lambda: list(world.servers),
        clock=fake_clock,
        hardware=world.hardware,
        system=world.system,
    )

    sampler.tick()
    sampler.close()

    # The servers are local. With `HTTP_PROXY` set, a client that reads the environment sends
    # the request for `/metrics` to the proxy.
    assert seen == [False]
