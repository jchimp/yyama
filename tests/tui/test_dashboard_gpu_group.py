"""The GPU group of the Dashboard must accept a sample before its charts exist."""

from textual.app import App, ComposeResult

from yyama.metrics.sampler import GpuHistory
from yyama.metrics.types import GpuSample
from yyama.tui.screens.dashboard_widgets import GpuGroup
from yyama.tui.widgets.sparkline_panel import SparklinePanel

GIB = 1024**3


def _sample() -> GpuSample:
    return GpuSample(
        0,
        name="NVIDIA GeForce RTX 3090",
        load_percent=50.0,
        vram_used_bytes=2 * GIB,
        vram_total_bytes=24 * GIB,
        temperature_c=40.0,
        power_w=100.0,
    )


def _history() -> GpuHistory:
    return GpuHistory([50.0], [2.0 * GIB], [40.0], [100.0])


class _Host(App[None]):
    def __init__(self) -> None:
        super().__init__()
        self.group = GpuGroup(0)

    def compose(self) -> ComposeResult:
        yield self.group

    def on_mount(self) -> None:
        # The first sample of the real app can come at this moment: the group is there, and
        # the row with its charts may not be.
        self.group.show(_sample(), _history())


def test_a_sample_before_the_charts_exist_is_not_an_error() -> None:
    group = GpuGroup(0)
    group.show(_sample(), _history())
    # The crash was here: the group asked for a chart that was not made yet.
    group._apply()


async def test_a_sample_that_came_at_the_mount_is_shown() -> None:
    app = _Host()
    async with app.run_test(size=(80, 12)) as pilot:
        await pilot.pause()
        await pilot.pause()
        assert app.group.query_one(".gpu-load", SparklinePanel).value_text == "50%"
        assert app.group.query_one(".gpu-vram", SparklinePanel).value_text == "8% 2.0/24.0 GiB"
