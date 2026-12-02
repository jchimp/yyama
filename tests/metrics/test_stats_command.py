import itertools
import json
from collections.abc import Callable

import httpx
import pytest

from tests.metrics.test_sampler import World, _server
from tests.support import CliResult, FakeClock
from yyama.metrics import commands, hardware
from yyama.metrics.commands import watch
from yyama.metrics.sampler import StatsSampler
from yyama.metrics.types import GpuSample

type Cli = Callable[..., CliResult]


@pytest.fixture
def world(fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch) -> World:
    """A fake machine. `stats` uses it, and its waits use the fake clock."""
    fake = World(fake_clock)
    monkeypatch.setattr(commands, "make_sampler", lambda: fake.sampler())
    monkeypatch.setattr(commands, "SYSTEM_CLOCK", fake_clock)
    # In the hardware module: the command imports `shutdown_hardware` when it runs.
    monkeypatch.setattr(hardware, "shutdown_hardware", lambda: None)
    return fake


def _running(world: World) -> None:
    world.servers = [_server("smol", 8151)]
    # Each read gives 50 more prompt tokens and 40 more generated ones, one second apart.
    reads = itertools.count()

    def answer() -> httpx.Response:
        step = next(reads)
        return httpx.Response(
            200,
            text=(
                f"llamacpp:prompt_tokens_total {10 + 50 * step}\n"
                f"llamacpp:tokens_predicted_total {40 * step}\n"
                "llamacpp:requests_processing 1\n"
                "llamacpp:requests_deferred 0\n"
            ),
        )

    world.metrics[8151] = answer
    world.system.rss = {100: 3 * 1024**2}


def test_stats_with_no_server_is_not_an_error(cli: Cli, world: World) -> None:
    result = cli("stats")

    assert result.exit_code == 0
    assert "No server is running" in result.stdout
    assert "n/a" in result.stdout  # no GPU, no CPU temperature


def test_stats_prints_rates_and_n_a_for_vram(cli: Cli, world: World) -> None:
    _running(world)
    world.gpus = (
        GpuSample(
            index=0,
            name="NVIDIA GeForce RTX 3090",
            load_percent=87.0,
            vram_used_bytes=2 * 1024**3,
            vram_total_bytes=24 * 1024**3,
            temperature_c=71.0,
            process_vram={100: None},
        ),
    )

    result = cli("stats")

    assert result.exit_code == 0
    assert "RTX 3090" in result.stdout
    assert "2.0 / 24.0 GiB" in result.stdout
    rate_line, memory_line = [line for line in result.stdout.splitlines() if "smol" in line]
    assert "50.0" in rate_line  # prompt t/s over the 1 s wait
    assert "40.0" in rate_line  # generated t/s
    assert "3 MiB" in memory_line
    assert memory_line.rstrip(" ").endswith("n/a")  # VRAM of the process, as on Windows


def test_stats_json_has_a_stable_shape(cli: Cli, world: World) -> None:
    _running(world)

    result = cli("stats", "--json")

    data = json.loads(result.stdout)
    [server] = data["servers"]
    assert server["name"] == "smol"
    assert server["prompt_tokens_per_second"] == 50
    assert server["generated_tokens_per_second"] == 40
    assert server["requests_processing"] == 1
    assert server["rss_bytes"] == 3 * 1024**2
    assert server["vram_bytes"] is None
    assert server["reason"] is None
    assert data["gpus"] == []
    assert data["system"]["ram_total_bytes"] == 100


def test_stats_reports_a_server_that_does_not_answer(cli: Cli, world: World) -> None:
    world.servers = [_server("keyed", 8153)]
    world.metrics[8153] = lambda: httpx.Response(401, text="no")

    text = cli("stats").stdout
    data = json.loads(cli("stats", "--json").stdout)

    assert "needs API key" in text
    assert data["servers"][0]["generated_tokens_per_second"] is None
    assert data["servers"][0]["reason"] == "needs API key"


def test_watch_json_prints_one_object_per_line(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    _running(world)
    sampler: StatsSampler = world.sampler()

    watch(sampler, as_json=True, clock=world.clock, max_ticks=3)

    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 3
    assert json.loads(lines[1])["servers"][0]["prompt_tokens_per_second"] == 50
    assert world.clock.sleeps == [1.0, 1.0, 1.0]


def test_watch_draws_until_the_limit(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    sampler = world.sampler()

    watch(sampler, as_json=False, clock=world.clock, max_ticks=3)

    assert "No server is running" in capsys.readouterr().out
    assert world.hardware_calls == 3


def test_watch_ends_quietly_on_ctrl_c(world: World, fake_clock: FakeClock) -> None:
    sampler = world.sampler()

    def interrupt(seconds: float) -> None:
        raise KeyboardInterrupt

    fake_clock.sleep = interrupt  # type: ignore[method-assign]

    watch(sampler, as_json=True, clock=fake_clock)
